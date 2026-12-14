"""Destination region buckets shared by the providers and the UI.

Region ids are stable strings; the labels are what the UI shows. "Asia" and
"Asia-Pacific" both resolve to Google's ASIA_PACIFIC bucket, which is why the
UI offers a single "Asia & Oceania" choice.
"""

import functools
from typing import Any, Optional

ALL_EXCEPT_UK_IE = "all_except_uk_ie"

REGION_LABELS = {
    ALL_EXCEPT_UK_IE: "Everywhere (except UK & Ireland)",
    "united_kingdom": "United Kingdom",
    "europe": "Europe",
    "north_america": "North America",
    "latin_america": "Latin America",
    "caribbean": "Caribbean",
    "africa": "Africa",
    "middle_east": "Middle East",
    "asia_pacific": "Asia & Oceania",
}

# The regions checked by default: everywhere except the UK and Ireland.
DEFAULT_REGIONS = [ALL_EXCEPT_UK_IE]

# Swoop's Region enum uses "asia-pacific" for Asia and Oceania combined.
REGION_IDS = tuple(k for k in REGION_LABELS if k != ALL_EXCEPT_UK_IE)

# Countries that are never shown, whatever the region filter says.
UK_IE_COUNTRIES = {
    "IE", "GB", "UK", "IRL", "GBR", "IM", "JE", "GG",
}

# Country-name spellings Google's payloads use for the UK and Ireland.
UK_IE_NAMES = {
    "ireland", "united kingdom", "great britain", "england", "scotland",
    "wales", "northern ireland", "united kingdom of great britain and northern ireland",
}

# ISO 3166-1 alpha-2 -> region id. Covers the countries a holiday flight from
# Ireland realistically reaches.
_COUNTRY_TO_REGION: dict[str, str] = {}


def _assign(region: str, *codes: str) -> None:
    for code in codes:
        _COUNTRY_TO_REGION[code] = region


_assign(
    "europe",
    "AL", "AD", "AT", "AX", "BY", "BE", "BA", "BG", "HR", "CY", "CZ", "DK",
    "EE", "FI", "FO", "FR", "DE", "GR", "GG", "GI", "HU", "IS", "IT", "XK",
    "LV", "LI", "LT", "LU", "MT", "MD", "MC", "ME", "MK", "NL", "NO", "PL",
    "PT", "RO", "RU", "SM", "RS", "SK", "SI", "ES", "SE", "CH", "UA", "VA",
    "TR", "SJ", "IM", "JE",
)
_assign(
    "north_america",
    "US", "CA", "MX", "GL", "PM",
)
_assign(
    "latin_america",
    "AR", "BO", "BR", "BZ", "CL", "CO", "EC", "FK", "GF", "GT", "GY", "HN",
    "NI", "PA", "PE", "PY", "SR", "SV", "UY", "VE",
)
_assign(
    "caribbean",
    "AG", "AI", "AW", "BB", "BL", "BM", "BQ", "BS", "CU", "CW", "DM", "DO",
    "GD", "GT", "HT", "JM", "KN", "KY", "LC", "MF", "MQ", "MS", "PR", "SX",
    "TC", "TT", "VC", "VG", "VI",
)
_assign(
    "africa",
    "AO", "BW", "BF", "BI", "CM", "CV", "CF", "TD", "KM", "CG", "CD", "DJ",
    "EG", "GQ", "ER", "ET", "GA", "GM", "GH", "GN", "GW", "CI", "KE", "KM",
    "LR", "LY", "MG", "MW", "ML", "MR", "MU", "YT", "MA", "MZ", "NA", "NE",
    "NG", "RE", "RW", "SH", "ST", "SN", "SC", "SL", "SO", "ZA", "SS", "SD",
    "SZ", "TZ", "TG", "TN", "UG", "EH", "ZM", "ZW",
)
_assign(
    "middle_east",
    "AE", "BH", "IL", "IQ", "IR", "JO", "KW", "LB", "OM", "PS", "QA", "SA",
    "SY", "YE",
)
_assign(
    "asia_pacific",
    "AF", "AS", "AU", "BD", "BN", "BT", "CC", "CK", "CN", "CX", "FJ", "FM",
    "GU", "HK", "ID", "IN", "IO", "JP", "KG", "KH", "KI", "KP", "KR", "KZ",
    "LA", "LK", "MH", "MM", "MN", "MO", "MP", "MV", "MY", "NC", "NF", "NP",
    "NR", "NU", "NZ", "PF", "PG", "PH", "PK", "PN", "PW", "SB", "SG", "TH",
    "TJ", "TK", "TL", "TM", "TO", "TV", "TW", "UZ", "VN", "VU", "WF", "WS",
)
# Ireland is in Europe but is excluded by the country filter, not the region
# filter. Kept here so the region lookup stays complete.
_COUNTRY_TO_REGION["IE"] = "europe"
_COUNTRY_TO_REGION["GB"] = "united_kingdom"


def country_to_region(country: Optional[str]) -> Optional[str]:
    """Map an ISO 3166-1 alpha-2 country code to a region id."""
    if not country:
        return None
    return _COUNTRY_TO_REGION.get(country.strip().upper())


def is_uk_or_ireland(country: Optional[str]) -> bool:
    """True for the UK and Ireland, however the provider spells them."""
    if not country:
        return False
    value = country.strip()
    if value.upper() in UK_IE_COUNTRIES:
        return True
    return value.lower() in UK_IE_NAMES


def is_ireland(country: Optional[str]) -> bool:
    """True for Ireland, however the provider spells it."""
    if not country:
        return False
    value = country.strip()
    if value.upper() in {"IE", "IRL"}:
        return True
    return value.lower() == "ireland"



def normalize_region(region: Optional[str]) -> Optional[str]:
    """Normalize provider spellings such as ``north-america`` to app ids."""
    if not region:
        return None
    value = region.strip().lower().replace("-", "_")
    return value if value in REGION_LABELS else None


@functools.lru_cache(maxsize=1)
def _airports_db() -> Optional[dict[str, Any]]:
    try:
        import airportsdata
    except ImportError:
        return None
    return airportsdata.load("IATA")


def iata_country_code(iata: Optional[str]) -> Optional[str]:
    if not iata:
        return None
    db = _airports_db()
    if not db:
        return None
    airport = db.get(iata.strip().upper())
    if not airport:
        return None
    country = airport.get("country")
    return country.upper() if country else None


def region_for_iata(iata: Optional[str]) -> Optional[str]:
    return country_to_region(iata_country_code(iata))
