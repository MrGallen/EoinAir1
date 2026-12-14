import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime
from typing import Any, Optional
from urllib.parse import urlencode

import httpx

from ..config import (
    CURRENCY,
    PROVIDER_TIMEOUT_SECONDS,
    RYANAIR_CALENDAR_MAX_REQUESTS,
    RYANAIR_CALENDAR_ROUTES,
    RYANAIR_CALENDAR_URL,
    RYANAIR_URL,
)
from ..date_windows import (
    calendar_days,
    date_pair_allowed,
    generate_date_pairs,
    nights,
    range_bounds,
    resolve_window,
)
from ..destination_targets import destination_airports
from ..destinations import country_name
from ..filters import apply_common_filters, sort_results
from ..models import FlightResult, SearchRequest
from ..regions import (
    country_to_region,
    iata_country_code,
    is_ireland,
    is_uk_or_ireland,
    region_for_iata,
)
from ..route_universe import plan_candidate_route_pairs


def _parse_date(value: Optional[str]) -> Optional[date]:
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _parse_datetime(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _clock(value: Optional[str]) -> Optional[str]:
    parsed = _parse_datetime(value)
    return parsed.strftime("%H:%M") if parsed else None


def _leg_minutes(departure: Optional[str], arrival: Optional[str]) -> Optional[int]:
    start = _parse_datetime(departure)
    end = _parse_datetime(arrival)
    if start is None or end is None:
        return None
    return max(0, int((end - start).total_seconds() // 60))


def _booking_url(
    origin: str,
    destination: str,
    departure: str,
    returning: str,
) -> str:
    query = urlencode(
        {
            "adults": 1,
            "teens": 0,
            "children": 0,
            "infants": 0,
            "dateOut": departure,
            "dateIn": returning,
            "isConnectedFlight": "false",
            "isReturn": "true",
            "discount": 0,
            "promoCode": "",
            "originIata": origin,
            "destinationIata": destination,
            "tpAdults": 1,
            "tpTeens": 0,
            "tpChildren": 0,
            "tpInfants": 0,
            "tpStartDate": departure,
            "tpEndDate": returning,
            "tpDiscount": 0,
            "tpPromoCode": "",
            "tpOriginIata": origin,
            "tpDestinationIata": destination,
            "tpIsReturn": "true",
        }
    )
    return f"https://www.ryanair.com/ie/en/trip/flights/select?{query}"


def _fare_to_result(fare: dict[str, Any]) -> Optional[FlightResult]:
    outbound = fare.get("outbound") or {}
    inbound = fare.get("inbound") or {}
    summary = fare.get("summary") or {}

    departure_raw = outbound.get("departureDate")
    return_raw = inbound.get("departureDate")
    departure = _parse_date(departure_raw)
    returning = _parse_date(return_raw)
    if departure is None or returning is None:
        return None

    arrival_airport = outbound.get("arrivalAirport") or {}
    city = arrival_airport.get("city") or {}
    country_name = arrival_airport.get("countryName") or ""
    country_code = (city.get("countryCode") or "").upper()
    if is_ireland(country_name) or is_ireland(country_code):
        return None

    price = (summary.get("price") or {}).get("value")
    if price is None:
        return None

    origin = (outbound.get("departureAirport") or {}).get("iataCode") or ""
    destination = arrival_airport.get("iataCode") or ""
    if not origin or not destination:
        return None

    minutes = sum(
        value
        for value in (
            _leg_minutes(departure_raw, outbound.get("arrivalDate")),
            _leg_minutes(return_raw, inbound.get("arrivalDate")),
        )
        if value is not None
    )

    return FlightResult(
        origin=origin,
        destination=destination,
        destination_city=arrival_airport.get("name") or city.get("name") or destination,
        destination_country=country_name or country_code,
        region=country_to_region(country_code),
        departure_date=departure.isoformat(),
        return_date=returning.isoformat(),
        departure_time=_clock(departure_raw),
        return_time=_clock(return_raw),
        price=float(price),
        currency=(summary.get("price") or {}).get("currencyCode") or CURRENCY,
        duration_minutes=minutes or None,
        stops=0,
        airlines=["FR"],
        airline_names=["Ryanair"],
        booking_url=_booking_url(
            origin,
            destination,
            departure.isoformat(),
            returning.isoformat(),
        ),
        calendar_days=calendar_days(departure, returning),
        nights=nights(departure, returning),
        source="ryanair",
    )


def _months(start: date, end: date):
    current = date(start.year, start.month, 1)
    last = date(end.year, end.month, 1)
    while current <= last:
        yield current
        if current.month == 12:
            current = date(current.year + 1, 1, 1)
        else:
            current = date(current.year, current.month + 1, 1)


def _calendar_rows(
    client: httpx.Client,
    origin: str,
    destination: str,
    month: date,
) -> tuple[list[dict[str, Any]], Optional[str]]:
    try:
        response = client.get(
            f"{RYANAIR_CALENDAR_URL}/{origin}/{destination}/cheapestPerDay",
            params={
                "market": "en-ie",
                "outboundMonthOfDate": month.isoformat(),
                "currency": CURRENCY,
            },
        )
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        return [], f"{origin}-{destination}: {exc}"

    rows = ((payload.get("outbound") or {}).get("fares") or [])
    return [row for row in rows if isinstance(row, dict)], None


def _calendar_result(
    origin: str,
    destination: str,
    outbound: dict[str, Any],
    inbound: dict[str, Any],
) -> Optional[FlightResult]:
    if outbound.get("soldOut") or outbound.get("unavailable"):
        return None
    if inbound.get("soldOut") or inbound.get("unavailable"):
        return None

    departure_raw = outbound.get("departureDate")
    return_raw = inbound.get("departureDate")
    departure = _parse_datetime(departure_raw)
    returning = _parse_datetime(return_raw)
    if departure is None or returning is None:
        return None

    out_price = (outbound.get("price") or {}).get("value")
    in_price = (inbound.get("price") or {}).get("value")
    if out_price is None or in_price is None:
        return None

    country_code = (iata_country_code(destination) or "").upper()
    if is_ireland(country_code):
        return None

    minutes = sum(
        value
        for value in (
            _leg_minutes(departure_raw, outbound.get("arrivalDate")),
            _leg_minutes(return_raw, inbound.get("arrivalDate")),
        )
        if value is not None
    )
    return FlightResult(
        origin=origin,
        destination=destination,
        destination_city=destination,
        destination_country=country_name(country_code) or destination,
        region=region_for_iata(destination),
        departure_date=departure.date().isoformat(),
        return_date=returning.date().isoformat(),
        departure_time=departure.strftime("%H:%M"),
        return_time=returning.strftime("%H:%M"),
        price=round(float(out_price) + float(in_price), 2),
        currency=CURRENCY,
        duration_minutes=minutes or None,
        stops=0,
        airlines=["FR"],
        airline_names=["Ryanair"],
        booking_url=_booking_url(
            origin,
            destination,
            departure.date().isoformat(),
            returning.date().isoformat(),
        ),
        calendar_days=calendar_days(departure.date(), returning.date()),
        nights=nights(departure.date(), returning.date()),
        source="ryanair",
    )


def _calendar_pairs(request: SearchRequest) -> list[tuple[str, str]]:
    if RYANAIR_CALENDAR_ROUTES <= 0:
        return []
    explicit = destination_airports(request)
    if explicit is not None:
        pairs = [
            (origin, destination)
            for origin in request.origins
            for destination in sorted(explicit)
            if destination != origin
        ]
    else:
        pairs = list(plan_candidate_route_pairs(request).pairs)
    return pairs[:RYANAIR_CALENDAR_ROUTES]


def _calendar_fallback(
    client: httpx.Client,
    request: SearchRequest,
    start: date,
    end: date,
) -> list[FlightResult]:
    if RYANAIR_CALENDAR_MAX_REQUESTS <= 0:
        return []
    results: list[FlightResult] = []
    used = 0
    for origin, destination in _calendar_pairs(request):
        for month in _months(start, end):
            if used + 2 > RYANAIR_CALENDAR_MAX_REQUESTS:
                return results
            outbound, _ = _calendar_rows(client, origin, destination, month)
            inbound, _ = _calendar_rows(client, destination, origin, month)
            used += 2
            if not outbound or not inbound:
                continue
            for out_row in outbound:
                departure = _parse_date(out_row.get("departureDate"))
                if departure is None:
                    continue
                matches: list[FlightResult] = []
                for in_row in inbound:
                    returning = _parse_date(in_row.get("departureDate"))
                    if returning is None:
                        continue
                    if not date_pair_allowed(
                        departure, returning, request, start, end
                    ):
                        continue
                    result = _calendar_result(
                        origin, destination, out_row, in_row
                    )
                    if result is not None:
                        matches.append(result)
                matches.sort(key=lambda item: item.price)
                results.extend(matches[:2])
    return results


def search_with_ryanair(
    request: SearchRequest,
) -> tuple[list[FlightResult], Optional[str]]:
    try:
        start, end = resolve_window(request)
    except ValueError as exc:
        return [], str(exc)

    if request.date_mode == "range":
        windows = [
            (
                departure.isoformat(),
                departure.isoformat(),
                returning.isoformat(),
                returning.isoformat(),
            )
            for departure, returning in generate_date_pairs(request, start, end)
        ]
    elif request.date_mode == "exact":
        windows = [(start.isoformat(), start.isoformat(), end.isoformat(), end.isoformat())]
    else:
        windows = [(start.isoformat(), end.isoformat(), start.isoformat(), end.isoformat())]

    def fetch_window(
        client: httpx.Client,
        origin: str,
        outbound_from: str,
        outbound_to: str,
        inbound_from: str,
        inbound_to: str,
    ) -> tuple[list[FlightResult], Optional[str]]:
        params = {
            "outboundDepartureDateFrom": outbound_from,
            "outboundDepartureDateTo": outbound_to,
            "inboundDepartureDateFrom": inbound_from,
            "inboundDepartureDateTo": inbound_to,
            "market": "en-ie",
            "adultPaxCount": 1,
            "currency": CURRENCY,
            "limit": 20,
            "departureAirportIataCode": origin,
        }
        last_error: Optional[Exception] = None
        for attempt in range(2):
            try:
                response = client.get(RYANAIR_URL, params=params)
                response.raise_for_status()
                payload = response.json()
                return [
                    result
                    for fare in payload.get("fares", [])
                    if (result := _fare_to_result(fare)) is not None
                ], None
            except (httpx.HTTPError, ValueError) as exc:
                last_error = exc
                if attempt == 0:
                    time.sleep(0.3)
        return [], f"{origin}: {last_error}"

    results: list[FlightResult] = []
    errors: list[str] = []
    with httpx.Client(timeout=PROVIDER_TIMEOUT_SECONDS) as client:
        with ThreadPoolExecutor(max_workers=min(8, len(request.origins) * len(windows))) as pool:
            futures = {
                pool.submit(
                    fetch_window,
                    client,
                    origin,
                    outbound_from,
                    outbound_to,
                    inbound_from,
                    inbound_to,
                ): origin
                for origin in request.origins
                for outbound_from, outbound_to, inbound_from, inbound_to in windows
            }
            for future in as_completed(futures):
                origin_results, error = future.result()
                results.extend(origin_results)
                if error:
                    errors.append(error)

        if not results:
            results.extend(_calendar_fallback(client, request, start, end))

    flights = apply_common_filters(results, request, start, end)
    flights = sort_results(flights, request.sort_by)

    if flights:
        return flights, None
    if errors:
        return [], f"Ryanair returned no matches ({'; '.join(errors[:2])})"
    return [], (
        "Ryanair returned no fares for these dates and filters. "
        "Its fare feed only lists flights already on sale, so far-future "
        "dates may not appear yet."
    )
