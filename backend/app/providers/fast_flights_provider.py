"""Free Google Flights provider using the fast-flights package.

fast-flights scrapes Google Flights' shopping pages. Unlike the swoop-based
provider, it exposes return-leg departure times, so results can satisfy return
time filters. It requires no API key but is subject to Google's consent page,
which fast-flights handles internally.
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from typing import Any, Optional

import airportsdata

from google.protobuf import descriptor_pool as _descriptor_pool

_fast_flights_pool = _descriptor_pool.DescriptorPool()
_original_descriptor_default = _descriptor_pool.Default
_descriptor_pool.Default = lambda: _fast_flights_pool
try:
    import fast_flights as _fast_flights
finally:
    _descriptor_pool.Default = _original_descriptor_default

FlightQuery = _fast_flights.FlightQuery
Passengers = _fast_flights.Passengers
build_booking_url = _fast_flights.build_booking_url
create_query = _fast_flights.create_query
get_flights = _fast_flights.get_flights
get_return_flights = _fast_flights.get_return_flights
select_flight = _fast_flights.select_flight

from ..config import (
    CURRENCY,
    FAST_FLIGHTS_ALL_DATE_PAIRS,
    FAST_FLIGHTS_ALL_MAX_REQUESTS,
    FAST_FLIGHTS_DATE_PAIRS,
    FAST_FLIGHTS_FAST_LIMIT,
    FAST_FLIGHTS_MAX_REQUESTS,
    FAST_FLIGHTS_PROXY,
    FAST_FLIGHTS_RETURN_OPTIONS,
    FAST_FLIGHTS_RETURN_SELECTIONS,
    FAST_FLIGHTS_THOROUGH_DATE_PAIRS,
    FAST_FLIGHTS_THOROUGH_LIMIT,
    FAST_FLIGHTS_WORKERS,
    PROVIDER_TIMEOUT_SECONDS,
)
from ..date_windows import (
    calendar_days,
    generate_date_pairs,
    nights,
    resolve_window,
)
from ..destinations import country_name
from ..filters import apply_common_filters, apply_time_filter, sort_results
from ..models import FlightResult, SearchRequest
from ..regions import is_ireland, is_uk_or_ireland, region_for_iata
from ..search_tasks import coverage_notice, plan_search_tasks

_ROUTE_CACHE_TTL = timedelta(minutes=20)
_ROUTE_CACHE: OrderedDict[tuple, tuple[datetime, list[FlightResult]]] = OrderedDict()
_ROUTE_CACHE_LOCK = threading.Lock()
_ROUTE_CACHE_MAX = 512


@lru_cache(maxsize=1)
def _airports() -> dict[str, Any]:
    return airportsdata.load("IATA")


def _airport(code: str) -> dict[str, Any]:
    return _airports().get(code.strip().upper(), {})


def _clock(value: Any) -> Optional[str]:
    if value is None:
        return None
    time_value = getattr(value, "time", None)
    if not time_value:
        return None
    hour = time_value[0] if len(time_value) > 0 else 0
    minute = time_value[1] if len(time_value) > 1 else 0
    return f"{int(hour):02d}:{int(minute):02d}"


def _segment_minutes(segment: Any) -> int:
    duration = getattr(segment, "duration", None)
    if duration is not None:
        try:
            return int(duration)
        except (TypeError, ValueError):
            pass
    departure = getattr(segment, "departure", None)
    arrival = getattr(segment, "arrival", None)
    dep_date = getattr(departure, "date", None)
    arr_date = getattr(arrival, "date", None)
    dep_time = getattr(departure, "time", None) or []
    arr_time = getattr(arrival, "time", None) or []
    if not dep_date or not arr_date:
        return 0
    try:
        start = datetime(
            dep_date[0],
            dep_date[1],
            dep_date[2],
            dep_time[0] if len(dep_time) > 0 else 0,
            dep_time[1] if len(dep_time) > 1 else 0,
        )
        end = datetime(
            arr_date[0],
            arr_date[1],
            arr_date[2],
            arr_time[0] if len(arr_time) > 0 else 0,
            arr_time[1] if len(arr_time) > 1 else 0,
        )
        return max(0, int((end - start).total_seconds() // 60))
    except (TypeError, ValueError, IndexError):
        return 0


def _leg_stops(flight: Any) -> int:
    segments = list(getattr(flight, "flights", []) or [])
    return max(0, len(segments) - 1)


def _airline_codes(flight: Any) -> list[str]:
    codes: list[str] = []
    for segment in getattr(flight, "flights", []) or []:
        code = getattr(segment, "airline_code", "") or ""
        if code and code not in codes:
            codes.append(code)
    return codes


def _normalise(
    outbound: Any,
    returning: Any,
    departure: date,
    returning_date: date,
    q: Any,
    return_query: Any,
) -> Optional[FlightResult]:
    outbound_segments = list(getattr(outbound, "flights", []) or [])
    return_segments = list(getattr(returning, "flights", []) or [])
    if not outbound_segments or not return_segments:
        return None

    origin = getattr(outbound_segments[0].from_airport, "code", "") or ""
    destination = getattr(outbound_segments[-1].to_airport, "code", "") or ""
    if not origin or not destination:
        return None

    airport = _airport(destination)
    country_code = (airport.get("country") or "").upper()
    if is_ireland(country_code):
        return None

    price = getattr(returning, "price", None)
    if price is None:
        price = getattr(outbound, "price", None)
    if price is None:
        return None

    duration = 0
    for segment in outbound_segments + return_segments:
        duration += _segment_minutes(segment)

    outbound_stops = _leg_stops(outbound)
    return_stops = _leg_stops(returning)
    stops = max(outbound_stops, return_stops)

    codes: list[str] = []
    for flight in (outbound, returning):
        for code in _airline_codes(flight):
            if code not in codes:
                codes.append(code)

    booking_url = None
    try:
        final_query = select_flight(return_query, returning)
        booking_url = build_booking_url(
            final_query.base,
            getattr(final_query, "selected_legs", None),
        )
    except Exception:
        booking_url = None

    return FlightResult(
        origin=origin,
        destination=destination,
        destination_city=airport.get("city") or destination,
        destination_country=country_name(country_code) or destination,
        region=region_for_iata(destination),
        departure_date=departure.isoformat(),
        return_date=returning_date.isoformat(),
        departure_time=_clock(outbound_segments[0].departure),
        return_time=_clock(return_segments[0].departure),
        price=float(price),
        currency=CURRENCY,
        duration_minutes=duration or None,
        stops=stops,
        airlines=codes,
        airline_names=codes,
        booking_url=booking_url,
        calendar_days=calendar_days(departure, returning_date),
        nights=nights(departure, returning_date),
        source="fast_flights",
    )


def _evenly_spaced(items: list[tuple[date, date]], limit: int) -> list[tuple[date, date]]:
    if len(items) <= limit:
        return items
    if limit == 1:
        return [items[0]]
    indexes = {
        round(index * (len(items) - 1) / (limit - 1)) for index in range(limit)
    }
    return [items[index] for index in sorted(indexes)]


def _date_pairs(request: SearchRequest, start: date, end: date) -> list[tuple[date, date]]:
    if request.search_depth == "max":
        limit = FAST_FLIGHTS_ALL_DATE_PAIRS
    elif request.search_depth == "thorough":
        limit = FAST_FLIGHTS_THOROUGH_DATE_PAIRS
    else:
        limit = FAST_FLIGHTS_DATE_PAIRS
    pairs = generate_date_pairs(request, start, end)
    if request.date_mode == "range":
        return _evenly_spaced(pairs, min(4, len(pairs)))
    return _evenly_spaced(pairs, limit)


def _cache_get(key: tuple) -> Optional[list[FlightResult]]:
    now = datetime.now(timezone.utc)
    with _ROUTE_CACHE_LOCK:
        cached = _ROUTE_CACHE.get(key)
        if cached is None:
            return None
        cached_at, results = cached
        if now - cached_at >= _ROUTE_CACHE_TTL:
            _ROUTE_CACHE.pop(key, None)
            return None
        _ROUTE_CACHE.move_to_end(key)
        return [result.model_copy(deep=True) for result in results]


def _cache_set(key: tuple, results: list[FlightResult]) -> None:
    with _ROUTE_CACHE_LOCK:
        _ROUTE_CACHE[key] = (
            datetime.now(timezone.utc),
            [result.model_copy(deep=True) for result in results],
        )
        _ROUTE_CACHE.move_to_end(key)
        while len(_ROUTE_CACHE) > _ROUTE_CACHE_MAX:
            _ROUTE_CACHE.popitem(last=False)


def _fetch_with_retry(func, *args, **kwargs):
    last_exception: Optional[Exception] = None
    for attempt in range(3):
        try:
            return func(*args, **kwargs)
        except RuntimeError as exc:
            last_exception = exc
            if "429" in str(exc) and attempt < 2:
                time.sleep(3 * (attempt + 1))
                continue
            raise
    if last_exception is not None:
        raise last_exception
    return func(*args, **kwargs)


def _search_route(
    origin: str,
    destination: str,
    departure: date,
    returning: date,
    max_stops: Optional[int],
) -> list[FlightResult]:
    key = (origin, destination, departure.isoformat(), returning.isoformat(), max_stops)
    cached = _cache_get(key)
    if cached is not None:
        return cached

    q = create_query(
        flights=[
            FlightQuery(
                date=departure.isoformat(),
                from_airport=origin,
                to_airport=destination,
                max_stops=max_stops,
            ),
            FlightQuery(
                date=returning.isoformat(),
                from_airport=destination,
                to_airport=origin,
                max_stops=max_stops,
            ),
        ],
        trip="round-trip",
        seat="economy",
        passengers=Passengers(adults=1),
        currency=CURRENCY,
        language="en-GB",
        max_stops=max_stops,
    )

    try:
        outbound_options = _fetch_with_retry(get_flights, q, proxy=FAST_FLIGHTS_PROXY)
    except Exception:
        return []

    flights: list[FlightResult] = []
    outbound_limit = max(1, FAST_FLIGHTS_RETURN_SELECTIONS)
    return_limit = max(1, FAST_FLIGHTS_RETURN_OPTIONS)
    for outbound in list(outbound_options)[:outbound_limit]:
        try:
            return_query = select_flight(q, outbound)
            return_options = _fetch_with_retry(
                get_return_flights, return_query, proxy=FAST_FLIGHTS_PROXY
            )
        except Exception:
            continue
        for returning_option in list(return_options)[:return_limit]:
            try:
                result = _normalise(
                    outbound,
                    returning_option,
                    departure,
                    returning,
                    q,
                    return_query,
                )
            except Exception:
                continue
            if result is not None:
                flights.append(result)

    _cache_set(key, flights)
    return flights


def search_with_fast_flights(
    request: SearchRequest,
) -> tuple[list[FlightResult], Optional[str]]:
    try:
        start, end = resolve_window(request)
    except ValueError as exc:
        return [], str(exc)

    date_pairs = _date_pairs(request, start, end)
    if not date_pairs:
        return [], "No valid outbound/return dates fit these weekday and length filters."

    max_stops = 0 if request.direct and not request.indirect else None
    max_requests = (
        FAST_FLIGHTS_ALL_MAX_REQUESTS
        if request.search_depth == "max"
        else FAST_FLIGHTS_MAX_REQUESTS
    )
    plan = plan_search_tasks(request, date_pairs, max_requests)
    tasks = plan.tasks
    notice = coverage_notice(plan, "fast-flights")
    if not tasks:
        return [], "No routes matched the selected regions."

    results: list[FlightResult] = []
    errors: list[str] = []
    with ThreadPoolExecutor(max_workers=FAST_FLIGHTS_WORKERS) as pool:
        futures = {
            pool.submit(
                _search_route,
                origin,
                destination,
                departure,
                returning,
                max_stops,
            ): (origin, destination)
            for origin, destination, departure, returning in tasks
        }
        for future in as_completed(futures):
            try:
                results.extend(future.result())
            except Exception as exc:  # pragma: no cover - defensive
                origin, destination = futures[future]
                errors.append(f"{origin}->{destination}: {exc}")

    flights = apply_common_filters(results, request, start, end)
    flights = apply_time_filter(flights, request)
    flights = sort_results(flights, request.sort_by)

    if flights:
        return flights, notice
    if errors:
        message = (
            "fast-flights could not check some routes "
            f"({'; '.join(errors[:2])})."
        )
    else:
        message = "fast-flights returned no fares for these dates and filters."
    return [], " ".join(part for part in (message, notice) if part)
