"""Aer Lingus fares from the public Sputnik service used by aerlingus.com.

Sputnik exposes one-way cached fares without departure times or stop counts.
EoinAir therefore combines an outbound and a return one-way fare and only
claims direct results, which are requested with the NONSTOP route filter.
"""

from __future__ import annotations

import json
import threading
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional
from urllib.parse import urlencode

import httpx

from ..config import (
    AERLINGUS_API_KEY,
    AERLINGUS_FARES_PER_ROUTE,
    AERLINGUS_SPUTNIK_URL,
    AERLINGUS_WIDEN_DATE_DAYS,
    AERLINGUS_WORKERS,
    CURRENCY,
    PROVIDER_TIMEOUT_SECONDS,
    aerlingus_configured,
)
from ..date_windows import (
    calendar_days,
    date_pair_allowed,
    nights,
    range_bounds,
    resolve_window,
)
from ..destination_targets import destination_airports
from ..filters import apply_common_filters, sort_results
from ..models import FlightResult, SearchRequest
from ..regions import region_for_iata
from ..route_universe import plan_candidate_route_pairs

_WEEKDAYS = {
    "Mon": "MON",
    "Tue": "TUE",
    "Wed": "WED",
    "Thu": "THU",
    "Fri": "FRI",
    "Sat": "SAT",
    "Sun": "SUN",
}
_HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-IE,en;q=0.9",
    "Content-Type": "application/json",
    "Origin": "https://www.aerlingus.com",
    "Referer": "https://www.aerlingus.com/",
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131 Safari/537.36"
    ),
}
_ROUTES_LIMIT = 100
_FARES_LIMIT = 100
_CACHE_TTL = timedelta(minutes=20)
_CACHE_MAX = 256
_CACHE: OrderedDict[str, tuple[datetime, list["_Leg"]]] = OrderedDict()
_CACHE_LOCK = threading.Lock()


class _SputnikError(Exception):
    """A Sputnik response that should be reported to the user."""


@dataclass(frozen=True)
class _Leg:
    origin: str
    destination: str
    city: str
    country: str
    departure: date
    price: float
    currency: str


def _cache_get(key: str) -> Optional[list["_Leg"]]:
    now = datetime.now(timezone.utc)
    with _CACHE_LOCK:
        cached = _CACHE.get(key)
        if cached is None:
            return None
        cached_at, legs = cached
        if now - cached_at >= _CACHE_TTL:
            _CACHE.pop(key, None)
            return None
        _CACHE.move_to_end(key)
        return legs


def _cache_set(key: str, legs: list["_Leg"]) -> None:
    with _CACHE_LOCK:
        _CACHE[key] = (datetime.now(timezone.utc), legs)
        _CACHE.move_to_end(key)
        while len(_CACHE) > _CACHE_MAX:
            _CACHE.popitem(last=False)


def _booking_url(
    origin: str,
    destination: str,
    departure: date,
    returning: date,
) -> str:
    query = urlencode(
        [
            ("sourceAirportCode_0", origin),
            ("destinationAirportCode_0", destination),
            ("departureDate_0", departure.isoformat()),
            ("numAdults", 1),
            ("numYoungAdults", 0),
            ("numChildren", 0),
            ("numInfants", 0),
            ("fareCategory", "ECONOMY"),
            ("locale", "en"),
            ("groupBooking", "false"),
            ("fareType", "RETURN"),
            ("sourceAirportCode_1", destination),
            ("destinationAirportCode_1", origin),
            ("departureDate_1", returning.isoformat()),
        ]
    )
    return f"https://www.aerlingus.com/html/flightSearchResult.html?{query}"


