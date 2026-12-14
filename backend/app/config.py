"""Runtime configuration for the EoinAir API."""

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]

for env_file in (PROJECT_ROOT / ".env", PROJECT_ROOT / ".env.local"):
    if env_file.exists():
        load_dotenv(env_file, override=False)


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() not in {"0", "false", "no", "off", ""}


SERPAPI_API_KEY = os.getenv("SERPAPI_API_KEY", "").strip()
SERPAPI_URL = os.getenv("SERPAPI_URL", "https://serpapi.com/search.json")
SERPAPI_ENGINE = "google_travel_explore"
SERPAPI_FAST_DATE_PAIRS = max(1, _env_int("SERPAPI_FAST_DATE_PAIRS", 1))
SERPAPI_THOROUGH_DATE_PAIRS = max(
    1, _env_int("SERPAPI_THOROUGH_DATE_PAIRS", 3)
)
SERPAPI_MAX_DATE_PAIRS = max(1, _env_int("SERPAPI_MAX_DATE_PAIRS", 6))
SERPAPI_WORKERS = max(1, _env_int("SERPAPI_WORKERS", 4))
SERPAPI_MAX_REQUESTS = max(1, _env_int("SERPAPI_MAX_REQUESTS", 30))
RECOMMENDATION_LIMIT = max(1, _env_int("RECOMMENDATION_LIMIT", 5))

RYANAIR_URL = os.getenv(
    "RYANAIR_URL",
    "https://services-api.ryanair.com/farfnd/v4/roundTripFares",
)
RYANAIR_CALENDAR_URL = os.getenv(
    "RYANAIR_CALENDAR_URL",
    "https://services-api.ryanair.com/farfnd/3/oneWayFares",
)
RYANAIR_CALENDAR_ROUTES = max(0, _env_int("RYANAIR_CALENDAR_ROUTES", 6))
RYANAIR_CALENDAR_MAX_REQUESTS = max(
    0, _env_int("RYANAIR_CALENDAR_MAX_REQUESTS", 16)
)
RYANAIR_ROUTES_URL = os.getenv(
    "RYANAIR_ROUTES_URL",
    "https://services-api.ryanair.com/views/locate/searchWidget/routes/en/airport",
)
ROUTE_UNIVERSE_LIMIT = max(1, _env_int("ROUTE_UNIVERSE_LIMIT", 500))
ROUTE_UNIVERSE_REFRESH_SECONDS = max(
    60, _env_int("ROUTE_UNIVERSE_REFRESH_SECONDS", 86400)
)
AIRLINE_ROUTES_URL = os.getenv(
    "AIRLINE_ROUTES_URL",
    "https://raw.githubusercontent.com/Jonty/airline-route-data/main/airline_routes.json",
)
AIRLINE_ROUTES_REFRESH_SECONDS = max(
    3600, _env_int("AIRLINE_ROUTES_REFRESH_SECONDS", 7 * 86400)
)
AIRLINE_ROUTES_TIMEOUT_SECONDS = max(
    5, _env_int("AIRLINE_ROUTES_TIMEOUT_SECONDS", 30)
)
AIRLINE_ROUTES_CACHE_FILE = (
    os.getenv("AIRLINE_ROUTES_CACHE_FILE", "").strip()
    or str(PROJECT_ROOT / "data" / "airline_routes.cache.json")
)
OFFICIAL_ROUTES_ENABLED = _env_bool("OFFICIAL_ROUTES_ENABLED", True)
OFFICIAL_ROUTES_REFRESH_SECONDS = max(
    3600, _env_int("OFFICIAL_ROUTES_REFRESH_SECONDS", 7 * 86400)
)
OFFICIAL_ROUTES_TIMEOUT_SECONDS = max(
    5, _env_int("OFFICIAL_ROUTES_TIMEOUT_SECONDS", 20)
)
OFFICIAL_ROUTES_CACHE_FILE = (
    os.getenv("OFFICIAL_ROUTES_CACHE_FILE", "").strip()
    or str(PROJECT_ROOT / "data" / "official_routes.cache.json")
)
SERPAPI_ROUTES_ENABLED = _env_bool("SERPAPI_ROUTES_ENABLED", True)
SERPAPI_ROUTES_REFRESH_SECONDS = max(
    3600, _env_int("SERPAPI_ROUTES_REFRESH_SECONDS", 7 * 86400)
)
SERPAPI_ROUTES_TIMEOUT_SECONDS = max(
    5, _env_int("SERPAPI_ROUTES_TIMEOUT_SECONDS", 30)
)
SERPAPI_ROUTES_CACHE_FILE = (
    os.getenv("SERPAPI_ROUTES_CACHE_FILE", "").strip()
    or str(PROJECT_ROOT / "data" / "serpapi_routes.cache.json")
)

