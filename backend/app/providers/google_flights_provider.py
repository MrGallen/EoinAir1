"""Free Google Flights provider using swoop's shopping RPC.

The deals feed ignores requested dates, so this provider fans out over a
curated destination list and calls the exact-date shopping endpoint. It is
slower than Ryanair but returns real dates, times and all airlines without an
API key.
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from typing import Any, Optional
from urllib.parse import quote_plus

import airportsdata
from swoop import SwoopError, TransportConfig, search

from ..config import (
    CACHE_TTL_MINUTES,
    CURRENCY,
    GOOGLE_FLIGHTS_ALL_DATE_PAIRS,
    GOOGLE_FLIGHTS_ALL_MAX_REQUESTS,
    GOOGLE_FLIGHTS_DATE_PAIRS,
    GOOGLE_FLIGHTS_MAX_REQUESTS,
    GOOGLE_FLIGHTS_THOROUGH_DATE_PAIRS,
    GOOGLE_FLIGHTS_WORKERS,
    PROVIDER_TIMEOUT_SECONDS,
    SWOOP_COUNTRY,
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

_ROUTE_CACHE_TTL = timedelta(minutes=CACHE_TTL_MINUTES)
_ROUTE_CACHE: OrderedDict[tuple, tuple[datetime, list[FlightResult]]] = OrderedDict()
_ROUTE_CACHE_LOCK = threading.Lock()
_ROUTE_CACHE_MAX = 512


@lru_cache(maxsize=1)
def _airports() -> dict[str, Any]:
    return airportsdata.load("IATA")


def _airport(code: str) -> dict[str, Any]:
    return _airports().get(code.strip().upper(), {})


def _transport() -> TransportConfig:
    return TransportConfig(
        country=SWOOP_COUNTRY,
        timeout=PROVIDER_TIMEOUT_SECONDS,
        retries=2,
    )


def _clock(value: Optional[tuple[int, int]]) -> Optional[str]:
    if not value or len(value) < 2:
        return None
    return f"{int(value[0]):02d}:{int(value[1]):02d}"


def _itinerary_stops(itinerary: Any) -> Optional[int]:
    if itinerary is None:
        return None
    stops = getattr(itinerary, "stop_count", None)
    if stops is not None:
        return int(stops)
    layovers = getattr(itinerary, "layovers", None)
    return len(layovers) if layovers is not None else None


def _itinerary_airlines(itinerary: Any) -> tuple[list[str], list[str]]:
    codes: list[str] = []
    names: list[str] = []
    if itinerary is None:
        return codes, names

    for segment in getattr(itinerary, "segments", []) or []:
        code = getattr(segment, "airline", "") or ""
        name = getattr(segment, "airline_name", "") or ""
        if code and code not in codes:
            codes.append(code)
        if name and name not in names:
            names.append(name)

    if not codes:
        code = getattr(itinerary, "airline_code", "") or ""
        if code:
            codes.append(code)
    for name in getattr(itinerary, "airline_names", []) or []:
        if name and name not in names:
            names.append(name)
    return codes, names


def _booking_url(
    origin: str,
    destination: str,
    departure: date,
    returning: date,
) -> str:
    query = quote_plus(
        f"Flights from {origin} to {destination} on {departure.isoformat()} "
        f"through {returning.isoformat()}"
    )
    return f"https://www.google.com/travel/flights?q={query}"


def _normalise_option(
    option: Any,
    departure: date,
    returning: date,
) -> Optional[FlightResult]:
    legs = list(getattr(option, "legs", []) or [])
    if not legs:
        return None

    outbound = legs[0]
    outbound_itinerary = getattr(outbound, "itinerary", None)
    origin = getattr(outbound, "origin", "") or ""
    destination = getattr(outbound, "destination", "") or ""
    if outbound_itinerary is None or not origin or not destination:
        return None

    return_itinerary = getattr(legs[1], "itinerary", None) if len(legs) > 1 else None

    airport = _airport(destination)
    country_code = (airport.get("country") or "").upper()
    if is_ireland(country_code):
        return None

    price = getattr(option, "price", None)
    if price is None:
        return None

    duration = 0
    for itinerary in (outbound_itinerary, return_itinerary):
        travel_time = getattr(itinerary, "travel_time", 0) or 0
        duration += int(travel_time)

    stops = _itinerary_stops(outbound_itinerary)
    return_stops = _itinerary_stops(return_itinerary)
    if return_stops is not None:
        stops = return_stops if stops is None else max(stops, return_stops)

    codes, names = _itinerary_airlines(outbound_itinerary)
    return_codes, return_names = _itinerary_airlines(return_itinerary)
    for code in return_codes:
        if code not in codes:
            codes.append(code)
    for name in return_names:
        if name not in names:
            names.append(name)

    return FlightResult(
        origin=origin,
        destination=destination,
        destination_city=airport.get("city") or destination,
        destination_country=country_name(country_code) or destination,
        region=region_for_iata(destination),
        departure_date=departure.isoformat(),
        return_date=returning.isoformat(),
        departure_time=_clock(getattr(outbound_itinerary, "departure_time", None)),
        return_time=_clock(getattr(return_itinerary, "departure_time", None)),
        price=float(price),
        currency=getattr(option, "currency", None) or CURRENCY,
        duration_minutes=duration or None,
        stops=stops,
        airlines=codes,
        airline_names=names,
        booking_url=_booking_url(origin, destination, departure, returning),
        calendar_days=calendar_days(departure, returning),
        nights=nights(departure, returning),
        source="google_flights",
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
        limit = GOOGLE_FLIGHTS_ALL_DATE_PAIRS
    elif request.search_depth == "thorough":
        limit = GOOGLE_FLIGHTS_THOROUGH_DATE_PAIRS
    else:
        limit = GOOGLE_FLIGHTS_DATE_PAIRS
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

    for attempt in range(3):
        try:
            result = search(
                origin,
                destination,
                departure.isoformat(),
                return_date=returning.isoformat(),
                max_stops=max_stops,
                transport=_transport(),
                max_results=5,
            )
            flights = [
                flight
                for option in getattr(result, "results", []) or []
                if (flight := _normalise_option(option, departure, returning)) is not None
            ]
            _cache_set(key, flights)
            return flights
        except SwoopError as exc:
            message = str(exc).lower()
            if ("429" in message or "rate limit" in message) and attempt < 2:
                time.sleep(4 * (attempt + 1))
                continue
            raise


def search_with_google_flights(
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
        GOOGLE_FLIGHTS_ALL_MAX_REQUESTS
        if request.search_depth == "max"
        else GOOGLE_FLIGHTS_MAX_REQUESTS
    )
    plan = plan_search_tasks(request, date_pairs, max_requests)
    tasks = plan.tasks
    notice = coverage_notice(plan, "Google Flights")
    if not tasks:
        return [], "No routes matched the selected regions."

    results: list[FlightResult] = []
    errors: list[str] = []
    with ThreadPoolExecutor(max_workers=GOOGLE_FLIGHTS_WORKERS) as pool:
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
            except SwoopError as exc:
                origin, destination = futures[future]
                errors.append(f"{origin}->{destination}: {exc}")
            except Exception as exc:  # pragma: no cover - defensive
                origin, destination = futures[future]
                errors.append(f"{origin}->{destination}: {exc}")

    flights = apply_common_filters(results, request, start, end)
    flights = apply_time_filter(flights, request)
    flights = sort_results(flights, request.sort_by)

    if flights:
        return flights, notice
    if request.return_time_from or request.return_time_to:
        message = (
            "Google Flights does not expose return departure times, so its "
            "results cannot satisfy a return-time filter."
        )
    elif errors:
        message = (
            "Google Flights could not check some routes "
            f"({'; '.join(errors[:2])})."
        )
    else:
        message = "Google Flights returned no fares for these dates and filters."
    return [], " ".join(part for part in (message, notice) if part)

