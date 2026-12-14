"""Origin-only destination discovery through SerpApi Google Travel Explore.

The weekly route feed is the primary route universe. Travel Explore is a
supplement for destinations it omits; one cached request is made per origin
roughly once a week when a SerpApi key is configured.
"""

import json
import os
import threading
import time
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

import httpx

from .config import (
    CURRENCY,
    SERPAPI_API_KEY,
    SERPAPI_ROUTES_CACHE_FILE,
    SERPAPI_ROUTES_ENABLED,
    SERPAPI_ROUTES_REFRESH_SECONDS,
    SERPAPI_ROUTES_TIMEOUT_SECONDS,
    SERPAPI_URL,
    serpapi_configured,
)

CACHE_FILE = Path(SERPAPI_ROUTES_CACHE_FILE)
FAILED_REFRESH_RETRY_SECONDS = min(SERPAPI_ROUTES_REFRESH_SECONDS, 3600)

_LOCK = threading.RLock()
_PAYLOAD: Optional[dict[str, Any]] = None
_LAST_ATTEMPTS: dict[str, float] = {}


@lru_cache(maxsize=1)
def _airports() -> dict[str, Any]:
    try:
        import airportsdata
    except ImportError:
        return {}
    return airportsdata.load("IATA")


def _read_payload() -> dict[str, Any]:
    try:
        with CACHE_FILE.open() as handle:
            payload = json.load(handle)
    except (OSError, ValueError):
        return {"origins": {}}
    if not isinstance(payload, dict) or not isinstance(
        payload.get("origins"), dict
    ):
        return {"origins": {}}
    return payload


def _write_payload(payload: dict[str, Any]) -> None:
    temp_path = CACHE_FILE.with_name(f"{CACHE_FILE.name}.tmp")
    try:
        CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        with temp_path.open("w") as handle:
            json.dump(payload, handle, separators=(",", ":"))
        os.replace(temp_path, CACHE_FILE)
    except OSError:
        try:
            temp_path.unlink()
        except OSError:
            pass


def _fetch_origin(origin: str) -> list[dict[str, str]]:
    params = {
        "engine": "google_travel_explore",
        "api_key": SERPAPI_API_KEY,
        "departure_id": origin,
        "currency": CURRENCY,
        "gl": "ie",
        "hl": "en",
        "output": "json",
    }
    try:
        response = httpx.get(
            SERPAPI_URL,
            params=params,
            timeout=SERPAPI_ROUTES_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError):
        return []
    if payload.get("error"):
        return []

    airports = _airports()
    routes: list[dict[str, str]] = []
    seen: set[str] = set()
    for destination in payload.get("destinations", []):
        if not isinstance(destination, dict):
            continue
        airport = destination.get("destination_airport")
        if not isinstance(airport, dict):
            continue
        code = str(airport.get("code") or "").strip().upper()
        stops = destination.get("number_of_stops")
        if stops not in (0, "0"):
            continue
        if not code or code == origin or code in seen or code not in airports:
            continue
        seen.add(code)
        routes.append(
            {
                "code": code,
                "city": destination.get("name") or code,
                "country": str(airports[code].get("country") or "").upper(),
            }
        )
    return routes


def _load() -> dict[str, Any]:
    global _PAYLOAD
    with _LOCK:
        if _PAYLOAD is None:
            _PAYLOAD = _read_payload()
        return _PAYLOAD


def _fresh(entry: dict[str, Any]) -> bool:
    fetched_at = entry.get("fetched_at")
    if not isinstance(fetched_at, (int, float)):
        return False
    return 0 <= time.time() - fetched_at < SERPAPI_ROUTES_REFRESH_SECONDS


def routes_for_origin(origin: str) -> tuple[str, ...]:
    if not SERPAPI_ROUTES_ENABLED or not serpapi_configured():
        return ()

    origin = origin.upper()
    payload = _load()
    entry = payload.get("origins", {}).get(origin)
    if isinstance(entry, dict) and _fresh(entry):
        return tuple(
            route["code"]
            for route in entry.get("routes", [])
            if isinstance(route, dict) and route.get("code")
        )

    now = time.monotonic()
    with _LOCK:
        last_attempt = _LAST_ATTEMPTS.get(origin, 0.0)
        if now - last_attempt < FAILED_REFRESH_RETRY_SECONDS:
            return ()
        _LAST_ATTEMPTS[origin] = now

    routes = _fetch_origin(origin)
    if not routes:
        return ()

    with _LOCK:
        payload = _load()
        payload.setdefault("origins", {})[origin] = {
            "fetched_at": time.time(),
            "discovered_at": datetime.now(timezone.utc).isoformat(),
            "routes": routes,
        }
        _write_payload(payload)
    return tuple(route["code"] for route in routes)


def destination_metadata() -> dict[str, dict[str, Any]]:
    metadata: dict[str, dict[str, Any]] = {}
    if not SERPAPI_ROUTES_ENABLED:
        return metadata
    for entry in _load().get("origins", {}).values():
        if not isinstance(entry, dict):
            continue
        for route in entry.get("routes", []):
            if not isinstance(route, dict) or not route.get("code"):
                continue
            code = route["code"]
            if code not in metadata:
                metadata[code] = {
                    "code": code,
                    "city": route.get("city") or code,
                    "country": route.get("country") or "",
                }
    return metadata
