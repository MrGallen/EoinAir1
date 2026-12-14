from datetime import date

from app.models import SearchRequest
from app.providers import ryanair_provider
from app.providers.ryanair_provider import _fare_to_result


def _fare() -> dict:
    return {
        "outbound": {
            "departureAirport": {"iataCode": "DUB", "name": "Dublin"},
            "arrivalAirport": {
                "iataCode": "AGA",
                "name": "Agadir",
                "countryName": "Morocco",
                "city": {"countryCode": "ma", "name": "Agadir"},
            },
            "departureDate": "2026-12-20T07:10:00",
            "arrivalDate": "2026-12-20T10:55:00",
        },
        "inbound": {
            "departureAirport": {"iataCode": "AGA", "name": "Agadir"},
            "arrivalAirport": {"iataCode": "DUB", "name": "Dublin"},
            "departureDate": "2026-12-28T14:20:00",
            "arrivalDate": "2026-12-28T18:15:00",
        },
        "summary": {
            "price": {"value": 117.98, "currencyCode": "EUR"},
            "tripDurationDays": 8,
        },
    }


def test_ryanair_fare_normalization() -> None:
    result = _fare_to_result(_fare())
    assert result is not None
    assert result.origin == "DUB"
    assert result.destination == "AGA"
    assert result.destination_country == "Morocco"
    assert result.region == "africa"
    assert result.price == 117.98
    assert result.calendar_days == 9
    assert result.nights == 8
    assert result.departure_time == "07:10"
    assert result.return_time == "14:20"
    assert result.stops == 0
    assert result.source == "ryanair"
    assert "originIata=DUB" in (result.booking_url or "")
    assert "destinationIata=AGA" in (result.booking_url or "")
    assert "dateOut=2026-12-20" in (result.booking_url or "")
    assert "dateIn=2026-12-28" in (result.booking_url or "")
    assert "isReturn=true" in (result.booking_url or "")


def test_calendar_result_normalization() -> None:
    result = ryanair_provider._calendar_result(
        "DUB",
        "BCN",
        {
            "departureDate": "2027-01-07T07:40:00",
            "arrivalDate": "2027-01-07T11:10:00",
            "price": {"value": 21.99},
        },
        {
            "departureDate": "2027-01-22T18:20:00",
            "arrivalDate": "2027-01-22T21:45:00",
            "price": {"value": 30.0},
        },
    )
    assert result is not None
    assert result.destination == "BCN"
    assert result.price == 51.99
    assert result.departure_time == "07:40"
    assert result.return_time == "18:20"
    assert result.stops == 0
    assert result.source == "ryanair"


def test_calendar_fallback_pairs_daily_fares(monkeypatch) -> None:
    request = SearchRequest(
        holiday="2027-easter",
        origins=["DUB"],
        destination_regions=["europe"],
        outbound_days=["Fri", "Sat", "Sun"],
        return_days=["Sat", "Sun"],
        min_days=5,
        max_days=14,
    )
    monkeypatch.setattr(
        ryanair_provider,
        "_calendar_pairs",
        lambda request: [("DUB", "BCN")],
    )

    def fake_rows(client, origin, destination, month):
        if month.month != 3:
            return [], None
        if origin == "DUB":
            return [
                {
                    "departureDate": "2027-03-26T07:40:00",
                    "arrivalDate": "2027-03-26T11:10:00",
                    "price": {"value": 20.0},
                }
            ], None
        return [
            {
                "departureDate": "2027-04-03T18:20:00",
                "arrivalDate": "2027-04-03T21:45:00",
                "price": {"value": 30.0},
            }
        ], None

    monkeypatch.setattr(ryanair_provider, "_calendar_rows", fake_rows)
    results = ryanair_provider._calendar_fallback(
        object(),
        request,
        date(2027, 3, 20),
        date(2027, 4, 4),
    )
    assert len(results) == 1
    assert results[0].price == 50.0
    assert results[0].departure_date == "2027-03-26"
    assert results[0].return_date == "2027-04-03"
