import pytest

from app.models import FlightResult, SearchRequest
from app.routes import search as search_module


@pytest.fixture(autouse=True)
def clear_cache(monkeypatch) -> None:
    search_module._CACHE.clear()
    monkeypatch.setattr(search_module, "aerlingus_configured", lambda: False)


def _request(**overrides) -> SearchRequest:
    payload = {
        "holiday": "2026-november-break",
        "origins": ["DUB"],
        "destination_regions": ["europe"],
        "direct": True,
        "indirect": False,
        "min_days": 2,
        "max_days": 4,
    }
    payload.update(overrides)
    return SearchRequest(**payload)


def _result(**overrides) -> FlightResult:
    payload = {
        "origin": "DUB",
        "destination": "LIS",
        "destination_city": "Lisbon",
        "destination_country": "Portugal",
        "region": "europe",
        "departure_date": "2026-11-28",
        "return_date": "2026-11-29",
        "price": 80.0,
        "stops": 0,
        "airlines": ["TP"],
        "airline_names": ["TAP"],
        "source": "test",
    }
    payload.update(overrides)
    return FlightResult(**payload)


def test_auto_merges_sources(monkeypatch) -> None:
    monkeypatch.setattr(search_module, "serpapi_configured", lambda: False)
    monkeypatch.setattr(
        search_module,
        "search_with_google_flights",
        lambda request: (
            [
                _result(
                    destination="BCN",
                    destination_city="Barcelona",
                    destination_country="Spain",
                    price=90.0,
                    source="google_flights",
                )
            ],
            None,
        ),
    )
    monkeypatch.setattr(
        search_module,
        "search_with_fast_flights",
        lambda request: ([], None),
    )
    monkeypatch.setattr(
        search_module,
        "search_with_ryanair",
        lambda request: ([_result(source="ryanair")], None),
    )

    response = search_module.search(_request())
    assert response.total == 2
    assert response.source == "google_flights + ryanair"
    assert response.providers_tried == ["google_flights", "ryanair"]
    assert response.notice is None
    assert response.message is None


def test_auto_keeps_notice_from_empty_provider(monkeypatch) -> None:
    monkeypatch.setattr(search_module, "serpapi_configured", lambda: False)
    monkeypatch.setattr(
        search_module,
        "search_with_google_flights",
        lambda request: ([], "google empty"),
    )
    monkeypatch.setattr(
        search_module,
        "search_with_fast_flights",
        lambda request: ([], None),
    )
    monkeypatch.setattr(
        search_module,
        "search_with_ryanair",
        lambda request: ([_result()], None),
    )

    response = search_module.search(_request())
    assert response.total == 1
    assert response.source == "ryanair"
    assert response.providers_tried == ["google_flights", "ryanair"]
    assert response.notice == "google empty"
    assert response.message is None


def test_auto_keeps_coverage_notice_when_results_exist(monkeypatch) -> None:
    monkeypatch.setattr(search_module, "serpapi_configured", lambda: False)
    monkeypatch.setattr(
        search_module,
        "search_with_google_flights",
        lambda request: (
            [_result(destination="BCN", source="google_flights")],
            "Route coverage was capped at 18 of 40 matching routes.",
        ),
    )
    monkeypatch.setattr(
        search_module,
        "search_with_fast_flights",
        lambda request: ([], None),
    )
    monkeypatch.setattr(
        search_module,
        "search_with_ryanair",
        lambda request: ([_result(source="ryanair")], None),
    )

    response = search_module.search(_request())

    assert response.total == 2
    assert response.notice == (
        "Route coverage was capped at 18 of 40 matching routes."
    )
    assert response.message is None


