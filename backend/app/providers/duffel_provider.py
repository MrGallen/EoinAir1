"""Duffel flight provider.

Duffel is an official airline distribution API. It is useful for bookable fares
from carriers that do not expose public search APIs, including easyJet and
Aer Lingus (via Travelport). An access token is required.
"""

from __future__ import annotations

import os
import threading
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from typing import Any, Optional

import airportsdata
import httpx

from ..config import (
    CURRENCY,
    DUFFEL_ALL_DATE_PAIRS,
    DUFFEL_ALL_MAX_REQUESTS,
    DUFFEL_DATE_PAIRS,
    DUFFEL_FAST_LIMIT,
    DUFFEL_MAX_OFFERS,
    DUFFEL_MAX_REQUESTS,
    DUFFEL_SUPPLIER_TIMEOUT_MS,
    DUFFEL_THOROUGH_DATE_PAIRS,
    DUFFEL_THOROUGH_LIMIT,
    DUFFEL_URL,
    DUFFEL_VERSION,
    DUFFEL_WORKERS,
    PROVIDER_TIMEOUT_SECONDS,
    duffel_configured,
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


def _iata(value: Any) -> str:
    if isinstance(value, str):
        return value.strip().upper()
    if isinstance(value, dict):
        for key in ("iata_code", "iata", "code", "id"):
            if value.get(key):
                return str(value[key]).strip().upper()
    for attr in ("iata_code", "iata", "code", "id"):
        value_attr = getattr(value, attr, None)
        if value_attr:
            return str(value_attr).strip().upper()
    return str(value).strip().upper() if value is not None else ""


def _parse_datetime(value: Any) -> Optional[datetime]:
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def _clock(value: Any) -> Optional[str]:
    parsed = _parse_datetime(value)
    return parsed.strftime("%H:%M") if parsed else None


def _minutes(start: Any, end: Any) -> Optional[int]:
    parsed_start = _parse_datetime(start)
    parsed_end = _parse_datetime(end)
    if parsed_start is None or parsed_end is None:
        return None
    return max(0, int((parsed_end - parsed_start).total_seconds() // 60))


def _country_code(value: Any) -> str:
    if isinstance(value, str):
        return value.strip().upper()
    if isinstance(value, dict):
        for key in ("country_code", "country", "code"):
            if value.get(key):
                return str(value[key]).strip().upper()
    for attr in ("country_code", "country", "code"):
        attr_value = getattr(value, attr, None)
        if attr_value:
            return str(attr_value).strip().upper()
    return ""


def _city_name(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        for key in ("city_name", "city", "name"):
            if value.get(key):
                return str(value[key])
    for attr in ("city_name", "city", "name"):
        attr_value = getattr(value, attr, None)
        if attr_value:
            return str(attr_value)
    return ""


def _normalise_offer(
    offer: dict[str, Any],
    origin: str,
    destination: str,
    departure: date,
    returning_date: date,
) -> Optional[FlightResult]:
    slices = list(offer.get("slices") or [])
    if len(slices) < 2:
        return None

    outbound_slice = slices[0] or {}
    inbound_slice = slices[1] or {}
    outbound_segments = list(outbound_slice.get("segments") or [])
    inbound_segments = list(inbound_slice.get("segments") or [])
    if not outbound_segments or not inbound_segments:
        return None

    outbound_destination = _iata(
        (outbound_segments[-1].get("destination") if isinstance(outbound_segments[-1], dict) else getattr(outbound_segments[-1], "destination", None))
    )
    if not outbound_destination:
        outbound_destination = destination
    final_destination = outbound_destination or destination

    airport = _airport(final_destination)
    country_code = _country_code(
        airport.get("country") if isinstance(airport, dict) else getattr(airport, "country", None)
    )
    if not country_code:
        country_code = _country_code(
            outbound_segments[-1].get("destination") if isinstance(outbound_segments[-1], dict) else getattr(outbound_segments[-1], "destination", None)
        )
    if is_ireland(country_code) or is_ireland(
        _city_name(outbound_segments[-1].get("destination") if isinstance(outbound_segments[-1], dict) else getattr(outbound_segments[-1], "destination", None))
    ):
        return None

    price_raw = offer.get("total_amount")
    if price_raw is None:
        return None
    try:
        price = float(price_raw)
    except (TypeError, ValueError):
        return None

    duration = 0
    for segment in outbound_segments + inbound_segments:
        if isinstance(segment, dict):
            minutes = _minutes(segment.get("departing_at"), segment.get("arriving_at"))
        else:
            minutes = _minutes(
                getattr(segment, "departing_at", None),
                getattr(segment, "arriving_at", None),
            )
        if minutes is not None:
            duration += minutes

    outbound_stops = max(0, len(outbound_segments) - 1)
    inbound_stops = max(0, len(inbound_segments) - 1)
    stops = max(outbound_stops, inbound_stops)

    airlines: list[str] = []
    airline_names: list[str] = []
    for segment in outbound_segments + inbound_segments:
        if isinstance(segment, dict):
            carrier = segment.get("operating_carrier") or segment.get("marketing_carrier") or {}
        else:
            carrier = getattr(segment, "operating_carrier", None) or getattr(segment, "marketing_carrier", None) or {}
        code = _iata(carrier.get("iata_code") if isinstance(carrier, dict) else getattr(carrier, "iata_code", None))
        name = ""
        if isinstance(carrier, dict):
            name = carrier.get("name") or ""
        else:
            name = getattr(carrier, "name", "") or ""
        if code and code not in airlines:
            airlines.append(code)
        if name and name not in airline_names:
            airline_names.append(name)

    if isinstance(outbound_segments[0], dict):
        outbound_departure_raw = outbound_segments[0].get("departing_at")
        inbound_departure_raw = inbound_segments[0].get("departing_at")
    else:
        outbound_departure_raw = getattr(outbound_segments[0], "departing_at", None)
        inbound_departure_raw = getattr(inbound_segments[0], "departing_at", None)

    currency = offer.get("total_currency") or CURRENCY

    return FlightResult(
        origin=origin,
        destination=final_destination,
        destination_city=airport.get("city") if isinstance(airport, dict) else (getattr(airport, "city", None) or final_destination),
        destination_country=country_name(country_code) or final_destination,
        region=region_for_iata(final_destination),
        departure_date=departure.isoformat(),
        return_date=returning_date.isoformat(),
        departure_time=_clock(outbound_departure_raw),
        return_time=_clock(inbound_departure_raw),
        price=price,
        currency=currency,
        duration_minutes=duration or None,
        stops=stops,
        airlines=airlines,
        airline_names=airline_names or airlines,
        booking_url=None,
        calendar_days=calendar_days(departure, returning_date),
        nights=nights(departure, returning_date),
        source="duffel",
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
        limit = DUFFEL_ALL_DATE_PAIRS
    elif request.search_depth == "thorough":
        limit = DUFFEL_THOROUGH_DATE_PAIRS
    else:
        limit = DUFFEL_DATE_PAIRS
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
    request: SearchRequest,
) -> list[FlightResult]:
    if not duffel_configured():
        return []

    key = (
        origin,
        destination,
        departure.isoformat(),
        returning.isoformat(),
        request.direct,
        request.indirect,
    )
    cached = _cache_get(key)
    if cached is not None:
        return cached

    max_connections = 0 if request.direct and not request.indirect else 1
    payload = {
        "data": {
            "slices": [
                {
                    "origin": origin,
                    "destination": destination,
                    "departure_date": departure.isoformat(),
                },
                {
                    "origin": destination,
                    "destination": origin,
                    "departure_date": returning.isoformat(),
                },
            ],
            "passengers": [{"type": "adult"}],
            "cabin_class": "economy",
            "max_connections": max_connections,
        }
    }
    params = {
        "return_offers": "true",
        "supplier_timeout": DUFFEL_SUPPLIER_TIMEOUT_MS,
    }

    try:
        with httpx.Client(timeout=PROVIDER_TIMEOUT_SECONDS) as client:
            response = client.post(
                DUFFEL_URL,
                json=payload,
                params=params,
                headers={
                    "Authorization": f"Bearer {os.getenv('DUFFEL_API_KEY', '').strip()}",
                    "Duffel-Version": DUFFEL_VERSION,
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                },
            )
            response.raise_for_status()
            body = response.json()
    except (httpx.HTTPError, ValueError):
        return []

    data = body.get("data") if isinstance(body, dict) else None
    offers = []
    if isinstance(data, dict):
        offers = data.get("offers") or []
    elif isinstance(data, list):
        offers = data

    if not offers:
        offers = body.get("offers", []) if isinstance(body, dict) else []

    results: list[FlightResult] = []
    sorted_offers = sorted(
        offers,
        key=lambda item: float(item.get("total_amount") or 0)
        if isinstance(item, dict)
        else 0,
    )
    for offer in sorted_offers[:DUFFEL_MAX_OFFERS]:
        if not isinstance(offer, dict):
            continue
        result = _normalise_offer(
            offer,
            origin,
            destination,
            departure,
            returning,
        )
        if result is not None:
            results.append(result)

    _cache_set(key, results)
    return results


def search_with_duffel(
    request: SearchRequest,
) -> tuple[list[FlightResult], Optional[str]]:
    if not duffel_configured():
        return [], "Duffel is not configured. Set DUFFEL_API_KEY to enable it."

    try:
        start, end = resolve_window(request)
    except ValueError as exc:
        return [], str(exc)

    date_pairs = _date_pairs(request, start, end)
    if not date_pairs:
        return [], "No valid outbound/return dates fit these weekday and length filters."

    max_connections = 0 if request.direct and not request.indirect else 1
    max_requests = (
        DUFFEL_ALL_MAX_REQUESTS
        if request.search_depth == "max"
        else DUFFEL_MAX_REQUESTS
    )
    plan = plan_search_tasks(request, date_pairs, max_requests)
    tasks = plan.tasks
    notice = coverage_notice(plan, "Duffel")
    if not tasks:
        return [], "No routes matched the selected regions."

    results: list[FlightResult] = []
    errors: list[str] = []
    with ThreadPoolExecutor(max_workers=DUFFEL_WORKERS) as pool:
        futures = {
            pool.submit(
                _search_route,
                origin,
                destination,
                departure,
                returning,
                request,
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
        message = f"Duffel could not check some routes ({'; '.join(errors[:2])})."
    else:
        message = "Duffel returned no fares for these dates and filters."
    return [], " ".join(part for part in (message, notice) if part)
