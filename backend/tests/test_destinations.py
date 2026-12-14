from app.destinations import candidate_destinations, load_destinations
from app.models import SearchRequest
from app.regions import is_uk_or_ireland


def _request(**overrides) -> SearchRequest:
    payload = {
        "holiday": "2027-easter",
        "origins": ["DUB"],
        "destination_regions": ["europe"],
        "min_days": 5,
        "max_days": 14,
    }
    payload.update(overrides)
    return SearchRequest(**payload)


def test_destination_file_loads() -> None:
    destinations = load_destinations()
    assert len(destinations) > 100
    codes = {destination["code"] for destination in destinations}
    assert "BCN" in codes
    assert "LIS" in codes
    assert "JFK" in codes


def test_fast_search_limits_and_filters_by_region() -> None:
    destinations = candidate_destinations(_request(search_depth="fast"))
    assert 0 < len(destinations) <= 18
    assert all(destination["region"] == "europe" for destination in destinations)
    assert all(
        not is_uk_or_ireland(destination["country"])
        for destination in destinations
    )
    countries = {destination["country"] for destination in destinations}
    assert "HR" in countries
    assert "NO" in countries


def test_thorough_search_covers_more_destinations() -> None:
    fast = candidate_destinations(_request(search_depth="fast"))
    thorough = candidate_destinations(_request(search_depth="thorough"))
    assert len(thorough) > len(fast)
    assert len(thorough) <= 60


def test_all_except_uk_ie_uses_every_region() -> None:
    destinations = candidate_destinations(
        _request(destination_regions=["all_except_uk_ie"], search_depth="thorough")
    )
    regions = {destination["region"] for destination in destinations}
    assert len(regions) > 1
    assert all(
        not is_uk_or_ireland(destination["country"])
        for destination in destinations
    )


def test_latin_america_has_destinations() -> None:
    destinations = candidate_destinations(
        _request(destination_regions=["latin_america"], search_depth="thorough")
    )
    assert destinations
    assert all(
        destination["region"] == "latin_america"
        for destination in destinations
    )
