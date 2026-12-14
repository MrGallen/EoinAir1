"""Resolve explicit destination choices to airport codes."""

import json
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Optional

from .destinations import COUNTRY_NAMES, load_destinations
from .models import SearchRequest

COUNTRY_KGMID_FILE = (
    Path(__file__).resolve().parents[2] / "data" / "country_kgmids.json"
)


def _normalise(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value)
    return "".join(
        char for char in decomposed if not unicodedata.combining(char)
    ).strip().casefold()


@lru_cache(maxsize=1)
def _airports() -> dict:
    try:
        import airportsdata
    except ImportError:
        return {}
    return airportsdata.load("IATA")


@lru_cache(maxsize=1)
def _country_names() -> dict[str, str]:
    mapping = {
        _normalise(name): code.upper()
        for code, name in COUNTRY_NAMES.items()
    }
    mapping.update(
        {
            "uk": "GB",
            "great britain": "GB",
            "britain": "GB",
            "usa": "US",
            "united states of america": "US",
            "uae": "AE",
            "south korea": "KR",
            "korea": "KR",
            "russia": "RU",
            "turkey": "TR",
            "czech republic": "CZ",
            "czechia": "CZ",
        }
    )
    return mapping


@lru_cache(maxsize=1)
def _country_airports() -> dict[str, frozenset[str]]:
    by_country: dict[str, set[str]] = {}
    for code, airport in _airports().items():
        country = str(airport.get("country") or "").upper()
        if country:
            by_country.setdefault(country, set()).add(code.upper())
    return {country: frozenset(codes) for country, codes in by_country.items()}


@lru_cache(maxsize=1)
def _city_airports() -> dict[str, frozenset[str]]:
    by_city: dict[str, set[str]] = {}
    for code, airport in _airports().items():
        city = str(airport.get("city") or "")
        if city:
            by_city.setdefault(_normalise(city), set()).add(code.upper())
    for destination in load_destinations():
        city = str(destination.get("city") or "")
        if city:
            by_city.setdefault(_normalise(city), set()).add(
                destination["code"].upper()
            )
    return {city: frozenset(codes) for city, codes in by_city.items()}


def country_code(value: str) -> Optional[str]:
    value = value.strip()
    if len(value) == 2:
        return value.upper()
    return _country_names().get(_normalise(value))


@lru_cache(maxsize=1)
def _country_kgmids() -> dict[str, str]:
    try:
        with COUNTRY_KGMID_FILE.open() as handle:
            payload = json.load(handle)
    except (OSError, ValueError):
        return {}
    if not isinstance(payload, dict):
        return {}
    return {
        str(code).upper(): str(kgmid)
        for code, kgmid in payload.items()
        if kgmid
    }


def country_kgmid(code: str) -> Optional[str]:
    return _country_kgmids().get(code.strip().upper())


@lru_cache(maxsize=256)
def _resolve_values(mode: str, values: tuple[str, ...]) -> frozenset[str]:
    codes: set[str] = set()
    airports = _airports()
    for value in values:
        if mode == "airports":
            code = value.strip().upper()
            if code in airports or any(
                destination["code"].upper() == code
                for destination in load_destinations()
            ):
                codes.add(code)
        elif mode == "countries":
            country = country_code(value)
            if country:
                codes.update(_country_airports().get(country, frozenset()))
        elif mode == "cities":
            codes.update(_city_airports().get(_normalise(value), frozenset()))
    return frozenset(codes)


def destination_airports(request: SearchRequest) -> Optional[frozenset[str]]:
    if not request.has_explicit_destinations():
        return None
    return _resolve_values(request.destination_mode, tuple(request.destinations))


def validate_destination_targets(request: SearchRequest) -> None:
    if not request.has_explicit_destinations():
        return
    if not destination_airports(request):
        joined = ", ".join(request.destinations)
        raise ValueError(f"No airports found for destination(s): {joined}")


def destination_label(code: str) -> str:
    airport = _airports().get(code.upper())
    if airport:
        city = airport.get("city") or airport.get("name") or code
        country = airport.get("country") or ""
        return f"{city} ({code.upper()})" if country else f"{city} ({code.upper()})"
    for destination in load_destinations():
        if destination["code"].upper() == code.upper():
            return f"{destination.get('city') or code} ({code.upper()})"
    return code.upper()


def destination_options() -> dict[str, list[dict[str, str]]]:
    countries = [
        {"code": code.upper(), "label": name}
        for code, name in sorted(COUNTRY_NAMES.items(), key=lambda item: item[1])
    ]
    cities: dict[str, dict[str, str]] = {}
    airports: dict[str, dict[str, str]] = {}
    for destination in load_destinations():
        code = destination["code"].upper()
        city = destination.get("city") or code
        country = destination.get("country") or ""
        cities.setdefault(
            _normalise(city),
            {"code": city, "label": f"{city}, {country}".strip(", ")},
        )
        airports[code] = {
            "code": code,
            "label": f"{city} ({code})",
        }
    return {
        "countries": countries,
        "cities": sorted(cities.values(), key=lambda item: item["label"]),
        "airports": sorted(airports.values(), key=lambda item: item["label"]),
    }