def _parse_date(value: Any) -> Optional[date]:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _leg_from_fare(fare: dict[str, Any]) -> Optional[_Leg]:
    leg = fare.get("outboundFlight") or {}
    origin = str(leg.get("departureAirportIataCode") or "").upper()
    destination = str(leg.get("arrivalAirportIataCode") or "").upper()
    departure = _parse_date(fare.get("departureDate"))
    price_spec = fare.get("priceSpecification") or {}
    price = price_spec.get("totalPrice")
    if not origin or not destination or departure is None or price is None:
        return None

    destination_info = leg.get("destination") or {}
    city = (
        (destination_info.get("city") or {}).get("name")
        or (destination_info.get("airport") or {}).get("name")
        or destination
    )
    country = (destination_info.get("country") or {}).get("name") or ""
    return _Leg(
        origin=origin,
        destination=destination,
        city=city,
        country=country,
        departure=departure,
        price=float(price),
        currency=price_spec.get("currencyCode") or CURRENCY,
    )


def _post(
    origins: list[str],
    destinations: list[str],
    departure_start: date,
    departure_end: date,
    weekdays: Optional[list[str]],
) -> list[_Leg]:
    body: dict[str, Any] = {
        "autoSettings": {"language": "en", "market": "ie"},
        "origins": origins,
        "destinations": destinations,
        "journeyType": "ONE_WAY",
        "departure": {
            "start": departure_start.isoformat(),
            "end": departure_end.isoformat(),
        },
        "faresPerRoute": AERLINGUS_FARES_PER_ROUTE,
        "routesLimit": _ROUTES_LIMIT,
        "faresLimit": _FARES_LIMIT,
        "travelClasses": ["ECONOMY"],
        "flightStopCount": {"maximum": 0},
    }
    if weekdays:
        body["weekDays"] = weekdays

    cache_key = json.dumps(body, sort_keys=True)
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    response = httpx.post(
        AERLINGUS_SPUTNIK_URL,
        headers={**_HEADERS, "em-api-key": AERLINGUS_API_KEY},
        json=body,
        timeout=PROVIDER_TIMEOUT_SECONDS,
    )
    if response.status_code in (401, 403):
        raise _SputnikError(
            f"Aer Lingus Sputnik rejected the key (HTTP {response.status_code}); "
            "set AERLINGUS_API_KEY to a current key."
        )
    if response.status_code == 429:
        raise _SputnikError(
            "Aer Lingus Sputnik is rate limiting requests; try again later."
        )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, list):
        legs: list[_Leg] = []
    else:
        legs = [
            leg
            for fare in payload
            if isinstance(fare, dict)
            and (leg := _leg_from_fare(fare)) is not None
        ]
    _cache_set(cache_key, legs)
    return legs


def _post_widened(
    origins: list[str],
    destinations: list[str],
    departure_start: date,
    departure_end: date,
    weekdays: Optional[list[str]],
) -> list[_Leg]:
    legs = _post(
        origins,
        destinations,
        departure_start,
        departure_end,
        weekdays,
    )
    if legs or AERLINGUS_WIDEN_DATE_DAYS <= 0:
        return legs
    widened_start = max(
        date.today(),
        departure_start - timedelta(days=AERLINGUS_WIDEN_DATE_DAYS),
    )
    widened_end = departure_end + timedelta(days=AERLINGUS_WIDEN_DATE_DAYS)
    if (widened_start, widened_end) == (departure_start, departure_end):
        return legs
    return _post(
        origins,
        destinations,
        widened_start,
        widened_end,
        weekdays,
    )


def _weekdays(days: list[str], request: SearchRequest) -> Optional[list[str]]:
    if request.date_mode != "flexible":
        return None
    mapped = [_WEEKDAYS[day] for day in days if day in _WEEKDAYS]
    return mapped if len(mapped) < len(_WEEKDAYS) else None


