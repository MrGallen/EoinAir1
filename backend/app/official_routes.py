"""Route supplements scraped from the departure airports' own websites.

Airport sitemaps and destination pages catch seasonal and charter services
that airline APIs sometimes miss. The source pages are heterogeneous, so this
module supports two simple formats: destination URLs in a sitemap and
destination names in page titles.
"""

import html
import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlparse

import httpx

from .config import (
    OFFICIAL_ROUTES_CACHE_FILE,
    OFFICIAL_ROUTES_ENABLED,
    OFFICIAL_ROUTES_REFRESH_SECONDS,
    OFFICIAL_ROUTES_TIMEOUT_SECONDS,
)
from .models import ALLOWED_ORIGINS

SNAPSHOT_FILE = (
    Path(__file__).resolve().parents[2] / "data" / "official_routes.json"
)
CACHE_FILE = Path(OFFICIAL_ROUTES_CACHE_FILE)
FAILED_REFRESH_RETRY_SECONDS = min(OFFICIAL_ROUTES_REFRESH_SECONDS, 3600)

_LOC_RE = re.compile(r"<loc>\s*(.*?)\s*</loc>", re.I | re.S)
_TITLE_RE = re.compile(
    r'<p[^>]*class="[^"]*title[^"]*"[^>]*>(.*?)</p>',
    re.I | re.S,
)
_TAG_RE = re.compile(r"<[^>]+>")


@dataclass(frozen=True)
class RouteSource:
    url: str
    path_prefix: str = ""
    title_prefix: str = ""
    list_cell_pattern: str = ""


ROUTE_SOURCES: dict[str, tuple[RouteSource, ...]] = {
    "DUB": (
        RouteSource(
            "https://www.dublinairport.com/sitemap-destination.xml",
            "https://www.dublinairport.com/flight-information/"
            "travel-inspiration/details/",
        ),
    ),
    "SNN": (
        RouteSource(
            "https://www.shannonairport.ie/sitemap.xml",
            "https://www.shannonairport.ie/destinations/",
        ),
    ),
    "NOC": (
        RouteSource(
            "https://www.irelandwestairport.com/destination-sitemap.xml",
            "https://www.irelandwestairport.com/destinations/",
        ),
    ),
    "LDY": (
        RouteSource(
            "https://www.cityofderryairport.com/destinations-sitemap.xml",
            "https://www.cityofderryairport.com/destinations/",
        ),
    ),
    "BFS": (
        RouteSource(
            "https://www.belfastairport.com/"
            "sitemaps-1-section-destinations-1-sitemap.xml",
            "https://www.belfastairport.com/flights/where-we-fly-to/",
        ),
    ),
    "BHD": (
        RouteSource(
            "https://www.belfastcityairport.com/flight-info/airlines-and-routes",
            list_cell_pattern=r"<td[^>]*>.*?<ul[^>]*>(.*?)</ul>.*?</td>",
        ),
    ),
}

