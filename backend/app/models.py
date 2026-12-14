"""Request and response models for the EoinAir search API."""

import re
from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from .regions import ALL_EXCEPT_UK_IE, DEFAULT_REGIONS, REGION_LABELS

ALLOWED_ORIGINS = {"DUB", "NOC", "BFS", "BHD", "LDY", "SNN"}

DEFAULT_ORIGINS = ["DUB", "NOC", "BFS", "BHD", "LDY"]

REGION_ALIASES = {"asia": "asia_pacific"}

REGION_OPTIONS = set(REGION_LABELS)

SORT_OPTIONS = {"cheapest", "duration", "earliest"}

DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

PROVIDER_OPTIONS = {
    "auto",
    "swoop",
    "google_flights",
    "fast_flights",
    "ryanair",
    "easyjet",
    "aerlingus",
    "serpapi",
    "duffel",
}

DATE_MODES = {"flexible", "exact", "range"}
SEARCH_DEPTHS = {"fast", "thorough", "max"}

_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


class DateWindow(BaseModel):
    outbound_start: str
    outbound_end: str
    return_start: str
    return_end: str

    @model_validator(mode="after")
    def _check_window(self) -> "DateWindow":
        try:
            out_start = date.fromisoformat(self.outbound_start)
            out_end = date.fromisoformat(self.outbound_end)
            ret_start = date.fromisoformat(self.return_start)
            ret_end = date.fromisoformat(self.return_end)
        except ValueError as exc:
            raise ValueError("Date windows must use valid ISO dates") from exc
        if out_end < out_start or ret_end < ret_start:
            raise ValueError("Date window end dates cannot be before their start dates")
        if ret_end <= out_start:
            raise ValueError(
                "Date window return range must end after the outbound range starts"
            )
        return self


