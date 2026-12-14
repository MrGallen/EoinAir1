from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from typing import Any, Optional

import httpx

from ..config import (
    CURRENCY,
    PROVIDER_TIMEOUT_SECONDS,
    SERPAPI_API_KEY,
    SERPAPI_ENGINE,
    SERPAPI_FAST_DATE_PAIRS,
    SERPAPI_MAX_DATE_PAIRS,
    SERPAPI_MAX_REQUESTS,
    SERPAPI_THOROUGH_DATE_PAIRS,
    SERPAPI_URL,
    SERPAPI_WORKERS,
    serpapi_configured,
)
from ..date_windows import (
    calendar_days,
    date_windows_for_request,
    generate_date_pairs,
    nights,
    resolve_window,
)
from ..destination_targets import (
    country_code,
    country_kgmid,
    destination_airports,
)
from ..filters import apply_common_filters, sort_results
from ..models import FlightResult, SearchRequest
from ..regions import iata_country_code, is_ireland, region_for_iata

Target = tuple[tuple[str, str], ...]
MAX_CITY_AIRPORT_TARGETS = 6


def _parse_date(value: Optional[str]) -> Optional[date]:
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _date_pair_limit(request: SearchRequest) -> int:
    if request.search_depth == "max":
        return SERPAPI_MAX_DATE_PAIRS
    if request.search_depth == "thorough":
        return SERPAPI_THOROUGH_DATE_PAIRS
    return SERPAPI_FAST_DATE_PAIRS


def _evenly_spaced(
    items: list[tuple[date, date]],
    limit: int,
) -> list[tuple[date, date]]:
    if limit <= 0:
        return []
    if len(items) <= limit:
        return items
    if limit == 1:
        return [items[0]]
    indexes = {
        round(index * (len(items) - 1) / (limit - 1)) for index in range(limit)
    }
    return [items[index] for index in sorted(indexes)]


def _sample_pairs(
    request: SearchRequest,
    pairs: list[tuple[date, date]],
    limit: int,
) -> tuple[list[tuple[date, date]], int]:
    if len(pairs) <= limit:
        return pairs, 0

    windows = (
        date_windows_for_request(request)
        if request.date_mode == "range" and len(request.date_windows) > 1
        else []
    )
    if not windows:
        return _evenly_spaced(pairs, limit), 0

    effective_limit = max(limit, min(len(windows), SERPAPI_MAX_DATE_PAIRS))
    reserved: list[tuple[date, date]] = []
    used: set[tuple[date, date]] = set()
    for out_start, out_end, ret_start, ret_end in windows[:effective_limit]:
        for pair in pairs:
            if pair in used:
                continue
            outbound, returning = pair
            if (
                out_start <= outbound <= out_end
                and ret_start <= returning <= ret_end
            ):
                reserved.append(pair)
                used.add(pair)
                break

    remaining = [pair for pair in pairs if pair not in used]
    fill = _evenly_spaced(
        remaining,
        max(0, effective_limit - len(reserved)),
    )
    selected = set(reserved) | set(fill)
    return [pair for pair in pairs if pair in selected], max(
        0, len(windows) - effective_limit
    )


def _stops_param(request: SearchRequest) -> int:
    if request.max_stops is not None:
        return min(request.max_stops + 1, 3) if request.max_stops < 3 else 0
    if request.direct and not request.indirect:
        return 1
    return 0


def _destination_targets(
    request: SearchRequest,
) -> tuple[list[Target], int]:
    if request.destination_mode == "countries":
        targets: list[Target] = []
        missing = False
        for value in request.destinations:
            code = country_code(value)
            kgmid = country_kgmid(code) if code else None
            if kgmid:
                targets.append((("arrival_area_id", kgmid),))
            else:
                missing = True
        unique = list(dict.fromkeys(targets))
        if missing or not unique:
            unique.append(())
        return unique, 0

    if request.destination_mode == "airports":
        targets = [
            (("arrival_id", value.strip().upper()),)
            for value in request.destinations
            if value.strip()
        ]
        unique = list(dict.fromkeys(targets))
        return unique or [()], 0

    if request.destination_mode == "cities":
        codes = sorted(destination_airports(request) or [])
        selected = codes[:MAX_CITY_AIRPORT_TARGETS]
        targets = [(("arrival_id", code),) for code in selected]
        return targets or [()], max(0, len(codes) - len(selected))

    return [()], 0