_ALIASES = {
    "aberdeen": "ABZ",
    "abu-dhabi": "AUH",
    "amsterdam": "AMS",
    "asturias": "OVD",
    "athens": "ATH",
    "atlanta": "ATL",
    "barcelona": "BCN",
    "barcelona-girona": "GRO",
    "barcelona-reus": "REU",
    "basel": "BSL",
    "beijing": "PEK",
    "berlin": "BER",
    "biarritz": "BIQ",
    "beziers": "BZR",
    "birmingham": "BHX",
    "bordeaux": "BOD",
    "brest": "BES",
    "brussels": "BRU",
    "bucharest": "OTP",
    "cadiz": "XRY",
    "cairo": "CAI",
    "carcassonne": "CCF",
    "chania": "CHQ",
    "chicago": "ORD",
    "chisinau": "RMO",
    "cleveland": "CLE",
    "cluj": "CLJ",
    "cologne": "CGN",
    "copenhagen": "CPH",
    "corfu": "CFU",
    "dallas": "DFW",
    "detroit": "DTW",
    "doha": "DOH",
    "dubai": "DXB",
    "dusseldorf": "DUS",
    "east-midlands": "EMA",
    "faro": "FAO",
    "frankfurt": "FRA",
    "fuerteventura": "FUE",
    "gdansk": "GDN",
    "glasgow": "GLA",
    "gran-canaria": "LPA",
    "guernsey": "GCI",
    "hamburg": "HAM",
    "isle-of-man": "IOM",
    "istanbul": "IST",
    "izmir": "ADB",
    "kerry": "KIR",
    "klaipeda": "PLQ",
    "krakow": "KRK",
    "la-rochelle": "LRH",
    "lanzarote": "ACE",
    "lapland": "RVN",
    "las-vegas": "LAS",
    "leeds-bradford": "LBA",
    "london": "LHR",
    "london-city": "LCY",
    "london-gatwick": "LGW",
    "london-heathrow": "LHR",
    "london-luton": "LTN",
    "london-southend": "SEN",
    "london-stansted": "STN",
    "lodz": "LCJ",
    "los-angeles": "LAX",
    "lourdes": "LDE",
    "lublin": "LUZ",
    "lyon": "LYS",
    "madeira": "FNC",
    "madrid": "MAD",
    "malaga": "AGP",
    "malta": "MLA",
    "manchester": "MAN",
    "medjugorje": "OMO",
    "menorca": "MAH",
    "miami": "MIA",
    "milan": "MXP",
    "milas": "BJV",
    "minneapolis": "MSP",
    "montpellier": "MPL",
    "montreal": "YUL",
    "murcia": "RMU",
    "naples": "NAP",
    "new-jersey": "EWR",
    "new-york": "JFK",
    "newcastle": "NCL",
    "nimes": "FNI",
    "orlando": "MCO",
    "palma": "PMI",
    "palma-majorca": "PMI",
    "paris": "CDG",
    "perpignan": "PGF",
    "philadelphia": "PHL",
    "pittsburgh": "PIT",
    "poznan": "POZ",
    "raleigh": "RDU",
    "rennes": "RNS",
    "reykjavik": "KEF",
    "rhodes": "RHO",
    "rodez": "RDZ",
    "rome": "FCO",
    "saint-helier": "JER",
    "santorini": "JTR",
    "seattle": "SEA",
    "seville": "SVQ",
    "shanghai": "PVG",
    "stockholm": "ARN",
    "stjohns": "YYT",
    "stuttgart": "STR",
    "szczecin": "SZZ",
    "tenerife": "TFS",
    "toronto": "YYZ",
    "toulouse": "TLS",
    "tours": "TUF",
    "tromso": "TOS",
    "turin": "TRN",
    "valencia": "VLC",
    "vancouver": "YVR",
    "venice": "VCE",
    "warsaw": "WAW",
    "washington": "IAD",
    "wroclaw": "WRO",
    "zakynthos": "ZTH",
}

_LOCK = threading.RLock()
_PAYLOAD: Optional[dict[str, Any]] = None
_LOADED_AT = 0.0
_LAST_REFRESH_ATTEMPT = 0.0


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@lru_cache(maxsize=1)
def _airports() -> dict[str, Any]:
    try:
        import airportsdata
    except ImportError:
        return {}
    return airportsdata.load("IATA")


@lru_cache(maxsize=1)
def _cities() -> dict[str, tuple[str, ...]]:
    by_city: dict[str, list[str]] = {}
    for code, airport in _airports().items():
        city = str(airport.get("city") or "").strip().lower()
        if city:
            by_city.setdefault(city, []).append(code)
    return {city: tuple(codes) for city, codes in by_city.items()}


def _clean_name(value: str) -> str:
    value = html.unescape(_TAG_RE.sub(" ", value))
    return re.sub(r"\s+", " ", value).strip()


def _map_destination(value: str) -> Optional[str]:
    name = _clean_name(value)
    key = name.lower().replace(" ", "-")
    alias = _ALIASES.get(key) or _ALIASES.get(name.lower())
    if alias:
        return alias

    cities = _cities()
    candidates = cities.get(name.lower())
    if candidates and len(candidates) == 1:
        return candidates[0]

    airports = _airports()
    if name and name.upper() in airports:
        return name.upper()
    return None


def _route_entry(code: str) -> Optional[dict[str, str]]:
    airport = _airports().get(code)
    if not airport:
        return None
    return {
        "code": code,
        "city": airport.get("city") or code,
        "country": str(airport.get("country") or "").upper(),
        "name": airport.get("name") or "",
    }