AERLINGUS_SPUTNIK_URL = os.getenv(
    "AERLINGUS_SPUTNIK_URL",
    "https://openair-california.airtrfx.com/airfare-sputnik-service/v3/ei/fares/search",
)
AERLINGUS_API_KEY = os.getenv(
    "AERLINGUS_API_KEY",
    "HeQpRjsFI5xlAaSx2onkjc1HTK0ukqA1IrVvd5fvaMhNtzLTxInTpeYB1MK93pah",
).strip()
AERLINGUS_WORKERS = max(1, _env_int("AERLINGUS_WORKERS", 3))
AERLINGUS_FARES_PER_ROUTE = max(1, _env_int("AERLINGUS_FARES_PER_ROUTE", 4))
AERLINGUS_WIDEN_DATE_DAYS = max(0, _env_int("AERLINGUS_WIDEN_DATE_DAYS", 3))

EASYJET_COOKIES = os.getenv("EASYJET_COOKIES", "").strip()
EASYJET_AVAILABILITY_URL = os.getenv(
    "EASYJET_AVAILABILITY_URL",
    "https://www.easyjet.com/homepage/api/availability",
)
EASYJET_MAX_REQUESTS = max(1, _env_int("EASYJET_MAX_REQUESTS", 250))
EASYJET_WORKERS = max(1, _env_int("EASYJET_WORKERS", 2))

DUFFEL_API_KEY = os.getenv("DUFFEL_API_KEY", "").strip()
DUFFEL_URL = os.getenv(
    "DUFFEL_URL",
    "https://api.duffel.com/air/offer_requests",
)
DUFFEL_VERSION = os.getenv("DUFFEL_VERSION", "v2")
DUFFEL_SUPPLIER_TIMEOUT_MS = min(
    60000, max(2000, _env_int("DUFFEL_SUPPLIER_TIMEOUT_MS", 12000))
)
DUFFEL_MAX_CONNECTIONS = max(0, _env_int("DUFFEL_MAX_CONNECTIONS", 1))

CURRENCY = "EUR"
SWOOP_COUNTRY = "IE"
SWOOP_FORWARD_DAYS = _env_int("SWOOP_FORWARD_DAYS", 120)
SWOOP_RETRY_ATTEMPTS = max(1, _env_int("SWOOP_RETRY_ATTEMPTS", 2))
CACHE_TTL_MINUTES = _env_int("CACHE_TTL_MINUTES", 20)
EMPTY_CACHE_TTL_MINUTES = _env_int("EMPTY_CACHE_TTL_MINUTES", 5)
CACHE_MAX_ENTRIES = max(1, _env_int("CACHE_MAX_ENTRIES", 128))
PROVIDER_TIMEOUT_SECONDS = _env_int("PROVIDER_TIMEOUT_SECONDS", 45)
ENRICH_LIMIT = _env_int("ENRICH_LIMIT", 8)
MAX_RESULTS = _env_int("MAX_RESULTS", 100)