class SearchRequest(BaseModel):
    origins: list[str] = Field(default_factory=lambda: list(DEFAULT_ORIGINS))
    destination_regions: list[str] = Field(default_factory=lambda: list(DEFAULT_REGIONS))
    destination_mode: Literal[
        "regions",
        "countries",
        "cities",
        "airports",
        "anywhere",
    ] = "regions"
    destinations: list[str] = Field(default_factory=list)

    holiday: Optional[str] = None
    custom_start: Optional[str] = None
    custom_end: Optional[str] = None

    outbound_days: list[str] = Field(default_factory=lambda: ["Fri", "Sat", "Sun"])
    return_days: list[str] = Field(default_factory=lambda: ["Sat", "Sun"])

    min_days: int = Field(default=1, ge=1, le=60)
    max_days: Optional[int] = Field(default=None, ge=1, le=60)
    max_budget: Optional[int] = Field(default=None, ge=1, le=20000)
    range_outbound_start: Optional[str] = None
    range_outbound_end: Optional[str] = None
    range_return_start: Optional[str] = None
    range_return_end: Optional[str] = None
    date_windows: list[DateWindow] = Field(default_factory=list)

    min_price: Optional[int] = Field(default=None, ge=0, le=20000)
    airlines: list[str] = Field(default_factory=list)
    max_stops: Optional[int] = Field(default=None, ge=0, le=10)

    direct: bool = True
    indirect: bool = False

    sort_by: Literal["cheapest", "duration", "earliest", "latest"] = "cheapest"

    date_mode: Literal["flexible", "exact", "range"] = "flexible"
    search_depth: Literal["fast", "thorough", "max"] = "fast"

    outbound_time_from: Optional[str] = None
    outbound_time_to: Optional[str] = None
    return_time_from: Optional[str] = None
    return_time_to: Optional[str] = None

    provider: Literal[
        "auto",
        "swoop",
        "google_flights",
        "fast_flights",
        "ryanair",
        "easyjet",
        "aerlingus",
        "serpapi",
        "duffel",
    ] = "auto"

    @field_validator("origins")
    @classmethod
    def _check_origins(cls, value: list[str]) -> list[str]:
        cleaned = [code.strip().upper() for code in value if code and code.strip()]
        unknown = sorted(set(cleaned) - ALLOWED_ORIGINS)
        if unknown:
            raise ValueError(f"Unsupported origin(s): {', '.join(unknown)}")
        if not cleaned:
            raise ValueError("Select at least one departure airport")
        return cleaned

    @field_validator("destination_regions")
    @classmethod
    def _check_regions(cls, value: list[str]) -> list[str]:
        cleaned = [
            REGION_ALIASES.get(item.strip().lower(), item.strip().lower())
            for item in value
            if item and item.strip()
        ]
        unknown = sorted(set(cleaned) - REGION_OPTIONS)
        if unknown:
            raise ValueError(f"Unknown destination region(s): {', '.join(unknown)}")
        if not cleaned:
            raise ValueError("Select at least one destination region")
        return cleaned

    @field_validator("destinations")
    @classmethod
    def _check_destinations(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        seen: set[str] = set()
        for item in value:
            item = item.strip()
            if not item:
                continue
            key = item.casefold()
            if key in seen:
                continue
            seen.add(key)
            cleaned.append(item)
        return cleaned

    @field_validator("outbound_days", "return_days")
    @classmethod
    def _check_days(cls, value: list[str]) -> list[str]:
        cleaned = [day.strip().capitalize() for day in value if day and day.strip()]
        unknown = sorted(set(cleaned) - set(DAY_NAMES))
        if unknown:
            raise ValueError(f"Unknown weekday(s): {', '.join(unknown)}")
        if not cleaned:
            raise ValueError("Select at least one day of the week")
        return cleaned

    @field_validator(
        "outbound_time_from",
        "outbound_time_to",
        "return_time_from",
        "return_time_to",
    )
    @classmethod
    def _check_time(cls, value: Optional[str]) -> Optional[str]:
        if value is None or value == "":
            return None
        value = value.strip()
        if not _TIME_RE.match(value):
            raise ValueError(f"'{value}' is not a time in HH:MM format")
        return value

    @field_validator("max_days")
    @classmethod
    def _check_max_days(cls, value: Optional[int], info) -> Optional[int]:
        min_days = info.data.get("min_days")
        if value is not None and min_days is not None and value < min_days:
            raise ValueError("max_days cannot be smaller than min_days")
        return value

    @model_validator(mode="after")
    def _check_dates_and_filters(self) -> "SearchRequest":
        if bool(self.custom_start) != bool(self.custom_end):
            raise ValueError("custom_start and custom_end must be supplied together")
        if not self.direct and not self.indirect:
            raise ValueError("Select direct, indirect, or both")

        if (
            self.destination_mode not in {"regions", "anywhere"}
            and not self.destinations
        ):
            raise ValueError(
                "Choose at least one destination for the selected destination mode"
            )
        if self.date_windows and self.date_mode != "range":
            raise ValueError("Date windows require range date mode")

        if self.date_mode == "range" and not self.date_windows:
            values = (
                self.range_outbound_start,
                self.range_outbound_end,
                self.range_return_start,
                self.range_return_end,
            )
            if not all(values):
                raise ValueError(
                    "Range mode needs outbound and return start/end dates"
                )
            try:
                out_start, out_end, ret_start, ret_end = (
                    date.fromisoformat(value) for value in values
                )
            except ValueError as exc:
                raise ValueError("Range dates must be valid ISO dates") from exc
            if out_end < out_start or ret_end < ret_start:
                raise ValueError("Range end dates cannot be before their start dates")
            if ret_end <= out_start:
                raise ValueError("Return range must end after the outbound range starts")

        for start, end, label in (
            (self.outbound_time_from, self.outbound_time_to, "outbound"),
            (self.return_time_from, self.return_time_to, "return"),
        ):
            if start and end and start > end:
                raise ValueError(f"{label} time window cannot start after it ends")

        return self

    def region_ids(self) -> set[str]:
        """Region ids expanded so 'all_except_uk_ie' resolves to every bucket."""
        if ALL_EXCEPT_UK_IE in self.destination_regions:
            return set(REGION_OPTIONS) - {ALL_EXCEPT_UK_IE, "united_kingdom"}
        return set(self.destination_regions)

    def has_explicit_destinations(self) -> bool:
        return self.destination_mode not in {"regions", "anywhere"}

    def has_time_filter(self) -> bool:
        return any(
            (
                self.outbound_time_from,
                self.outbound_time_to,
                self.return_time_from,
                self.return_time_to,
            )
        )


class FlightResult(BaseModel):
    origin: str
    destination: str
    destination_city: str
    destination_country: str
    region: Optional[str] = None
    departure_date: str
    return_date: Optional[str] = None
    departure_time: Optional[str] = None
    return_time: Optional[str] = None
    price: float
    currency: Optional[str] = None
    duration_minutes: Optional[int] = None
    stops: Optional[int] = None
    airlines: list[str] = Field(default_factory=list)
    airline_names: list[str] = Field(default_factory=list)
    booking_url: Optional[str] = None
    calendar_days: Optional[int] = None
    nights: Optional[int] = None
    source: Optional[str] = None


class ProviderStat(BaseModel):
    provider: str
    results: int
    seconds: float
    message: Optional[str] = None


class SearchResponse(BaseModel):
    results: list[FlightResult]
    total: int
    recommendations: list[FlightResult] = Field(default_factory=list)
    recommendations_total: Optional[float] = None
    recommendations_currency: Optional[str] = None
    cached: bool = False
    message: Optional[str] = None
    source: Optional[str] = None
    notice: Optional[str] = None
    providers_tried: list[str] = Field(default_factory=list)
    provider_stats: list[ProviderStat] = Field(default_factory=list)
