"""Route discovery for the "all routes" search depth.

The curated destination list is deliberately small so fast searches stay
quick. This module adds a wider route universe: the weekly Jonty airline route
data, airport website supplements, Google Travel Explore discoveries, a
bundled OpenFlights snapshot for older routes, and live Ryanair route data.
Providers can then search real origin/destination pairs instead of every origin
against every curated airport.
"""

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

import httpx

from .airline_routes import (
    destination_metadata as airline_destination_metadata,
    routes_for_origin as airline_routes_for_origin,
)
from .config import (
    GOOGLE_FLIGHTS_FAST_LIMIT,
    GOOGLE_FLIGHTS_THOROUGH_LIMIT,
    ROUTE_UNIVERSE_LIMIT,
    ROUTE_UNIVERSE_REFRESH_SECONDS,
    RYANAIR_ROUTES_URL,
)
from .destination_targets import destination_airports
from .destinations import _balanced_destinations, load_destinations
from .models import SearchRequest
from .official_routes import (
    destination_metadata as official_destination_metadata,
    routes_for_origin as official_routes_for_origin,
)
from .regions import ALL_EXCEPT_UK_IE, country_to_region, is_ireland, is_uk_or_ireland
from .serpapi_routes import (
    destination_metadata as serpapi_destination_metadata,
    routes_for_origin as serpapi_routes_for_origin,
)

ROUTE_FILE = Path(__file__).resolve().parents[2] / "data" / "routes.json"

_FALLBACK_REGION_ORDER = (
    "asia_pacific",
    "middle_east",
    "north_america",
    "latin_america",
    "caribbean",
    "africa",
    "europe",
    "united_kingdom",
)


@dataclass(frozen=True)
class RoutePlan:
    pairs: tuple[tuple[str, str], ...]
    total_pairs: int
    limit: int
    truncated: bool


_RYANAIR_CACHE: dict[str, tuple[float, tuple[str, ...]]] = {}
_RYANAIR_LOCK = threading.Lock()


@lru_cache(maxsize=1)
def load_static_routes() -> dict[str, tuple[str, ...]]:
    with ROUTE_FILE.open() as handle:
        payload = json.load(handle)
    return {
        origin.upper(): tuple(dict.fromkeys(code.upper() for code in codes))
        for origin, codes in payload.items()
    }


@lru_cache(maxsize=1)
def _curated_by_code() -> dict[str, dict[str, Any]]:
    return {destination["code"].upper(): destination for destination in load_destinations()}


@lru_cache(maxsize=1)
def _airports_db() -> Optional[dict[str, Any]]:
    try:
        import airportsdata
    except ImportError:
        return None
    return airportsdata.load("IATA")


def _ryanair_routes(origin: str) -> tuple[str, ...]:
    now = time.monotonic()
    with _RYANAIR_LOCK:
        cached = _RYANAIR_CACHE.get(origin)
        if cached is not None and now - cached[0] < ROUTE_UNIVERSE_REFRESH_SECONDS:
            return cached[1]

    codes: tuple[str, ...] = ()
    try:
        response = httpx.get(
            f"{RYANAIR_ROUTES_URL}/{origin}",
            timeout=10,
            headers={"User-Agent": "EoinAir/1.0"},
        )
        if response.status_code == 200:
            payload = response.json()
            if isinstance(payload, list):
                codes = tuple(
                    item["arrivalAirport"]["code"].upper()
                    for item in payload
                    if isinstance(item, dict)
                    and item.get("arrivalAirport", {}).get("code")
                )
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        codes = ()

    with _RYANAIR_LOCK:
        _RYANAIR_CACHE[origin] = (now, codes)
    return codes


def _routes_for_origin(origin: str) -> tuple[str, set[str]]:
    routes = set(load_static_routes().get(origin, ()))
    routes.update(airline_routes_for_origin(origin))
    routes.update(official_routes_for_origin(origin))
    routes.update(serpapi_routes_for_origin(origin))
    routes.update(_ryanair_routes(origin))
    return origin, routes