def _destination_to_result(
    destination: dict[str, Any],
    origin: str,
    outbound: date,
    returning: date,
) -> Optional[FlightResult]:
    airport = destination.get("destination_airport")
    if not isinstance(airport, dict):
        return None
    code = str(airport.get("code") or "").strip().upper()
    if not code:
        return None

    country = destination.get("country") or iata_country_code(code) or ""
    if is_ireland(country):
        return None

    departure = _parse_date(destination.get("start_date")) or outbound
    return_date = _parse_date(destination.get("end_date")) or returning
    if return_date <= departure:
        return None

    price = destination.get("flight_price")
    if price is None:
        return None

    airline = destination.get("airline") or ""
    airline_code = destination.get("airline_code") or ""

    return FlightResult(
        origin=origin,
        destination=code,
        destination_city=destination.get("name") or code,
        destination_country=country or code,
        region=region_for_iata(code),
        departure_date=departure.isoformat(),
        return_date=return_date.isoformat(),
        price=float(price),
        currency=CURRENCY,
        duration_minutes=destination.get("flight_duration"),
        stops=destination.get("number_of_stops"),
        airlines=[airline_code] if airline_code else [],
        airline_names=[airline] if airline else [],
        booking_url=destination.get("link") or destination.get("flight_link"),
        calendar_days=calendar_days(departure, return_date),
        nights=nights(departure, return_date),
        source="serpapi",
    )


def _params(
    request: SearchRequest,
    origin: str,
    outbound: date,
    returning: date,
    target: Target,
) -> dict[str, Any]:
    params: dict[str, Any] = {
        "engine": SERPAPI_ENGINE,
        "api_key": SERPAPI_API_KEY,
        "departure_id": origin,
        "outbound_date": outbound.isoformat(),
        "return_date": returning.isoformat(),
        "type": 1,
        "travel_class": 1,
        "stops": _stops_param(request),
        "currency": CURRENCY,
        "gl": "ie",
        "hl": "en",
        "output": "json",
    }
    if request.max_budget is not None:
        params["max_price"] = request.max_budget
    params.update(dict(target))
    return params


def _fetch(
    request: SearchRequest,
    origin: str,
    outbound: date,
    returning: date,
    target: Target,
) -> tuple[str, date, date, Target, dict[str, Any], Optional[str]]:
    try:
        response = httpx.get(
            SERPAPI_URL,
            params=_params(request, origin, outbound, returning, target),
            timeout=PROVIDER_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        return origin, outbound, returning, target, {}, str(exc)
    if not isinstance(payload, dict):
        return origin, outbound, returning, target, {}, "Unexpected SerpApi response"
    if payload.get("error"):
        return (
            origin,
            outbound,
            returning,
            target,
            {},
            str(payload["error"]),
        )
    return origin, outbound, returning, target, payload, None


def search_with_serpapi(
    request: SearchRequest,
) -> tuple[list[FlightResult], Optional[str]]:
    if not serpapi_configured():
        return [], "SerpApi is not configured. Set SERPAPI_API_KEY to enable it."
    if request.has_time_filter():
        return [], (
            "SerpApi Travel Explore deals do not expose departure times. "
            "Use Google Flights or Ryanair for time filtering."
        )

    try:
        start, end = resolve_window(request)
    except ValueError as exc:
        return [], str(exc)

    date_pairs, missed_windows = _sample_pairs(
        request,
        generate_date_pairs(request, start, end),
        _date_pair_limit(request),
    )
    if not date_pairs:
        return [], "No date pairs matched the selected dates."

    targets, omitted_targets = _destination_targets(request)
    tasks = [
        (origin, outbound, returning, target)
        for outbound, returning in date_pairs
        for target in targets
        for origin in request.origins
    ]
    total_tasks = len(tasks)
    truncated = total_tasks > SERPAPI_MAX_REQUESTS
    tasks = tasks[:SERPAPI_MAX_REQUESTS]

    results: list[FlightResult] = []
    errors: list[str] = []
    with ThreadPoolExecutor(
        max_workers=min(SERPAPI_WORKERS, len(tasks))
    ) as pool:
        futures = [
            pool.submit(_fetch, request, origin, outbound, returning, target)
            for origin, outbound, returning, target in tasks
        ]
        for future in as_completed(futures):
            origin, outbound, returning, target, payload, error = future.result()
            if error:
                errors.append(error)
                continue
            for destination in payload.get("destinations", []):
                if not isinstance(destination, dict):
                    continue
                result = _destination_to_result(
                    destination, origin, outbound, returning
                )
                if result is not None:
                    results.append(result)

    flights = apply_common_filters(results, request, start, end)
    flights = sort_results(flights, request.sort_by)

    notice_parts: list[str] = []
    if missed_windows:
        notice_parts.append(
            f"SerpApi skipped {missed_windows} date window(s) because of its "
            "date-pair cap."
        )
    if omitted_targets:
        notice_parts.append(
            f"SerpApi skipped {omitted_targets} resolved airport target(s) "
            "because of its target cap."
        )
    if truncated:
        notice_parts.append(
            f"SerpApi checked {len(tasks)} of {total_tasks} "
            "origin/date/destination combinations because of its request limit."
        )
    if errors and flights:
        notice_parts.append(f"SerpApi had {len(errors)} request error(s).")

    if flights:
        return flights, " ".join(notice_parts) or None
    if errors:
        return [], f"SerpApi search failed: {errors[0]}"
    return [], "SerpApi returned no deals for these dates and filters."
