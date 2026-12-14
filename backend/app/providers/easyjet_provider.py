"""Open-source easyJet provider.

The approach is adapted from the MIT-licensed splitfare project. easyJet has
no public API; its homepage fare-calendar endpoint is Akamai-gated. It works
from a residential IP when browser session cookies are supplied through
``EASYJET_COOKIES`` (a raw cookie string, Netscape cookies.txt, or JSON).
"""

from __future__ import annotations

import json
import os
import re
import threading
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

import airportsdata
import httpx

from ..config import (
    CURRENCY,
    EASYJET_AVAILABILITY_URL,
    EASYJET_COOKIES,
    EASYJET_MAX_REQUESTS,
    EASYJET_WORKERS,
    PROVIDER_TIMEOUT_SECONDS,
    easyjet_configured,
)
from ..date_windows import calendar_days, nights, range_bounds, resolve_window
from ..destinations import country_name
from ..filters import apply_common_filters, apply_time_filter, sort_results
from ..models import FlightResult, SearchRequest
from ..regions import is_ireland, is_uk_or_ireland, region_for_iata
from ..search_tasks import coverage_notice, plan_search_tasks

EASYJET_MARKET_GROUPS = {"BFS": "*BE", "BHD": "*BE"}
EASYJET_MARKET_NAMES = {
    "BFS": "Belfast",
    "BHD": "Belfast",
    "DUB": "Dublin",
    "NOC": "Knock",
    "LDY": "Derry",
    "SNN": "Shannon",
}

_TIME_RE = re.compile(r"([01]?\d|2[0-3]):([0-5]\d)")

_ROUTE_CACHE_TTL = timedelta(minutes=20)
_ROUTE_CACHE: OrderedDict[tuple, tuple[datetime, list[FlightResult]]] = OrderedDict()
_ROUTE_CACHE_LOCK = threading.Lock()
_ROUTE_CACHE_MAX = 512


@lru_cache(maxsize=1)
def _airports() -> dict[str, Any]:
    return airportsdata.load("IATA")


def _airport(code: str) -> dict[str, Any]:
    return _airports().get(code.strip().upper(), {})


def _origin_code(origin: str) -> str:
    return EASYJET_MARKET_GROUPS.get(origin.upper(), origin.upper())


def _market_name(origin: str) -> str:
    return EASYJET_MARKET_NAMES.get(origin.upper(), origin.upper())


def _cookie_header() -> Optional[str]:
    value = (EASYJET_COOKIES or os.getenv("EASYJET_COOKIES", "")).strip()
    if not value:
        return None

    path = Path(value)
    if not path.exists():
        return value

    try:
        text = path.read_text()
    except OSError:
        return None

    try:
        data = json.loads(text)
    except ValueError:
        data = None

    if isinstance(data, list):
        pairs = [
            f"{item.get('name')}={item.get('value')}"
            for item in data
            if isinstance(item, dict) and item.get("name")
        ]
        return "; ".join(pairs) or None
    if isinstance(data, dict):
        return "; ".join(f"{key}={val}" for key, val in data.items()) or None

    pairs = []
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) >= 7:
            pairs.append(f"{parts[5]}={parts[6]}")
    return "; ".join(pairs) or None


def _parse_datetime(value: Any) -> Optional[datetime]:
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    text = str(value).strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


def _date_text(value: Any) -> Optional[str]:
    parsed = _parse_datetime(value)
    if parsed is not None:
        return parsed.date().isoformat()
    if isinstance(value, str) and len(value) >= 10:
        return value[:10]
    return None


def _clock(value: Any) -> Optional[str]:
    if not value:
        return None
    text = str(value)
    match = _TIME_RE.search(text)
    if match:
        return f"{int(match.group(1)):02d}:{match.group(2)}"
    parsed = _parse_datetime(text)
    return parsed.strftime("%H:%M") if parsed else None


def _minutes(start: Optional[str], end: Optional[str]) -> Optional[int]:
    if not start or not end:
        return None
    try:
        start_minutes = int(start[:2]) * 60 + int(start[3:5])
        end_minutes = int(end[:2]) * 60 + int(end[3:5])
    except (ValueError, IndexError):
        return None
    if end_minutes < start_minutes:
        end_minutes += 24 * 60
    return end_minutes - start_minutes


def _price(value: Any) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, dict):
        for key in ("amount", "value", "price", "total", "lowestFare"):
            if value.get(key) is not None:
                return _price(value.get(key))
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).replace(",", "").strip()
    match = re.search(r"-?\d+(?:\.\d+)?", text)
    if not match:
        return None
    try:
        return float(match.group(0))
    except ValueError:
        return None