def discover_routes(origins: list[str]) -> dict[str, set[str]]:
    """Return every known destination code for each departure airport."""
    unique_origins = list(dict.fromkeys(origin.upper() for origin in origins))
    if not unique_origins:
        return {}

    discovered: dict[str, set[str]] = {}
    with ThreadPoolExecutor(max_workers=min(6, len(unique_origins))) as pool:
        futures = {
            pool.submit(_routes_for_origin, origin): origin
            for origin in unique_origins
        }
        for future in as_completed(futures):
            origin, codes = future.result()
            discovered[origin] = codes
    return discovered


def _destination_meta(
    code: str,
    airline_metadata: dict[str, dict[str, Any]],
) -> Optional[dict[str, Any]]:
    curated = _curated_by_code().get(code)
    if curated is not None:
        return curated

    airline = airline_metadata.get(code)
    if airline is not None:
        country = (airline.get("country") or "").upper()
        region = country_to_region(country)
        if region:
            return {
                "code": code,
                "city": airline.get("city") or code,
                "country": country,
                "region": region,
                "priority": 999,
            }

    db = _airports_db()
    if not db:
        return None
    airport = db.get(code)
    if not airport:
        return None

    country = (airport.get("country") or "").upper()
    region = country_to_region(country)
    if not region:
        return None
    return {
        "code": code,
        "city": airport.get("city") or code,
        "country": country,
        "region": region,
        "priority": 999,
    }


def _per_origin_route_limit(request: SearchRequest) -> int:
    return (
        GOOGLE_FLIGHTS_THOROUGH_LIMIT
        if request.search_depth == "thorough"
        else GOOGLE_FLIGHTS_FAST_LIMIT
    )


def _route_limit(request: SearchRequest) -> int:
    if request.search_depth == "max":
        return ROUTE_UNIVERSE_LIMIT
    return _per_origin_route_limit(request) * max(1, len(request.origins))


def _explicit_fallback_destinations(explicit: frozenset[str]) -> list[dict[str, Any]]:
    curated = [
        destination
        for destination in load_destinations()
        if destination["code"].upper() in explicit
    ]
    curated.sort(key=lambda item: (item.get("priority", 999), item["code"]))
    ordered = _balanced_destinations(curated, len(curated))
    seen = {destination["code"].upper() for destination in ordered}

    airports = _airports_db() or {}
    extras: list[dict[str, Any]] = []
    for code in sorted(explicit):
        if code in seen:
            continue
        airport = airports.get(code)
        if not airport:
            continue
        country = (airport.get("country") or "").upper()
        region = country_to_region(country)
        if not region or is_ireland(country):
            continue
        extras.append(
            {
                "code": code,
                "city": airport.get("city") or code,
                "country": country,
                "region": region,
                "priority": 999,
            }
        )
        if len(extras) >= 100:
            break
    return ordered + extras


def _fallback_destinations(request: SearchRequest) -> list[dict[str, Any]]:
    """Destinations to add for indirect searches, long-haul regions first."""
    explicit = destination_airports(request)
    if explicit is not None:
        return _explicit_fallback_destinations(explicit)

    allowed_regions = request.region_ids()
    all_except_uk_ie = ALL_EXCEPT_UK_IE in request.destination_regions
    by_region: dict[str, list[dict[str, Any]]] = {}
    for destination in load_destinations():
        country = destination.get("country") or ""
        if is_ireland(country):
            continue
        if (
            is_uk_or_ireland(country)
            and "united_kingdom" not in request.destination_regions
        ):
            continue
        region = destination.get("region")
        if not all_except_uk_ie and region not in allowed_regions:
            continue
        if region:
            by_region.setdefault(region, []).append(destination)

    ordered: list[dict[str, Any]] = []
    for region in _FALLBACK_REGION_ORDER:
        destinations = by_region.get(region)
        if destinations:
            ordered.extend(_balanced_destinations(destinations, len(destinations)))
    return ordered


