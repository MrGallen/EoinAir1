from types import SimpleNamespace

from app.models import SearchRequest
from app.providers import swoop_provider


def _request(**overrides) -> SearchRequest:
    payload = {
        "holiday": "2027-easter",
        "origins": ["DUB"],
        "destination_regions": ["europe"],
        "direct": True,
        "indirect": False,
        "min_days": 5,
        "max_days": 14,
    }
    payload.update(overrides)
    return SearchRequest(**payload)


def _deal():
    return SimpleNamespace(
        origin="DUB",
        destination="LIS",
        destination_city="Lisbon",
        destination_country="Portugal",
        destination_region=SimpleNamespace(value="europe"),
        departure_date="2027-03-26",
        return_date="2027-04-03",
        price=99,
        currency="EUR",
        duration_minutes=165,
        stops=0,
        airlines=["TP"],
        airline_names=["TAP"],
        booking_url="https://example.com/booking",
    )


def test_swoop_normalization(monkeypatch) -> None:
    def fake_deals(*args, **kwargs):
        assert kwargs["max_stops"] == 0
        return SimpleNamespace(deals=[_deal()])

    monkeypatch.setattr(swoop_provider, "deals", fake_deals)

    results, message = swoop_provider.search_with_swoop(_request())
    assert message is None
    assert len(results) == 1
    assert results[0].source == "swoop"
    assert results[0].destination == "LIS"
    assert results[0].calendar_days == 9
    assert results[0].nights == 8


def test_swoop_indirect_request_does_not_crash(monkeypatch) -> None:
    monkeypatch.setattr(
        swoop_provider,
        "deals",
        lambda *args, **kwargs: SimpleNamespace(deals=[_deal()]),
    )

    results, message = swoop_provider.search_with_swoop(
        _request(direct=False, indirect=True)
    )
    assert results == []
    assert message is None


def test_swoop_time_enrichment(monkeypatch) -> None:
    def fake_deals(*args, **kwargs):
        return SimpleNamespace(deals=[_deal()])

    def fake_search_deal(*args, **kwargs):
        outbound = SimpleNamespace(
            itinerary=SimpleNamespace(departure_time=(7, 10))
        )
        inbound = SimpleNamespace(
            itinerary=SimpleNamespace(departure_time=(14, 20))
        )
        option = SimpleNamespace(
            price=99,
            legs=[
                SimpleNamespace(itinerary=outbound.itinerary),
                SimpleNamespace(itinerary=inbound.itinerary),
            ],
        )
        return SimpleNamespace(results=[option])

    monkeypatch.setattr(swoop_provider, "deals", fake_deals)
    monkeypatch.setattr(swoop_provider, "search_deal", fake_search_deal)

    results, message = swoop_provider.search_with_swoop(
        _request(
            outbound_time_from="07:00",
            outbound_time_to="08:00",
            return_time_from="14:00",
            return_time_to="15:00",
        )
    )
    assert message is None
    assert len(results) == 1
    assert results[0].departure_time == "07:10"
    assert results[0].return_time == "14:20"


def test_swoop_retries_transient_error(monkeypatch) -> None:
    calls = {"count": 0}

    def flaky_deals(*args, **kwargs):
        calls["count"] += 1
        if calls["count"] == 1:
            raise swoop_provider.SwoopError("gRPC status 13 INTERNAL")
        return SimpleNamespace(deals=[_deal()])

    monkeypatch.setattr(swoop_provider, "deals", flaky_deals)
    monkeypatch.setattr(swoop_provider.time, "sleep", lambda seconds: None)

    results, message = swoop_provider.search_with_swoop(_request())
    assert message is None
    assert len(results) == 1
    assert calls["count"] == 2


def test_swoop_does_not_retry_permanent_error(monkeypatch) -> None:
    calls = {"count": 0}

    def bad_deals(*args, **kwargs):
        calls["count"] += 1
        raise swoop_provider.SwoopError("Invalid request")

    monkeypatch.setattr(swoop_provider, "deals", bad_deals)
    monkeypatch.setattr(swoop_provider.time, "sleep", lambda seconds: None)

    results, message = swoop_provider.search_with_swoop(_request())
    assert results == []
    assert message is not None
    assert calls["count"] == 1


def test_swoop_time_enrichment_failure_does_not_crash(monkeypatch) -> None:
    monkeypatch.setattr(
        swoop_provider,
        "deals",
        lambda *args, **kwargs: SimpleNamespace(deals=[_deal()]),
    )

    def broken_search(*args, **kwargs):
        raise RuntimeError("upstream exploded")

    monkeypatch.setattr(swoop_provider, "search_deal", broken_search)

    results, message = swoop_provider.search_with_swoop(
        _request(
            outbound_time_from="07:00",
            outbound_time_to="08:00",
        )
    )
    assert results == []
    assert message is not None
    assert "departure times" in message