def _combine(
    request: SearchRequest,
    outbound: list[_Leg],
    inbound: list[_Leg],
    window_start: date,
    window_end: date,
) -> list[FlightResult]:
    inbound_by_origin: dict[str, list[_Leg]] = {}
    for leg in inbound:
        inbound_by_origin.setdefault(leg.origin, []).append(leg)

    results: list[FlightResult] = []
    for out in outbound:
        for back in inbound_by_origin.get(out.destination, []):
            if back.destination != out.origin:
                continue
            if back.departure <= out.departure:
                continue
            if not date_pair_allowed(
                out.departure,
                back.departure,
                request,
                window_start,
                window_end,
            ):
                continue

            price = out.price + back.price
            results.append(
                FlightResult(
                    origin=out.origin,
                    destination=out.destination,
                    destination_city=out.city,
                    destination_country=out.country or out.destination,
                    region=region_for_iata(out.destination),
                    departure_date=out.departure.isoformat(),
                    return_date=back.departure.isoformat(),
                    price=price,
                    currency=out.currency or back.currency or CURRENCY,
                    stops=0,
                    airlines=["EI"],
                    airline_names=["Aer Lingus"],
                    booking_url=_booking_url(
                        out.origin,
                        out.destination,
                        out.departure,
                        back.departure,
                    ),
                    calendar_days=calendar_days(out.departure, back.departure),
                    nights=nights(out.departure, back.departure),
                    source="aerlingus",
                )
            )
    return results


def _search_origin(
    origin: str,
    destinations: list[str],
    request: SearchRequest,
    out_start: date,
    out_end: date,
    ret_start: date,
    ret_end: date,
    window_start: date,
    window_end: date,
) -> tuple[list[FlightResult], Optional[str]]:
    try:
        outbound = _post_widened(
            [origin],
            destinations,
            out_start,
            out_end,
            _weekdays(request.outbound_days, request),
        )
        if not outbound:
            return [], None

        return_origins = sorted({leg.destination for leg in outbound})[:_ROUTES_LIMIT]
        inbound = _post_widened(
            return_origins,
            [origin],
            ret_start,
            ret_end,
            _weekdays(request.return_days, request),
        )
    except (_SputnikError, httpx.HTTPError, ValueError) as exc:
        return [], f"Aer Lingus {origin}: {exc}"

    return _combine(
        request,
        outbound,
        inbound,
        window_start,
        window_end,
    ), None


def _destinations_by_origin(request: SearchRequest) -> dict[str, list[str]]:
    explicit = destination_airports(request)
    if explicit is not None:
        return {
            origin: sorted(code for code in explicit if code != origin)[:_ROUTES_LIMIT]
            for origin in request.origins
        }

    grouped: dict[str, list[str]] = {}
    for origin, destination in plan_candidate_route_pairs(request).pairs:
        grouped.setdefault(origin, []).append(destination)
    return {
        origin: list(dict.fromkeys(codes))[:_ROUTES_LIMIT]
        for origin, codes in grouped.items()
    }


def search_with_aerlingus(
    request: SearchRequest,
) -> tuple[list[FlightResult], Optional[str]]:
    if not aerlingus_configured():
        return [], "Aer Lingus is not configured."
    if request.has_time_filter():
        return [], (
            "Aer Lingus Sputnik fares do not expose departure times; "
            "use Google Flights or Ryanair for time filtering."
        )
    if request.indirect and not request.direct:
        return [], (
            "Aer Lingus Sputnik fares do not expose stop counts; "
            "indirect-only searches are skipped."
        )

    try:
        start, end = resolve_window(request)
    except ValueError as exc:
        return [], str(exc)

    if request.date_mode == "range":
        out_start, out_end, ret_start, ret_end = range_bounds(request)
    elif request.date_mode == "exact":
        out_start = out_end = start
        ret_start = ret_end = end
    else:
        out_start, out_end, ret_start, ret_end = start, end, start, end

    by_origin = _destinations_by_origin(request)
    results: list[FlightResult] = []
    errors: list[str] = []
    origins = list(dict.fromkeys(request.origins))
    with ThreadPoolExecutor(
        max_workers=min(AERLINGUS_WORKERS, max(1, len(origins)))
    ) as pool:
        futures = {
            pool.submit(
                _search_origin,
                origin,
                by_origin.get(origin, []),
                request,
                out_start,
                out_end,
                ret_start,
                ret_end,
                start,
                end,
            ): origin
            for origin in origins
        }
        for future in as_completed(futures):
            provider_results, error = future.result()
            results.extend(provider_results)
            if error:
                errors.append(error)

    flights = apply_common_filters(results, request, start, end)
    flights = sort_results(flights, request.sort_by)
    notice = " ".join(dict.fromkeys(errors[:2])) or None
    return flights, notice