def _walk_rows(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if not isinstance(payload, dict):
        return []
    rows: list[dict[str, Any]] = []
    for key in (
        "availability",
        "fares",
        "days",
        "results",
        "data",
        "outbound",
        "inbound",
        "flights",
        "prices",
    ):
        value = payload.get(key)
        if isinstance(value, list):
            rows.extend(item for item in value if isinstance(item, dict))
        elif isinstance(value, dict):
            rows.extend(_walk_rows(value))
    return rows


def _row_fare(
    row: dict[str, Any],
    default_origin: str,
    default_destination: str,
    start: date,
    end: date,
) -> Optional[dict[str, Any]]:
    departure = None
    for key in (
        "departureDate",
        "departure_date",
        "date",
        "day",
        "outboundDate",
        "departureDateTime",
    ):
        departure = _date_text(row.get(key))
        if departure:
            break
    if not departure:
        return None
    try:
        departure_day = date.fromisoformat(departure)
    except ValueError:
        return None
    if departure_day < start or departure_day > end:
        return None

    price = None
    for key in (
        "price",
        "amount",
        "fare",
        "totalPrice",
        "lowestFare",
        "priceValue",
    ):
        price = _price(row.get(key))
        if price is not None:
            break
    if price is None:
        return None

    origin = str(
        row.get("departureAirportCode")
        or row.get("departureAirport")
        or row.get("origin")
        or default_origin
    ).upper()
    destination = str(
        row.get("arrivalAirportCode")
        or row.get("arrivalAirport")
        or row.get("destination")
        or default_destination
    ).upper()

    departure_time = _clock(
        row.get("departureTime")
        or row.get("departure_time")
        or row.get("departureDate")
    )
    return_time = _clock(
        row.get("arrivalTime")
        or row.get("arrival_time")
        or row.get("arrivalDate")
    )
    currency = row.get("currency") or row.get("currencyCode")
    if not currency and isinstance(row.get("price"), dict):
        currency = row["price"].get("currencyCode")
    return {
        "origin": origin,
        "destination": destination,
        "date": departure_day,
        "departure_time": departure_time,
        "return_time": return_time,
        "price": price,
        "currency": currency or CURRENCY,
    }


def _availability(
    client: httpx.Client,
    origin: str,
    destination: str,
    start: date,
    end: date,
) -> tuple[list[dict[str, Any]], Optional[str]]:
    headers = {
        "user-agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/125.0 Safari/537.36"
        ),
        "accept": "application/json, text/plain, */*",
        "referer": "https://www.easyjet.com/en/",
    }
    cookies = _cookie_header()
    if cookies:
        headers["cookie"] = cookies

    params = {
        "origin": _origin_code(origin),
        "destination": destination.upper(),
        "currency": CURRENCY,
        "isReturn": "false",
        "originMarketGroup": _market_name(origin),
        "startDate": start.isoformat(),
        "endDate": end.isoformat(),
        "isWorldwide": "false",
    }
    try:
        response = client.get(EASYJET_AVAILABILITY_URL, params=params, headers=headers)
    except httpx.HTTPError as exc:
        return [], f"easyJet request failed: {exc}"

    if response.status_code != 200:
        if response.status_code == 429:
            return [], (
                "easyJet rate limited the request (HTTP 429, Akamai). "
                "Wait or refresh EASYJET_COOKIES from a real browser session."
            )
        if response.status_code in (401, 403):
            return [], (
                "easyJet blocked the request "
                f"(HTTP {response.status_code}, Akamai). Set EASYJET_COOKIES "
                "from a real browser session on a residential IP."
            )
        return [], f"easyJet returned HTTP {response.status_code}."

    try:
        payload = response.json()
    except ValueError:
        return [], "easyJet returned a non-JSON response."

    rows = _walk_rows(payload)
    fares = [
        fare
        for row in rows
        if (
            fare := _row_fare(row, origin, destination, start, end)
        )
        is not None
    ]
    return fares, None


def _booking_url(
    origin: str,
    destination: str,
    departure: date,
    returning: date,
) -> str:
    return (
        "https://www.easyjet.com/deeplink?"
        f"dep={_origin_code(origin)}&dest={destination.upper()}"
        f"&dd={departure.isoformat()}&rd={returning.isoformat()}"
        "&isOneWay=off&apax=1&cpax=0&ipax=0&fare=Y&lang=en"
    )


