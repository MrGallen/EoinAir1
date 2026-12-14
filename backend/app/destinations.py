"""Curated destination airports for broad "anywhere" searches."""

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from .config import (
    GOOGLE_FLIGHTS_FAST_LIMIT,
    GOOGLE_FLIGHTS_THOROUGH_LIMIT,
)
from .models import SearchRequest
from .regions import is_ireland, is_uk_or_ireland

DESTINATION_FILE = Path(__file__).resolve().parents[2] / "data" / "destinations.json"

COUNTRY_NAMES = {
    "AE": "United Arab Emirates",
    "AG": "Antigua and Barbuda",
    "AR": "Argentina",
    "AT": "Austria",
    "AU": "Australia",
    "BB": "Barbados",
    "BE": "Belgium",
    "BR": "Brazil",
    "CA": "Canada",
    "CH": "Switzerland",
    "CL": "Chile",
    "CO": "Colombia",
    "CZ": "Czechia",
    "DE": "Germany",
    "DK": "Denmark",
    "DO": "Dominican Republic",
    "EE": "Estonia",
    "EG": "Egypt",
    "ES": "Spain",
    "FI": "Finland",
    "FR": "France",
    "GB": "United Kingdom",
    "GR": "Greece",
    "HR": "Croatia",
    "HK": "Hong Kong",
    "HU": "Hungary",
    "IE": "Ireland",
    "IL": "Israel",
    "IN": "India",
    "IS": "Iceland",
    "IT": "Italy",
    "JM": "Jamaica",
    "JO": "Jordan",
    "JP": "Japan",
    "KR": "South Korea",
    "LT": "Lithuania",
    "LV": "Latvia",
    "MA": "Morocco",
    "MT": "Malta",
    "MX": "Mexico",
    "NL": "Netherlands",
    "NO": "Norway",
    "PE": "Peru",
    "PL": "Poland",
    "PT": "Portugal",
    "QA": "Qatar",
    "SE": "Sweden",
    "SG": "Singapore",
    "SX": "Sint Maarten",
    "TH": "Thailand",
    "TN": "Tunisia",
    "TR": "Turkey",
    "US": "United States",
}


def country_name(code: str | None) -> str:
    if not code:
        return ""
    return COUNTRY_NAMES.get(code.upper(), code.upper())


@lru_cache(maxsize=1)
def load_destinations() -> tuple[dict[str, Any], ...]:
    with DESTINATION_FILE.open() as f:
        return tuple(json.load(f))


def _balanced_destinations(
    candidates: list[dict[str, Any]],
    limit: int,
) -> list[dict[str, Any]]:
    """Round-robin by country so one country cannot dominate the shortlist."""
    by_country: dict[str, list[dict[str, Any]]] = {}
    for destination in candidates:
        by_country.setdefault(destination["country"], []).append(destination)

    countries = sorted(
        by_country,
        key=lambda country: (
            by_country[country][0].get("priority", 999),
            country,
        ),
    )

    balanced: list[dict[str, Any]] = []
    round_index = 0
    while len(balanced) < limit:
        added = False
        for country in countries:
            items = by_country[country]
            if round_index < len(items):
                balanced.append(items[round_index])
                added = True
                if len(balanced) >= limit:
                    break
        if not added:
            break
        round_index += 1
    return balanced


def candidate_destinations(request: SearchRequest) -> list[dict[str, Any]]:
    """Return a country-balanced destination shortlist for the selected regions.

    Fast searches take roughly one airport per country so the list is not
    dominated by Spain/Italy. Thorough searches make a second pass through
    countries with more airports.
    """
    allowed_regions = request.region_ids()
    limit = (
        GOOGLE_FLIGHTS_THOROUGH_LIMIT
        if request.search_depth == "thorough"
        else GOOGLE_FLIGHTS_FAST_LIMIT
    )

    candidates = []
    for destination in load_destinations():
        country = destination.get("country")
        if is_ireland(country):
            continue
        if (
            is_uk_or_ireland(country)
            and "united_kingdom" not in request.destination_regions
        ):
            continue
        if destination["region"] not in allowed_regions:
            continue
        candidates.append(destination)
    candidates.sort(key=lambda item: (item.get("priority", 999), item["code"]))
    return _balanced_destinations(candidates, limit)
