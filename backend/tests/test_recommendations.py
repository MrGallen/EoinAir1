from app.models import FlightResult
from app.recommendations import build_recommendations


def _result(**overrides) -> FlightResult:
    payload = {
        "origin": "DUB",
        "destination": "LIS",
        "destination_city": "Lisbon",
        "destination_country": "Portugal",
        "region": "europe",
        "departure_date": "2027-03-26",
        "return_date": "2027-04-03",
        "price": 100.0,
        "currency": "EUR",
        "stops": 0,
        "duration_minutes": 180,
        "source": "test",
    }
    payload.update(overrides)
    return FlightResult(**payload)


def test_recommends_cheapest_origin_per_destination() -> None:
    recommended, total, currency = build_recommendations(
        [
            _result(origin="SNN", price=140.0),
            _result(origin="DUB", price=90.0),
        ]
    )
    assert len(recommended) == 1
    assert recommended[0].origin == "DUB"
    assert total == 90.0
    assert currency == "EUR"


def test_recommends_one_trip_per_destination_sorted_by_price() -> None:
    recommended, total, _ = build_recommendations(
        [
            _result(destination="LIS", destination_city="Lisbon", price=120.0),
            _result(
                destination="FAO",
                destination_city="Faro",
                destination_country="Portugal",
                price=60.0,
            ),
            _result(destination="LIS", destination_city="Lisbon", price=80.0),
        ]
    )
    assert [result.destination for result in recommended] == ["FAO", "LIS"]
    assert recommended[1].price == 80.0
    assert total == 140.0


def test_recommendation_limit_is_applied() -> None:
    recommended, _, _ = build_recommendations(
        [
            _result(destination="A", price=10.0),
            _result(destination="B", price=20.0),
            _result(destination="C", price=30.0),
        ],
        limit=2,
    )
    assert [result.destination for result in recommended] == ["A", "B"]


def test_empty_results_have_no_recommendations() -> None:
    assert build_recommendations([]) == ([], None, None)