def _result(
    origin: str,
    destination: str,
    outbound: dict[str, Any],
    inbound: dict[str, Any],
) -> Optional[FlightResult]:
    departure = outbound["date"]
    returning = inbound["date"]
    if returning <= departure:
        return None

    airport = _airport(destination)
    country_code = (airport.get("country") or "").upper()
    if is_ireland(country_code):
        return None

    price = round(float(outbound["price"]) + float(inbound["price"]), 2)
    duration = _minutes(
        outbound.get("departure_time"),
        outbound.get("return_time"),
    ) or 0
    return_duration = _minutes(
        inbound.get("departure_time"),
        inbound.get("return_time"),
    ) or 0
    duration = duration + return_duration

    return FlightResult(
        origin=origin,
        destination=destination,
        destination_city=airport.get("city") or destination,
        destination_country=country_name(country_code) or destination,
        region=region_for_iata(destination),
        departure_date=departure.isoformat(),
        return_date=returning.isoformat(),
        departure_time=outbound.get("departure_time"),
        return_time=inbound.get("departure_time"),
        price=price,
        currency=outbound.get("currency") or CURRENCY,
        duration_minutes=duration or None,
        stops=0,
        airlines=["U2"],
        airline_names=["easyJet"],
        booking_url=_booking_url(origin, destination, departure, returning),
        calendar_days=calendar_days(departure, returning),
        nights=nights(departure, returning),
        source="easyjet",
    )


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
    client: httpx.Client,
    origin: str,
    destination: str,
    out_start: date,
    out_end: date,
    ret_start: date,
    ret_end: date,
) -> tuple[list[FlightResult], Optional[str]]:
    key = (
        origin,
        destination,
        out_start.isoformat(),
        out_end.isoformat(),
        ret_start.isoformat(),
        ret_end.isoformat(),
    )
    cached = _cache_get(key)
    if cached is not None:
        return cached, None

    outbound, out_error = _availability(
        client, origin, destination, out_start, out_end
    )
    if out_error:
        return [], out_error
    inbound, in_error = _availability(
        client, destination, origin, ret_start, ret_end
    )
    if in_error:
        return [], in_error
    if not outbound or not inbound:
        _cache_set(key, [])
        return [], None

    inbounds_by_date: dict[date, dict[str, Any]] = {}
    for fare in inbound:
        existing = inbounds_by_date.get(fare["date"])
        if existing is None or fare["price"] < existing["price"]:
            inbounds_by_date[fare["date"]] = fare

    results: list[FlightResult] = []
    for outbound_fare in outbound:
        for returning, inbound_fare in inbounds_by_date.items():
            if returning <= outbound_fare["date"]:
                continue
            result = _result(origin, destination, outbound_fare, inbound_fare)
            if result is not None:
                results.append(result)

    results.sort(key=lambda item: item.price)
    results = results[:100]
    _cache_set(key, results)
    return results, None


def search_with_easyjet(
    request: SearchRequest,
) -> tuple[list[FlightResult], Optional[str]]:
    try:
        start, end = resolve_window(request)
    except ValueError as exc:
        return [], str(exc)

    if request.date_mode == "range":
        out_start, out_end, ret_start, ret_end = range_bounds(request)
    else:
        out_start = ret_start = start
        out_end = ret_end = end

    date_pairs = [(out_start, ret_start)]
    plan = plan_search_tasks(request, date_pairs, EASYJET_MAX_REQUESTS)
    tasks = plan.tasks
    notice = coverage_notice(plan, "easyJet")
    if not tasks:
        return [], "No routes matched the selected regions."

    results: list[FlightResult] = []
    errors: list[str] = []
    with httpx.Client(timeout=PROVIDER_TIMEOUT_SECONDS) as client:
        with ThreadPoolExecutor(max_workers=min(EASYJET_WORKERS, len(tasks))) as pool:
            futures = {
                pool.submit(
                    _search_route,
                    client,
                    origin,
                    destination,
                    out_start,
                    out_end,
                    ret_start,
                    ret_end,
                ): (origin, destination)
                for origin, destination, _, _ in tasks
            }
            for future in as_completed(futures):
                route_results, error = future.result()
                results.extend(route_results)
                if error:
                    errors.append(error)

    flights = apply_common_filters(results, request, start, end)
    flights = apply_time_filter(flights, request)
    flights = sort_results(flights, request.sort_by)

    if flights:
        return flights, notice
    if errors:
        unique = list(dict.fromkeys(errors))
        message = unique[0]
    elif not easyjet_configured():
        message = (
            "easyJet is not configured. Set EASYJET_COOKIES to a browser "
            "session cookie file or raw Cookie header."
        )
    else:
        message = "easyJet returned no fares for these dates and filters."
    return [], " ".join(part for part in (message, notice) if part)
