import time
from datetime import date
from typing import Optional

from swoop import (
    Region,
    SwoopError,
    TransportConfig,
    deals,
    search_deal,
)

from ..config import (
    CURRENCY,
    ENRICH_LIMIT,
    PROVIDER_TIMEOUT_SECONDS,
    SWOOP_COUNTRY,
    SWOOP_RETRY_ATTEMPTS,
)
from ..date_windows import calendar_days, nights, resolve_window
from ..filters import apply_common_filters, apply_time_filter, sort_results
from ..models import FlightResult, SearchRequest
from ..regions import is_ireland, is_uk_or_ireland, normalize_region

_TRANSIENT_MARKERS = (
    "grpc status 13",
    "internal",
    "unavailable",
    "timeout",
    "timed out",
    "temporarily",
    "rate limit",
    "too many requests",
)

REGION_MAP = {
    "europe": Region.EUROPE,
    "north_america": Region.NORTH_AMERICA,
    "latin_america": Region.LATIN_AMERICA,
    "caribbean": Region.CARIBBEAN,
    "africa": Region.AFRICA,
    "middle_east": Region.MIDDLE_EAST,
    "asia_pacific": Region.ASIA_PACIFIC,
}


def _is_transient(exc: Exception) -> bool:
    message = str(exc).lower()
    return any(marker in message for marker in _TRANSIENT_MARKERS)


def _deals_with_retry(origins: list[str], kwargs: dict):
    for attempt in range(SWOOP_RETRY_ATTEMPTS):
        try:
            return deals(origins, **kwargs)
        except SwoopError as exc:
            last_attempt = attempt + 1 >= SWOOP_RETRY_ATTEMPTS
            if last_attempt or not _is_transient(exc):
                raise
            time.sleep(0.75 * (attempt + 1))
    raise RuntimeError("Swoop retry loop exhausted")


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


def _populate_times(deal, result: FlightResult) -> None:
    try:
        search_result = search_deal(deal, transport=_transport())
    except Exception:
        return

    options = [option for option in search_result.results if option.legs]
    if not options:
        return
    option = min(options, key=lambda item: item.price or 10**9)

    outbound = option.legs[0].itinerary
    if outbound is not None:
        result.departure_time = _clock(outbound.departure_time)
    if len(option.legs) > 1:
        returning = option.legs[1].itinerary
        if returning is not None:
            result.return_time = _clock(returning.departure_time)


def search_with_swoop(
    request: SearchRequest,
) -> tuple[list[FlightResult], Optional[str]]:
    try:
        start, end = resolve_window(request)
    except ValueError as exc:
        return [], str(exc)

    min_nights = max(1, request.min_days - 1)
    max_nights = max(min_nights, (request.max_days or 30) - 1)

    selected_regions = set(request.destination_regions)
    all_except = "all_except_uk_ie" in selected_regions
    region = None
    if not all_except and len(selected_regions) == 1:
        region = REGION_MAP.get(next(iter(selected_regions)))

    kwargs = {
        "depart_window": (start.isoformat(), end.isoformat()),
        "trip_length": (min_nights, max_nights),
        "max_price": int(request.max_budget) if request.max_budget else None,
        "max_stops": 0 if request.direct and not request.indirect else None,
        "cabin": "economy",
        "per_origin": len(request.origins) > 1,
        "transport": _transport(),
    }
    if region is not None:
        kwargs["region"] = region

    try:
        result = _deals_with_retry(request.origins, kwargs)
    except SwoopError as exc:
        return [], f"Swoop search failed: {exc}"
    except Exception as exc:
        return [], f"Swoop search failed: {exc}"

    candidates: list[tuple[object, FlightResult]] = []
    for deal in result.deals:
        if is_ireland(deal.destination_country):
            continue
        departure = _parse_date(deal.departure_date)
        returning = _parse_date(deal.return_date)
        if departure is None or returning is None:
            continue

        flight = FlightResult(
            origin=deal.origin,
            destination=deal.destination,
            destination_city=deal.destination_city,
            destination_country=deal.destination_country,
            region=normalize_region(
                deal.destination_region.value if deal.destination_region else None
            ),
            departure_date=departure.isoformat(),
            return_date=returning.isoformat(),
            price=float(deal.price),
            currency=deal.currency or CURRENCY,
            duration_minutes=deal.duration_minutes,
            stops=deal.stops,
            airlines=deal.airlines,
            airline_names=deal.airline_names,
            booking_url=deal.booking_url,
            calendar_days=calendar_days(departure, returning),
            nights=nights(departure, returning),
            source="swoop",
        )
        candidates.append((deal, flight))

    flights = apply_common_filters(
        [flight for _, flight in candidates],
        request,
        start,
        end,
    )
    allowed_ids = {id(flight) for flight in flights}
    retained = [(deal, flight) for deal, flight in candidates if id(flight) in allowed_ids]

    notice = None
    if request.has_time_filter() and retained:
        retained.sort(key=lambda pair: pair[1].price)
        for deal, flight in retained[:ENRICH_LIMIT]:
            _populate_times(deal, flight)
        flights = apply_time_filter(
            [flight for _, flight in retained],
            request,
        )
        if not flights:
            notice = (
                "Swoop deals did not expose matching departure times; "
                "try a wider time window."
            )

    flights = sort_results(flights, request.sort_by)
    return flights, notice


def _parse_date(value: Optional[str]) -> Optional[date]:
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None
