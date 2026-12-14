from datetime import date

import pytest

from app.models import SearchRequest
from app.providers import aerlingus_provider


@pytest.fixture(autouse=True)
def clear_cache() -> None:
    aerlingus_provider._CACHE.clear()


class FakeResponse:
    def __init__(self, payload, status_code=200) -> None:
        self.payload = payload
        self.status_code = status_code

    def raise_for_status(self) -> None:
        return None

    def json(self):
        return self.payload


def _fare(origin: str, destination: str, departure: str, price: float) -> dict:
    return {
        "departureDate": departure,
        "priceSpecification": {
            "totalPrice": price,
            "currencyCode": "EUR",
        },
        "outboundFlight": {
            "departureAirportIataCode": origin,
            "arrivalAirportIataCode": destination,
            "destination": {
                "city": {"name": "Lisbon"},
                "country": {"name": "Portugal"},
            },
        },
    }


def _request(**overrides) -> SearchRequest:
    payload = {
        "origins": ["DUB"],
        "destination_mode": "airports",
        "destinations": ["LIS"],
        "custom_start": "2027-03-20",
        "custom_end": "2027-04-04",
        "outbound_days": ["Fri", "Sat", "Sun"],
        "return_days": ["Sat", "Sun"],
        "min_days": 5,
        "max_days": 14,
        "direct": True,
        "indirect": False,
    }
    payload.update(overrides)
    return SearchRequest(**payload)


def test_aerlingus_combines_one_way_fares(monkeypatch) -> None:
    calls = []

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append(json)
        if json["origins"] == ["DUB"] and json["destinations"] == ["LIS"]:
            return FakeResponse([_fare("DUB", "LIS", "2027-03-26", 50)])
        if json["origins"] == ["LIS"] and json["destinations"] == ["DUB"]:
            return FakeResponse([_fare("LIS", "DUB", "2027-04-03", 60)])
        return FakeResponse([])

    monkeypatch.setattr(aerlingus_provider.httpx, "post", fake_post)

    results, message = aerlingus_provider.search_with_aerlingus(_request())
    assert message is None
    assert len(results) == 1
    result = results[0]
    assert result.origin == "DUB"
    assert result.destination == "LIS"
    assert result.price == 110
    assert result.departure_date == "2027-03-26"
    assert result.return_date == "2027-04-03"
    assert result.calendar_days == 9
    assert result.nights == 8
    assert result.stops == 0
    assert result.source == "aerlingus"
    assert result.region == "europe"
    assert result.booking_url is not None
    assert "flightSearchResult.html" in result.booking_url
    assert "sourceAirportCode_0=DUB" in result.booking_url
    assert "departureDate_1=2027-04-03" in result.booking_url
    assert len(calls) == 2


def test_aerlingus_skips_time_filters(monkeypatch) -> None:
    monkeypatch.setattr(
        aerlingus_provider.httpx,
        "post",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("should not call Sputnik")
        ),
    )
    results, message = aerlingus_provider.search_with_aerlingus(
        _request(outbound_time_from="08:00")
    )
    assert results == []
    assert message is not None
    assert "departure times" in message


def test_aerlingus_skips_indirect_only(monkeypatch) -> None:
    monkeypatch.setattr(
        aerlingus_provider.httpx,
        "post",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("should not call Sputnik")
        ),
    )
    results, message = aerlingus_provider.search_with_aerlingus(
        _request(direct=False, indirect=True)
    )
    assert results == []
    assert message is not None
    assert "stop counts" in message


def test_aerlingus_requires_key(monkeypatch) -> None:
    monkeypatch.setattr(
        aerlingus_provider,
        "aerlingus_configured",
        lambda: False,
    )
    results, message = aerlingus_provider.search_with_aerlingus(_request())
    assert results == []
    assert message is not None
    assert "not configured" in message


def test_aerlingus_reports_rejected_key(monkeypatch) -> None:
    monkeypatch.setattr(
        aerlingus_provider.httpx,
        "post",
        lambda *args, **kwargs: FakeResponse([], status_code=401),
    )
    results, message = aerlingus_provider.search_with_aerlingus(_request())
    assert results == []
    assert message is not None
    assert "rejected the key" in message


def test_aerlingus_sputnik_response_is_cached(monkeypatch) -> None:
    calls = {"count": 0}

    def fake_post(*args, **kwargs):
        calls["count"] += 1
        return FakeResponse([_fare("DUB", "LIS", "2027-03-26", 50)])

    monkeypatch.setattr(aerlingus_provider.httpx, "post", fake_post)
    first = aerlingus_provider._post(
        ["DUB"], ["LIS"], date(2027, 3, 20), date(2027, 4, 4), None
    )
    second = aerlingus_provider._post(
        ["DUB"], ["LIS"], date(2027, 3, 20), date(2027, 4, 4), None
    )
    assert first == second
    assert calls["count"] == 1