def test_auto_dedupes_same_itinerary_across_sources(monkeypatch) -> None:
    monkeypatch.setattr(search_module, "serpapi_configured", lambda: False)
    monkeypatch.setattr(
        search_module,
        "search_with_google_flights",
        lambda request: (
            [_result(price=90.0, source="google_flights")],
            None,
        ),
    )
    monkeypatch.setattr(
        search_module,
        "search_with_fast_flights",
        lambda request: ([], None),
    )
    monkeypatch.setattr(
        search_module,
        "search_with_ryanair",
        lambda request: ([_result(price=80.0, source="ryanair")], None),
    )

    response = search_module.search(_request())

    assert response.total == 1
    assert response.results[0].price == 80.0
    assert response.results[0].source == "google_flights + ryanair"
    assert response.source == "google_flights + ryanair"


def test_auto_skips_serpapi_when_time_filter_is_set(monkeypatch) -> None:
    monkeypatch.setattr(search_module, "serpapi_configured", lambda: True)
    monkeypatch.setattr(
        search_module,
        "search_with_google_flights",
        lambda request: ([], None),
    )
    monkeypatch.setattr(
        search_module,
        "search_with_fast_flights",
        lambda request: (
            [
                _result(
                    departure_time="09:00",
                    return_time="10:00",
                    source="fast_flights",
                )
            ],
            None,
        ),
    )
    monkeypatch.setattr(
        search_module,
        "search_with_ryanair",
        lambda request: ([], None),
    )

    response = search_module.search(
        _request(
            outbound_time_from="08:00",
            outbound_time_to="12:00",
            return_time_from="08:00",
            return_time_to="12:00",
        )
    )
    assert response.total == 1
    assert response.providers_tried == ["fast_flights", "ryanair"]
    assert response.notice is not None
    assert "SerpApi was skipped" in response.notice
    assert "Google Flights (swoop) was skipped" in response.notice


def test_auto_uses_serpapi_when_configured(monkeypatch) -> None:
    monkeypatch.setattr(search_module, "serpapi_configured", lambda: True)
    monkeypatch.setattr(
        search_module,
        "search_with_google_flights",
        lambda request: ([], None),
    )
    monkeypatch.setattr(
        search_module,
        "search_with_fast_flights",
        lambda request: ([], None),
    )
    monkeypatch.setattr(
        search_module,
        "search_with_ryanair",
        lambda request: ([], None),
    )
    monkeypatch.setattr(
        search_module,
        "search_with_serpapi",
        lambda request: (
            [
                _result(
                    destination="AGP",
                    destination_city="Malaga",
                    destination_country="Spain",
                    source="serpapi",
                )
            ],
            None,
        ),
    )

    response = search_module.search(_request())
    assert response.total == 1
    assert response.source == "serpapi"
    assert response.providers_tried == ["google_flights", "ryanair", "serpapi"]


def test_search_response_is_cached(monkeypatch) -> None:
    calls = {"count": 0}

    def fake_ryanair(request):
        calls["count"] += 1
        return [_result()], None

    monkeypatch.setattr(search_module, "serpapi_configured", lambda: False)
    monkeypatch.setattr(
        search_module,
        "search_with_google_flights",
        lambda request: ([], None),
    )
    monkeypatch.setattr(
        search_module,
        "search_with_fast_flights",
        lambda request: ([], None),
    )
    monkeypatch.setattr(search_module, "search_with_ryanair", fake_ryanair)

    first = search_module.search(_request())
    second = search_module.search(_request())
    assert first.cached is False
    assert second.cached is True
    assert calls["count"] == 1


def test_cache_key_tracks_serpapi_availability(monkeypatch) -> None:
    request = _request()
    monkeypatch.setattr(search_module, "serpapi_configured", lambda: False)
    without_key = search_module._cache_key(request)
    monkeypatch.setattr(search_module, "serpapi_configured", lambda: True)
    with_key = search_module._cache_key(request)
    assert without_key != with_key


