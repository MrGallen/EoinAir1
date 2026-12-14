"""Common filtering and result finalisation."""

from datetime import date
from typing import Iterable, Optional

from .config import MAX_RESULTS
from .date_windows import calendar_days, date_pair_allowed, nights
from .destination_targets import destination_airports
from .models import FlightResult, SearchRequest
from .regions import ALL_EXCEPT_UK_IE, is_ireland, is_uk_or_ireland


def _as_date(value: Optional[str]) -> Optional[date]:
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _minutes(value: Optional[str]) -> Optional[int]:
    if not value:
        return None
    try:
        hours, minutes = value[:5].split(":")
        return int(hours) * 60 + int(minutes)
    except (TypeError, ValueError):
        return None


def _time_in_window(
    value: Optional[str],
    lower: Optional[str],
    upper: Optional[str],
) -> bool:
    if not lower and not upper:
        return True
    current = _minutes(value)
    if current is None:
        return False
    if lower and current < _minutes(lower):
        return False
    if upper and current > _minutes(upper):
        return False
    return True


def _stops_allowed(result: FlightResult, request: SearchRequest) -> bool:
    if request.direct and request.indirect:
        return True
    if result.stops is None:
        return False
    if request.direct:
        return result.stops == 0
    return result.stops >= 1


def apply_common_filters(
    results: Iterable[FlightResult],
    request: SearchRequest,
    start: date,
    end: date,
) -> list[FlightResult]:
    allowed_regions = request.region_ids()
    all_except_uk_ie = ALL_EXCEPT_UK_IE in request.destination_regions
    explicit_airports = destination_airports(request)
    filtered: list[FlightResult] = []

    for result in results:
        departure = _as_date(result.departure_date)
        returning = _as_date(result.return_date)
        if departure is None or returning is None:
            continue
        if not date_pair_allowed(departure, returning, request, start, end):
            continue

        if is_ireland(result.destination_country):
            continue
        if explicit_airports is not None:
            if result.destination.upper() not in explicit_airports:
                continue
        else:
            if (
                is_uk_or_ireland(result.destination_country)
                and "united_kingdom" not in request.destination_regions
            ):
                continue

            if not all_except_uk_ie:
                if result.region not in allowed_regions:
                    continue

        days = calendar_days(departure, returning)

        if not _stops_allowed(result, request):
            continue

        if request.max_budget is not None and result.price > request.max_budget:
            continue
        if request.min_price is not None and result.price < request.min_price:
            continue

        if request.max_stops is not None:
            if result.stops is None or result.stops > request.max_stops:
                continue

        if request.airlines:
            wanted = {airline.strip().upper() for airline in request.airlines}
            result_airlines = {airline.strip().upper() for airline in result.airlines}
            if not (wanted & result_airlines):
                continue

        result.calendar_days = days
        result.nights = nights(departure, returning)
        filtered.append(result)

    return filtered


def apply_time_filter(
    results: Iterable[FlightResult],
    request: SearchRequest,
) -> list[FlightResult]:
    if not request.has_time_filter():
        return list(results)

    filtered: list[FlightResult] = []
    for result in results:
        if not _time_in_window(
            result.departure_time,
            request.outbound_time_from,
            request.outbound_time_to,
        ):
            continue
        if not _time_in_window(
            result.return_time,
            request.return_time_from,
            request.return_time_to,
        ):
            continue
        filtered.append(result)
    return filtered


def _itinerary_key(result: FlightResult) -> tuple:
    return (
        result.origin,
        result.destination,
        result.departure_date,
        result.return_date,
        result.departure_time or "",
        result.return_time or "",
        result.stops,
    )


def _completeness(result: FlightResult) -> int:
    fields = (
        result.destination_city,
        result.destination_country,
        result.region,
        result.departure_time,
        result.return_time,
        result.currency,
        result.duration_minutes,
        result.stops,
        result.airlines,
        result.airline_names,
        result.booking_url,
        result.calendar_days,
        result.nights,
        result.source,
    )
    return sum(value not in (None, "", []) for value in fields)


def _merge_sources(first: Optional[str], second: Optional[str]) -> Optional[str]:
    parts: list[str] = []
    for source in (first, second):
        for part in (source or "").split(" + "):
            part = part.strip()
            if part and part not in parts:
                parts.append(part)
    return " + ".join(sorted(parts)) or None


def _merge_results(first: FlightResult, second: FlightResult) -> FlightResult:
    if (second.price, -_completeness(second)) < (
        first.price,
        -_completeness(first),
    ):
        base, other = second, first
    else:
        base, other = first, second
    base = base.model_copy(deep=True)

    for field in (
        "destination_city",
        "destination_country",
        "region",
        "departure_time",
        "return_time",
        "currency",
        "duration_minutes",
        "stops",
        "booking_url",
        "calendar_days",
        "nights",
    ):
        if getattr(base, field) in (None, "") and getattr(other, field) not in (
            None,
            "",
        ):
            setattr(base, field, getattr(other, field))

    for field in ("airlines", "airline_names"):
        values = list(getattr(base, field))
        seen = {value.upper() for value in values}
        for value in getattr(other, field):
            if value.upper() not in seen:
                values.append(value)
                seen.add(value.upper())
        setattr(base, field, values)

    base.source = _merge_sources(first.source, second.source)
    return base


def dedupe_results(results: Iterable[FlightResult]) -> list[FlightResult]:
    key_to_index: dict[tuple, int] = {}
    unique: list[FlightResult] = []
    for result in results:
        key = _itinerary_key(result)
        index = key_to_index.get(key)
        if index is None:
            key_to_index[key] = len(unique)
            unique.append(result)
        else:
            unique[index] = _merge_results(unique[index], result)
    return unique


def sort_results(results: list[FlightResult], sort_by: str) -> list[FlightResult]:
    if sort_by == "duration":
        results.sort(
            key=lambda item: (
                item.duration_minutes is None,
                item.duration_minutes or 0,
                item.price,
            )
        )
    elif sort_by == "earliest":
        results.sort(key=lambda item: (item.departure_date, item.price))
    elif sort_by == "latest":
        results.sort(key=lambda item: item.price)
        results.sort(key=lambda item: item.departure_date, reverse=True)
    else:
        results.sort(key=lambda item: (item.price, item.duration_minutes or 0))
    return results


def finalize_results(
    results: Iterable[FlightResult],
    request: SearchRequest,
    start: date,
    end: date,
) -> list[FlightResult]:
    filtered = apply_common_filters(results, request, start, end)
    filtered = apply_time_filter(filtered, request)
    filtered = dedupe_results(filtered)
    filtered = sort_results(filtered, request.sort_by)
    return filtered[:MAX_RESULTS]