def _destination_names(source: RouteSource, content: str) -> list[str]:
    names: list[str] = []
    if source.path_prefix:
        origin_path = urlparse(source.path_prefix).path
        for raw in _LOC_RE.findall(content):
            location = html.unescape(raw).strip()
            parsed = urlparse(location)
            if not parsed.path.startswith(origin_path):
                continue
            slug = parsed.path[len(origin_path):].strip("/").split("/")[0]
            if slug:
                names.append(slug.replace("-", " "))
    if source.title_prefix:
        for raw in _TITLE_RE.findall(content):
            title = _clean_name(raw)
            if title.lower().startswith(source.title_prefix.lower()):
                names.append(title[len(source.title_prefix):].strip())
    if source.list_cell_pattern:
        for cell in re.findall(
            source.list_cell_pattern,
            content,
            re.I | re.S,
        ):
            for item in re.findall(r"<li[^>]*>(.*?)</li>", cell, re.I | re.S):
                name = re.sub(r"\([^)]*\)", "", _clean_name(item)).strip()
                if name:
                    names.append(name)
    return names


def _fetch_source(source: RouteSource, origin: str) -> list[dict[str, str]]:
    try:
        response = httpx.get(
            source.url,
            timeout=OFFICIAL_ROUTES_TIMEOUT_SECONDS,
            follow_redirects=True,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                    "Chrome/125 Safari/537.36"
                )
            },
        )
        response.raise_for_status()
    except httpx.HTTPError:
        return []

    routes: list[dict[str, str]] = []
    seen: set[str] = set()
    for name in _destination_names(source, response.text):
        code = _map_destination(name)
        if not code or code == origin or code in seen:
            continue
        entry = _route_entry(code)
        if entry is None:
            continue
        seen.add(code)
        routes.append(entry)
    return routes


def _normalise(origins: dict[str, list[dict[str, str]]]) -> dict[str, Any]:
    return {
        "source": {
            origin: [source.url for source in sources]
            for origin, sources in ROUTE_SOURCES.items()
        },
        "generated_at": _now_iso(),
        "origins": {
            origin: {"routes": routes}
            for origin, routes in origins.items()
            if routes
        },
    }


def _fetch_all() -> Optional[dict[str, Any]]:
    if not OFFICIAL_ROUTES_ENABLED:
        return None

    origins: dict[str, list[dict[str, str]]] = {}
    with ThreadPoolExecutor(max_workers=len(ALLOWED_ORIGINS)) as pool:
        futures = {
            pool.submit(
                _fetch_origin,
                origin,
                ROUTE_SOURCES.get(origin, ()),
            ): origin
            for origin in ALLOWED_ORIGINS
        }
        for future in as_completed(futures):
            origin, routes = future.result()
            if routes:
                origins[origin] = routes
    if not origins:
        return None
    return _normalise(origins)


def _fetch_origin(
    origin: str,
    sources: tuple[RouteSource, ...],
) -> tuple[str, list[dict[str, str]]]:
    routes: list[dict[str, str]] = []
    seen: set[str] = set()
    for source in sources:
        for route in _fetch_source(source, origin):
            if route["code"] in seen:
                continue
            seen.add(route["code"])
            routes.append(route)
    return origin, routes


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
    return 0 <= age < OFFICIAL_ROUTES_REFRESH_SECONDS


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
    candidates = [
        (payload, path)
        for payload, path in (
            (_read_payload(CACHE_FILE), CACHE_FILE),
            (_read_payload(SNAPSHOT_FILE), SNAPSHOT_FILE),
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

    if now - _LAST_REFRESH_ATTEMPT >= FAILED_REFRESH_RETRY_SECONDS:
        _LAST_REFRESH_ATTEMPT = now
        refreshed = _fetch_all()
        if refreshed is not None:
            previous = primary.get("origins", {}) if primary else {}
            refreshed["origins"] = {
                **previous,
                **refreshed.get("origins", {}),
            }
            _write_cache(refreshed)
            _PAYLOAD = refreshed
            _LOADED_AT = now
            return refreshed

    fallback = primary or {"origins": {}}
    _PAYLOAD = fallback
    _LOADED_AT = now - max(
        0,
        OFFICIAL_ROUTES_REFRESH_SECONDS - FAILED_REFRESH_RETRY_SECONDS,
    )
    return fallback


def _payload() -> dict[str, Any]:
    if not OFFICIAL_ROUTES_ENABLED:
        return {"origins": {}}
    with _LOCK:
        if (
            _PAYLOAD is not None
            and time.monotonic() - _LOADED_AT < OFFICIAL_ROUTES_REFRESH_SECONDS
        ):
            return _PAYLOAD
        return _refresh_locked()


def load_snapshot() -> dict[str, Any]:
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