GOOGLE_FLIGHTS_FAST_LIMIT = max(1, _env_int("GOOGLE_FLIGHTS_FAST_LIMIT", 18))
GOOGLE_FLIGHTS_THOROUGH_LIMIT = max(
    1, _env_int("GOOGLE_FLIGHTS_THOROUGH_LIMIT", 60)
)
GOOGLE_FLIGHTS_DATE_PAIRS = max(1, _env_int("GOOGLE_FLIGHTS_DATE_PAIRS", 1))
GOOGLE_FLIGHTS_THOROUGH_DATE_PAIRS = max(
    1, _env_int("GOOGLE_FLIGHTS_THOROUGH_DATE_PAIRS", 6)
)
GOOGLE_FLIGHTS_ALL_DATE_PAIRS = max(
    1, _env_int("GOOGLE_FLIGHTS_ALL_DATE_PAIRS", 1)
)
GOOGLE_FLIGHTS_WORKERS = max(1, _env_int("GOOGLE_FLIGHTS_WORKERS", 6))
GOOGLE_FLIGHTS_MAX_REQUESTS = max(
    1, _env_int("GOOGLE_FLIGHTS_MAX_REQUESTS", 120)
)
GOOGLE_FLIGHTS_ALL_MAX_REQUESTS = max(
    1, _env_int("GOOGLE_FLIGHTS_ALL_MAX_REQUESTS", 220)
)

FAST_FLIGHTS_FAST_LIMIT = max(1, _env_int("FAST_FLIGHTS_FAST_LIMIT", 8))
FAST_FLIGHTS_THOROUGH_LIMIT = max(1, _env_int("FAST_FLIGHTS_THOROUGH_LIMIT", 24))
FAST_FLIGHTS_DATE_PAIRS = max(1, _env_int("FAST_FLIGHTS_DATE_PAIRS", 1))
FAST_FLIGHTS_THOROUGH_DATE_PAIRS = max(
    1, _env_int("FAST_FLIGHTS_THOROUGH_DATE_PAIRS", 3)
)
FAST_FLIGHTS_ALL_DATE_PAIRS = max(
    1, _env_int("FAST_FLIGHTS_ALL_DATE_PAIRS", 1)
)
FAST_FLIGHTS_WORKERS = max(1, _env_int("FAST_FLIGHTS_WORKERS", 2))
FAST_FLIGHTS_MAX_REQUESTS = max(1, _env_int("FAST_FLIGHTS_MAX_REQUESTS", 12))
FAST_FLIGHTS_ALL_MAX_REQUESTS = max(
    1, _env_int("FAST_FLIGHTS_ALL_MAX_REQUESTS", 6)
)
FAST_FLIGHTS_RETURN_SELECTIONS = max(
    1, _env_int("FAST_FLIGHTS_RETURN_SELECTIONS", 2)
)
FAST_FLIGHTS_RETURN_OPTIONS = max(1, _env_int("FAST_FLIGHTS_RETURN_OPTIONS", 5))
FAST_FLIGHTS_PROXY = os.getenv("FAST_FLIGHTS_PROXY", "").strip() or None

DUFFEL_FAST_LIMIT = max(1, _env_int("DUFFEL_FAST_LIMIT", 8))
DUFFEL_THOROUGH_LIMIT = max(1, _env_int("DUFFEL_THOROUGH_LIMIT", 20))
DUFFEL_DATE_PAIRS = max(1, _env_int("DUFFEL_DATE_PAIRS", 1))
DUFFEL_THOROUGH_DATE_PAIRS = max(1, _env_int("DUFFEL_THOROUGH_DATE_PAIRS", 2))
DUFFEL_ALL_DATE_PAIRS = max(1, _env_int("DUFFEL_ALL_DATE_PAIRS", 1))
DUFFEL_WORKERS = max(1, _env_int("DUFFEL_WORKERS", 4))
DUFFEL_MAX_REQUESTS = max(1, _env_int("DUFFEL_MAX_REQUESTS", 20))
DUFFEL_ALL_MAX_REQUESTS = max(
    1, _env_int("DUFFEL_ALL_MAX_REQUESTS", 150)
)
DUFFEL_MAX_OFFERS = max(1, _env_int("DUFFEL_MAX_OFFERS", 30))

FRONTEND_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "FRONTEND_ORIGINS",
        "http://localhost:3000,http://127.0.0.1:3000",
    ).split(",")
    if origin.strip()
]


def easyjet_configured() -> bool:
    return bool(EASYJET_COOKIES)


def serpapi_configured() -> bool:
    return bool(SERPAPI_API_KEY)


def aerlingus_configured() -> bool:
    return bool(AERLINGUS_API_KEY)


def duffel_configured() -> bool:
    return bool(DUFFEL_API_KEY)
