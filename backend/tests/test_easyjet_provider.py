from datetime import date

from app import search_tasks
from app.models import SearchRequest
from app.providers import easyjet_provider
from app.route_universe import RoutePlan


def _request(**overrides) -> SearchRequest:
    payload = {
        "holiday": "2027-easter",
        "origins": ["BFS"],
        "destination_regions": ["europe"],
        "min_days": 5,
        "max_days": 14,
        "date_mode": "range",
        "range_outbound_start": "2027-03-26",
        "range_outbound_end": "2027-03-28",
        "range_return_start": "2027-04-01",
        "range_return_end": "2027-04-03",
        "search_depth": "max",
    }
    payload.update(overrides)
    return SearchRequest(**payload)


def _fare(day, departure, arrival, price, origin, destination):
    return {
        "origin": origin,
        "destination": destination,
        "date": day,
        "departure_time": departure,
        "return_time": arrival,
        "price": price,
        "currency": "EUR",
    }


def test_row_fare_parses_nested_price_and_times() -> None:
    fare = easyjet_provider._row_fare(
        {
            "departureDate": "2027-03-26T06:40:00",
            "departureTime": "06:40",
            "arrivalTime": "10:55",
            "price": {"amount": 39.99, "currencyCode": "EUR"},
            "departureAirportCode": "BFS",
            "arrivalAirportCode": "DBV",
        },
        "BFS",
        "DBV",
        date(2027, 3, 26),
        date(2027, 3, 28),
    )
    assert fare is not None
    assert fare["date"] == date(2027, 3, 26)
    assert fare["price"] == 39.99
    assert fare["departure_time"] == "06:40"
    assert fare["return_time"] == "10:55"


def test_provider_pairs_outbound_and_inbound_fares(monkeypatch) -> None:
    def availability(client, origin, destination, start, end):
        if origin == "BFS":
            return [
                _fare(date(2027, 3, 27), "07:10", "11:25", 29.99, "BFS", destination),
            ], None
        return [
            _fare(date(2027, 4, 3), "19:10", "21:30", 35.50, destination, origin),
        ], None

    monkeypatch.setattr(easyjet_provider, "_availability", availability)
    monkeypatch.setattr(
        search_tasks,
        "plan_candidate_route_pairs",
        lambda request: RoutePlan(
            (("BFS", "DBV"),),
            total_pairs=1,
            limit=1,
            truncated=False,
        ),
    )

    results, message = easyjet_provider.search_with_easyjet(_request())
    assert message is None
    assert len(results) == 1
    assert results[0].origin == "BFS"
    assert results[0].destination == "DBV"
    assert results[0].departure_date == "2027-03-27"
    assert results[0].return_date == "2027-04-03"
    assert results[0].price == 65.49
    assert results[0].source == "easyjet"


class _BlockedResponse:
    status_code = 403

    def json(self):
        return {}


class _BlockedClient:
    def get(self, *args, **kwargs):
        return _BlockedResponse()


def test_availability_reports_akamai_block() -> None:
    fares, message = easyjet_provider._availability(
        _BlockedClient(),
        "BFS",
        "DBV",
        date(2027, 3, 26),
        date(2027, 3, 28),
    )
    assert fares == []
    assert message is not None
    assert "Akamai" in message
    assert "EASYJET_COOKIES" in message
