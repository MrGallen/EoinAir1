import pytest

from app.destination_targets import (
    destination_airports,
    destination_options,
    validate_destination_targets,
)
from app.models import SearchRequest


def _request(**overrides) -> SearchRequest:
    payload = {
        "holiday": "2027-easter",
        "origins": ["DUB"],
        "destination_regions": ["europe"],
    }
    payload.update(overrides)
    return SearchRequest(**payload)


def test_country_resolves_to_airports() -> None:
    airports = destination_airports(
        _request(destination_mode="countries", destinations=["Japan"])
    )
    assert airports is not None
    assert {"NRT", "HND"} <= airports


def test_country_iso_code_resolves_to_airports() -> None:
    airports = destination_airports(
        _request(destination_mode="countries", destinations=["JP"])
    )
    assert airports is not None
    assert {"NRT", "HND"} <= airports


def test_city_resolves_to_its_airports() -> None:
    airports = destination_airports(
        _request(destination_mode="cities", destinations=["Tokyo"])
    )
    assert airports == frozenset({"HND", "NRT"})


def test_airport_mode_resolves_exactly() -> None:
    airports = destination_airports(
        _request(destination_mode="airports", destinations=["NRT"])
    )
    assert airports == frozenset({"NRT"})


def test_region_and_anywhere_have_no_explicit_filter() -> None:
    assert destination_airports(_request()) is None
    assert (
        destination_airports(_request(destination_mode="anywhere")) is None
    )


def test_unknown_destination_is_rejected() -> None:
    request = _request(
        destination_mode="airports", destinations=["ZZZ"]
    )
    with pytest.raises(ValueError, match="No airports found"):
        validate_destination_targets(request)


def test_destination_options_include_country_city_and_airport_choices() -> None:
    options = destination_options()
    assert {"code": "JP", "label": "Japan"} in options["countries"]
    assert any(item["code"] == "Tokyo" for item in options["cities"])
    assert any(item["code"] == "NRT" for item in options["airports"])