def _selected_limited_pairs(
    request: SearchRequest,
    entries: list[tuple[int, str, str, str]],
    per_origin: int,
) -> tuple[list[tuple[str, str]], int]:
    origins = list(dict.fromkeys(origin.upper() for origin in request.origins))
    by_origin: dict[str, list[tuple[int, str, str, str]]] = {}
    for entry in entries:
        by_origin.setdefault(entry[2], []).append(entry)
    fallback = _fallback_destinations(request) if request.indirect else []

    selected: list[tuple[str, str]] = []
    total_pairs = len(entries)
    for origin in origins:
        origin_entries = by_origin.get(origin, [])
        direct_codes = {entry[3] for entry in origin_entries}
        fallback_codes = [
            destination["code"]
            for destination in fallback
            if destination["code"] not in direct_codes
        ]
        total_pairs += len(fallback_codes)
        reserve = max(1, per_origin // 3) if request.indirect else 0
        direct_quota = max(0, per_origin - reserve)
        chosen = [entry[3] for entry in origin_entries[:direct_quota]]
        for code in fallback_codes:
            if len(chosen) >= per_origin:
                break
            chosen.append(code)
        if len(chosen) < per_origin:
            chosen_set = set(chosen)
            for entry in origin_entries:
                code = entry[3]
                if code in chosen_set:
                    continue
                chosen.append(code)
                chosen_set.add(code)
                if len(chosen) >= per_origin:
                    break
        selected.extend((origin, code) for code in chosen)
    return selected, total_pairs


def _selected_max_pairs(
    request: SearchRequest,
    entries: list[tuple[int, str, str, str]],
    limit: int,
) -> tuple[list[tuple[str, str]], int]:
    selected = [(origin, code) for _, _, origin, code in entries[:limit]]
    total_pairs = len(entries)
    if not request.indirect or len(selected) >= limit:
        return selected, total_pairs

    fallback = _fallback_destinations(request)
    origins = list(dict.fromkeys(origin.upper() for origin in request.origins))
    by_origin: dict[str, set[str]] = {}
    for _, _, origin, code in entries:
        by_origin.setdefault(origin, set()).add(code)

    fallback_by_origin: list[tuple[str, list[str]]] = []
    for origin in origins:
        direct_codes = by_origin.get(origin, set())
        codes = [
            destination["code"]
            for destination in fallback
            if destination["code"] not in direct_codes
        ]
        fallback_by_origin.append((origin, codes))
        total_pairs += len(codes)

    room = limit - len(selected)
    index = 0
    while room > 0:
        added = False
        for origin, codes in fallback_by_origin:
            if room <= 0:
                break
            if index < len(codes):
                selected.append((origin, codes[index]))
                room -= 1
                added = True
        if not added:
            break
        index += 1
    return selected, total_pairs


def plan_candidate_route_pairs(request: SearchRequest) -> RoutePlan:
    """Return selected real route pairs plus coverage information."""
    allowed_regions = request.region_ids()
    all_except_uk_ie = ALL_EXCEPT_UK_IE in request.destination_regions
    routes = discover_routes(request.origins)
    external_metadata: dict[str, dict[str, Any]] = {}
    external_metadata.update(serpapi_destination_metadata())
    external_metadata.update(official_destination_metadata())
    external_metadata.update(airline_destination_metadata())

    explicit_airports = destination_airports(request)
    entries: list[tuple[int, str, str, str]] = []
    for origin, codes in routes.items():
        for code in codes:
            if code == origin:
                continue
            meta = _destination_meta(code, external_metadata)
            if meta is None:
                continue
            country = meta.get("country") or ""
            if is_ireland(country):
                continue
            if explicit_airports is not None:
                if code not in explicit_airports:
                    continue
            else:
                if (
                    is_uk_or_ireland(country)
                    and "united_kingdom" not in request.destination_regions
                ):
                    continue
                if (
                    not all_except_uk_ie
                    and meta.get("region") not in allowed_regions
                ):
                    continue
            entries.append(
                (
                    int(meta.get("priority", 999)),
                    country,
                    origin,
                    code,
                )
            )

    entries.sort()
    limit = _route_limit(request)
    if request.search_depth == "max":
        selected, total_pairs = _selected_max_pairs(request, entries, limit)
    else:
        selected, total_pairs = _selected_limited_pairs(
            request,
            entries,
            _per_origin_route_limit(request),
        )
    return RoutePlan(
        pairs=tuple(selected),
        total_pairs=total_pairs,
        limit=limit,
        truncated=len(selected) < total_pairs,
    )


def candidate_route_pairs(request: SearchRequest) -> list[tuple[str, str]]:
    return list(plan_candidate_route_pairs(request).pairs)
