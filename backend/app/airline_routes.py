"""Current airline route data, refreshed from the weekly Jonty data set.

The bundled ``data/airline_routes.json`` is a small snapshot containing only
the airports EoinAir departs from. At runtime a newer copy can be downloaded
and cached separately; if that fails the snapshot is always used, so route
discovery never depends on live network access.
"""

import json
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import httpx

from .config import (
    AIRLINE_ROUTES_CACHE_FILE,
    AIRLINE_ROUTES_REFRESH_SECONDS,
    AIRLINE_ROUTES_TIMEOUT_SECONDS,
    AIRLINE_ROUTES_URL,
)
from .models import ALLOWED_ORIGINS

SNAPSHOT_FILE = (
    Path(__file__).resolve().parents[2] / "data" / "airline_routes.json"
)
CACHE_FILE = Path(AIRLINE_ROUTES_CACHE_FILE)
FAILED_REFRESH_RETRY_SECONDS = min(AIRLINE_ROUTES_REFRESH_SECONDS, 3600)

_LOCK = threading.RLock()
_PAYLOAD: Optional[dict[str, Any]] = None
_LOADED_AT = 0.0
_LAST_REFRESH_ATTEMPT = 0.0


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _read_payload(path: Path) -> Optional[dict[str, Any]]:
    try:
        with path.open() as handle:
            payload = json.load(handle)
    except (OSError, ValueError):
        return None
    if not isinstance(payload, dict) or not isinstance(
        payload.get("origins"), dict
    ):
        return None
    return payload


def _normalise(payload: dict[str, Any]) -> dict[str, Any]:
    origins: dict[str, Any] = {}
    for origin in sorted(ALLOWED_ORIGINS):
        entry = payload.get(origin)
        if not isinstance(entry, dict):
            continue

        routes = []
        seen: set[str] = set()
        for route in entry.get("routes", []):
            if not isinstance(route, dict):
                continue
            code = str(route.get("iata") or "").strip().upper()
            if not code or code == origin or code in seen:
                continue
            seen.add(code)
            destination = payload.get(code)
            if not isinstance(destination, dict):
                destination = {}
            routes.append(
                {
                    "code": code,
                    "city": destination.get("city_name")
                    or destination.get("city")
                    or code,
                    "country": destination.get("country_code") or "",
                    "name": destination.get("name") or "",
                }
            )

        if routes:
            origins[origin] = {
                "city": entry.get("city_name") or entry.get("city") or origin,
                "country": entry.get("country_code") or "",
                "name": entry.get("name") or origin,
                "routes": routes,
            }

    return {
        "source": AIRLINE_ROUTES_URL,
        "generated_at": _now_iso(),
        "origins": origins,
    }


def _payload_timestamp(payload: dict[str, Any], path: Path) -> float:
    generated_at = payload.get("generated_at")
    if isinstance(generated_at, str):
        try:
            return datetime.fromisoformat(generated_at).timestamp()
        except ValueError:
            pass
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def _is_fresh(payload: dict[str, Any], path: Path) -> bool:
    age = time.time() - _payload_timestamp(payload, path)
    return 0 <= age < AIRLINE_ROUTES_REFRESH_SECONDS


def _fetch_remote() -> Optional[dict[str, Any]]:
    try:
        response = httpx.get(
            AIRLINE_ROUTES_URL,
            timeout=AIRLINE_ROUTES_TIMEOUT_SECONDS,
            follow_redirects=True,
            headers={"User-Agent": "EoinAir/1.0"},
        )
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    return _normalise(payload)


def _write_cache(payload: dict[str, Any]) -> None:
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


def _refresh_locked() -> dict[str, Any]:
    global _PAYLOAD, _LOADED_AT, _LAST_REFRESH_ATTEMPT

    now = time.monotonic()
    cached = _read_payload(CACHE_FILE)
    bundled = _read_payload(SNAPSHOT_FILE)
    candidates = [
        (payload, path)
        for payload, path in (
            (cached, CACHE_FILE),
            (bundled, SNAPSHOT_FILE),
        )
        if payload is not None
    ]
    primary, primary_path = (
        max(
            candidates,
            key=lambda item: _payload_timestamp(item[0], item[1]),
        )
        if candidates
        else (None, SNAPSHOT_FILE)
    )

    if primary is not None and _is_fresh(primary, primary_path):
        _PAYLOAD = primary
        _LOADED_AT = now
        return primary

    can_refresh = (
        now - _LAST_REFRESH_ATTEMPT >= FAILED_REFRESH_RETRY_SECONDS
    )
    if can_refresh:
        _LAST_REFRESH_ATTEMPT = now
        refreshed = _fetch_remote()
        if refreshed is not None:
            _write_cache(refreshed)
            _PAYLOAD = refreshed
            _LOADED_AT = now
            return refreshed

    fallback = primary or bundled or {"origins": {}}
    _PAYLOAD = fallback
    _LOADED_AT = now - max(
        0,
        AIRLINE_ROUTES_REFRESH_SECONDS - FAILED_REFRESH_RETRY_SECONDS,
    )
    return fallback


def _payload() -> dict[str, Any]:
    with _LOCK:
        if (
            _PAYLOAD is not None
            and time.monotonic() - _LOADED_AT < AIRLINE_ROUTES_REFRESH_SECONDS
        ):
            return _PAYLOAD
        return _refresh_locked()


def load_snapshot() -> dict[str, Any]:
    """Read the bundled snapshot without touching the network or cache."""
    return _read_payload(SNAPSHOT_FILE) or {"origins": {}}


def routes_for_origin(origin: str) -> tuple[str, ...]:
    entry = _payload().get("origins", {}).get(origin.upper())
    if not isinstance(entry, dict):
        return ()
    return tuple(
        route["code"]
        for route in entry.get("routes", [])
        if isinstance(route, dict) and route.get("code")
    )


def destination_metadata() -> dict[str, dict[str, Any]]:
    metadata: dict[str, dict[str, Any]] = {}
    for entry in _payload().get("origins", {}).values():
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
