from datetime import date
from types import SimpleNamespace

from app.models import SearchRequest
from app import search_tasks
from app.route_universe import RoutePlan
from app.providers import google_flights_provider


def _request(**overrides) -> SearchRequest:
    payload = {
        "holiday": "2027-easter",
        "origins": ["DUB"],
        "destination_regions": ["europe"],
        "direct": True,
        "indirect": False,
        "min_days": 5,
        "max_days": 14,
        "date_mode": "exact",
        "custom_start": "2027-03-26",
        "custom_end": "2027-04-03",
    }
    payload.update(overrides)
    return SearchRequest(**payload)


def _itinerary(
    departure_time=(7, 10),
    travel_time=120,
    stop_count=0,
    airline="FR",
    airline_name="Ryanair",
):
    return SimpleNamespace(
        departure_time=departure_time,
        travel_time=travel_time,
        stop_count=stop_count,
        segments=[
            SimpleNamespace(airline=airline, airline_name=airline_name),
        ],
        airline_code=airline,
        airline_names=[airline_name],
        layovers=[],
    )


def _plan(pairs):
    return RoutePlan(
        tuple(pairs),
        total_pairs=len(pairs),
        limit=len(pairs),
        truncated=False,
    )


def _option(destination="BCN", price=120.0):
    return SimpleNamespace(
        price=price,
        currency="EUR",
        legs=[
            SimpleNamespace(
                origin="DUB",
                destination=destination,
                itinerary=_itinerary(),
            ),
            SimpleNamespace(
                origin=destination,
                destination="DUB",
                itinerary=_itinerary(
                    departure_time=(18, 30),
                    travel_time=130,
                ),
            ),
        ],
    )


def test_option_normalisation() -> None:
    result = google_flights_provider._normalise_option(
        _option(),
        date(2027, 3, 26),
        date(2027, 4, 3),
    )
    assert result is not None
    assert result.origin == "DUB"
    assert result.destination == "BCN"
    assert result.destination_city == "Barcelona"
    assert result.destination_country == "Spain"
    assert result.region == "europe"
    assert result.departure_time == "07:10"
    assert result.return_time == "18:30"
    assert result.duration_minutes == 250
    assert result.stops == 0
    assert result.airlines == ["FR"]
    assert result.airline_names == ["Ryanair"]
    assert result.price == 120.0
    assert result.source == "google_flights"
    assert "google.com/travel/flights" in (result.booking_url or "")


def test_ireland_destination_is_excluded() -> None:
    result = google_flights_provider._normalise_option(
        _option(destination="DUB"),
        date(2027, 3, 26),
        date(2027, 4, 3),
    )
    assert result is None


def test_evenly_spaced_pairs_include_first_and_last() -> None:
    pairs = [
        (date(2027, 3, 26), date(2027, 4, 3)),
        (date(2027, 3, 27), date(2027, 4, 3)),
        (date(2027, 3, 28), date(2027, 4, 3)),
    ]
    assert google_flights_provider._evenly_spaced(pairs, 2) == [
        pairs[0],
        pairs[-1],
    ]


def test_provider_normalises_search_results(monkeypatch) -> None:
    monkeypatch.setattr(
        search_tasks,
        "plan_candidate_route_pairs",
        lambda request: _plan([("DUB", "BCN")]),
    )
    monkeypatch.setattr(
        google_flights_provider,
        "_search_route",
        lambda *args, **kwargs: [
            google_flights_provider._normalise_option(
                _option(),
                date(2027, 3, 26),
                date(2027, 4, 3),
            )
        ],
    )

    results, message = google_flights_provider.search_with_google_flights(_request())
    assert message is None
    assert len(results) == 1
    assert results[0].destination == "BCN"


def test_provider_reports_empty_results(monkeypatch) -> None:
    monkeypatch.setattr(
        search_tasks,
        "plan_candidate_route_pairs",
        lambda request: _plan([("DUB", "BCN")]),
    )
    monkeypatch.setattr(
        google_flights_provider,
        "_search_route",
        lambda *args, **kwargs: [],
    )

    results, message = google_flights_provider.search_with_google_flights(_request())
    assert results == []
    assert message is not None
    assert "no fares" in message


def test_provider_explains_return_time_filter_limitation(monkeypatch) -> None:
    monkeypatch.setattr(
        search_tasks,
        "plan_candidate_route_pairs",
        lambda request: _plan([("DUB", "BCN")]),
    )
    result = google_flights_provider._normalise_option(
        _option(),
        date(2027, 3, 26),
        date(2027, 4, 3),
    )
    result.return_time = None
    monkeypatch.setattr(
        google_flights_provider,
        "_search_route",
        lambda *args, **kwargs: [result],
    )

    results, message = google_flights_provider.search_with_google_flights(
        _request(return_time_from="08:00")
    )
    assert results == []
    assert message is not None
    assert "return departure times" in message


def test_thorough_task_rotation_samples_all_date_pairs(monkeypatch) -> None:
    monkeypatch.setattr(
        search_tasks,
        "plan_candidate_route_pairs",
        lambda request: _plan(
            [("DUB", "BCN"), ("DUB", "LIS"), ("DUB", "MAD")]
        ),
    )
    pairs = [
        (date(2027, 3, 26), date(2027, 4, 3)),
        (date(2027, 3, 27), date(2027, 4, 4)),
    ]
    monkeypatch.setattr(
        google_flights_provider,
        "_date_pairs",
        lambda request, start, end: pairs,
    )
    monkeypatch.setattr(google_flights_provider, "GOOGLE_FLIGHTS_MAX_REQUESTS", 6)
    calls: list[tuple] = []

    def fake_route(origin, destination, departure, returning, max_stops):
        calls.append((origin, destination, departure, returning))
        return []

    monkeypatch.setattr(google_flights_provider, "_search_route", fake_route)

    google_flights_provider.search_with_google_flights(_request())
    assert len(calls) == 6
    assert {
        (destination, departure, returning)
        for _, destination, departure, returning in calls
    } == {
        (destination, departure, returning)
        for destination in ["BCN", "LIS", "MAD"]
        for departure, returning in pairs
    }