def test_cache_is_bounded(monkeypatch) -> None:
    monkeypatch.setattr(search_module, "CACHE_MAX_ENTRIES", 1)
    monkeypatch.setattr(search_module, "serpapi_configured", lambda: False)
    monkeypatch.setattr(
        search_module,
        "search_with_google_flights",
        lambda request: ([], None),
    )
    monkeypatch.setattr(
        search_module,
        "search_with_fast_flights",
        lambda request: ([], None),
    )
    monkeypatch.setattr(
        search_module,
        "search_with_ryanair",
        lambda request: ([_result()], None),
    )

    search_module.search(_request())
    search_module.search(_request(max_budget=200))
    assert len(search_module._CACHE) == 1


def test_search_response_includes_recommendations(monkeypatch) -> None:
    monkeypatch.setattr(search_module, "serpapi_configured", lambda: False)
    monkeypatch.setattr(
        search_module,
        "search_with_google_flights",
        lambda request: ([], None),
    )
    monkeypatch.setattr(
        search_module,
        "search_with_ryanair",
        lambda request: (
            [
                _result(destination="LIS", destination_city="Lisbon", price=120.0, currency="EUR"),
                _result(destination="FAO", destination_city="Faro", price=70.0, currency="EUR"),
                _result(destination="LIS", destination_city="Lisbon", price=90.0, currency="EUR"),
            ],
            None,
        ),
    )

    response = search_module.search(_request())
    assert [item.destination for item in response.recommendations] == ["FAO", "LIS"]
    assert response.recommendations[1].price == 90.0
    assert response.recommendations_total == 160.0
    assert response.recommendations_currency == "EUR"


def test_cache_key_tracks_aerlingus_availability(monkeypatch) -> None:
    request = _request()
    monkeypatch.setattr(search_module, "aerlingus_configured", lambda: False)
    without_key = search_module._cache_key(request)
    monkeypatch.setattr(search_module, "aerlingus_configured", lambda: True)
    with_key = search_module._cache_key(request)
    assert without_key != with_key


def test_auto_includes_aerlingus(monkeypatch) -> None:
    monkeypatch.setattr(search_module, "serpapi_configured", lambda: False)
    monkeypatch.setattr(search_module, "aerlingus_configured", lambda: True)
    monkeypatch.setattr(search_module, "easyjet_configured", lambda: False)
    monkeypatch.setattr(search_module, "duffel_configured", lambda: False)
    monkeypatch.setattr(
        search_module, "search_with_google_flights", lambda request: ([], None)
    )
    monkeypatch.setattr(
        search_module, "search_with_ryanair", lambda request: ([], None)
    )
    monkeypatch.setattr(
        search_module,
        "search_with_aerlingus",
        lambda request: ([_result(source="aerlingus")], None),
    )

    response = search_module.search(_request())
    assert response.total == 1
    assert response.source == "aerlingus"
    assert response.providers_tried == ["google_flights", "ryanair", "aerlingus"]
    assert response.provider_stats
    assert any(stat.provider == "aerlingus" for stat in response.provider_stats)


def test_explicit_provider_records_stats(monkeypatch) -> None:
    monkeypatch.setattr(
        search_module,
        "search_with_aerlingus",
        lambda request: ([_result(source="aerlingus")], None),
    )
    response = search_module.search(_request(provider="aerlingus"))
    assert response.source == "aerlingus"
    assert len(response.provider_stats) == 1
    assert response.provider_stats[0].provider == "aerlingus"


def test_auto_reports_empty_providers_when_nothing_matches(monkeypatch) -> None:
    monkeypatch.setattr(search_module, "serpapi_configured", lambda: False)
    monkeypatch.setattr(search_module, "easyjet_configured", lambda: False)
    monkeypatch.setattr(search_module, "duffel_configured", lambda: False)
    monkeypatch.setattr(
        search_module, "search_with_google_flights", lambda request: ([], None)
    )
    monkeypatch.setattr(
        search_module, "search_with_ryanair", lambda request: ([], None)
    )

    response = search_module.search(_request())
    assert response.total == 0
    assert response.message is not None
    assert "google_flights returned no results" in response.message
    assert "ryanair returned no results" in response.message
