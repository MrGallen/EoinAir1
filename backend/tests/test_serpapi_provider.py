from app.models import SearchRequest
from app.providers import serpapi_provider


class FakeResponse:
    def __init__(self, payload: dict) -> None:
        self.payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return self.payload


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


def _payload() -> dict:
    return {
        "destinations": [
            {
                "name": "Lisbon",
                "country": "Portugal",
                "destination_airport": {"code": "LIS"},
                "start_date": "2027-03-26",
                "end_date": "2027-04-03",
                "flight_price": 120,
                "flight_duration": 165,
                "number_of_stops": 0,
                "airline": "TAP Air Portugal",
                "airline_code": "TP",
                "link": "https://www.google.com/travel/flights?example",
            }
        ]
    }


def test_serpapi_travel_explore_normalization(monkeypatch) -> None:
    monkeypatch.setattr(serpapi_provider, "serpapi_configured", lambda: True)
    monkeypatch.setattr(serpapi_provider, "SERPAPI_API_KEY", "test-key")
    monkeypatch.setattr(
        serpapi_provider.httpx,
        "get",
        lambda *args, **kwargs: FakeResponse(_payload()),
    )

    results, message = serpapi_provider.search_with_serpapi(
        _request(
            date_mode="exact",
            custom_start="2027-03-26",
            custom_end="2027-04-03",
        )
    )
    assert message is None
    assert len(results) == 1
    assert results[0].destination == "LIS"
    assert results[0].region == "europe"
    assert results[0].calendar_days == 9
    assert results[0].nights == 8
    assert results[0].price == 120
    assert results[0].source == "serpapi"
    assert results[0].booking_url == "https://www.google.com/travel/flights?example"


def test_serpapi_time_filter_is_not_supported(monkeypatch) -> None:
    monkeypatch.setattr(serpapi_provider, "serpapi_configured", lambda: True)

    results, message = serpapi_provider.search_with_serpapi(
        _request(outbound_time_from="08:00")
    )
    assert results == []
    assert message is not None
    assert "do not expose" in message


def test_serpapi_requires_key(monkeypatch) -> None:
    monkeypatch.setattr(serpapi_provider, "serpapi_configured", lambda: False)
    results, message = serpapi_provider.search_with_serpapi(_request())
    assert results == []
    assert message is not None
    assert "not configured" in message


def test_serpapi_exact_mode_sends_single_dates(monkeypatch) -> None:
    monkeypatch.setattr(serpapi_provider, "serpapi_configured", lambda: True)
    monkeypatch.setattr(serpapi_provider, "SERPAPI_API_KEY", "test-key")
    captured: dict = {}

    def fake_get(url, params, timeout):
        captured.update(params)
        return FakeResponse({"destinations": []})

    monkeypatch.setattr(serpapi_provider.httpx, "get", fake_get)

    serpapi_provider.search_with_serpapi(
        _request(
            date_mode="exact",
            custom_start="2027-03-26",
            custom_end="2027-04-03",
        )
    )
    assert captured["engine"] == "google_travel_explore"
    assert captured["outbound_date"] == "2027-03-26"
    assert captured["return_date"] == "2027-04-03"
    assert captured["stops"] == 1


def test_serpapi_flexible_mode_samples_single_date_pairs(monkeypatch) -> None:
    monkeypatch.setattr(serpapi_provider, "serpapi_configured", lambda: True)
    monkeypatch.setattr(serpapi_provider, "SERPAPI_API_KEY", "test-key")
    captured: list[dict] = []

    def fake_get(url, params, timeout):
        captured.append(dict(params))
        return FakeResponse({"destinations": []})

    monkeypatch.setattr(serpapi_provider.httpx, "get", fake_get)

    serpapi_provider.search_with_serpapi(_request(date_mode="flexible"))
    assert len(captured) == 1
    assert "," not in captured[0]["outbound_date"]
    assert "," not in captured[0]["return_date"]


def test_serpapi_uses_one_request_per_origin(monkeypatch) -> None:
    monkeypatch.setattr(serpapi_provider, "serpapi_configured", lambda: True)
    monkeypatch.setattr(serpapi_provider, "SERPAPI_API_KEY", "test-key")
    origins: list[str] = []

    def fake_get(url, params, timeout):
        origins.append(params["departure_id"])
        return FakeResponse({"destinations": []})

    monkeypatch.setattr(serpapi_provider.httpx, "get", fake_get)

    serpapi_provider.search_with_serpapi(
        _request(
            origins=["DUB", "SNN"],
            date_mode="exact",
            custom_start="2027-03-26",
            custom_end="2027-04-03",
        )
    )
    assert sorted(origins) == ["DUB", "SNN"]


def test_serpapi_single_airport_mode_sends_arrival_id(monkeypatch) -> None:
    monkeypatch.setattr(serpapi_provider, "serpapi_configured", lambda: True)
    monkeypatch.setattr(serpapi_provider, "SERPAPI_API_KEY", "test-key")
    captured: dict = {}

    def fake_get(url, params, timeout):
        captured.update(params)
        return FakeResponse({"destinations": []})

    monkeypatch.setattr(serpapi_provider.httpx, "get", fake_get)

    serpapi_provider.search_with_serpapi(
        _request(
            destination_mode="airports",
            destinations=["NRT"],
            date_mode="exact",
            custom_start="2027-03-26",
            custom_end="2027-04-03",
        )
    )
    assert captured["arrival_id"] == "NRT"


def test_serpapi_explicit_destination_filters_results(monkeypatch) -> None:
    monkeypatch.setattr(serpapi_provider, "serpapi_configured", lambda: True)
    monkeypatch.setattr(serpapi_provider, "SERPAPI_API_KEY", "test-key")
    payload = _payload()
    payload["destinations"].append(
        {
            "name": "Barcelona",
            "country": "Spain",
            "destination_airport": {"code": "BCN"},
            "start_date": "2027-03-26",
            "end_date": "2027-04-03",
            "flight_price": 90,
            "flight_duration": 150,
            "number_of_stops": 0,
            "airline": "Ryanair",
            "airline_code": "FR",
        }
    )
    monkeypatch.setattr(
        serpapi_provider.httpx,
        "get",
        lambda *args, **kwargs: FakeResponse(payload),
    )

    results, _ = serpapi_provider.search_with_serpapi(
        _request(
            destination_mode="airports",
            destinations=["LIS"],
            date_mode="exact",
            custom_start="2027-03-26",
            custom_end="2027-04-03",
        )
    )
    assert [result.destination for result in results] == ["LIS"]


def test_serpapi_country_mode_sends_arrival_area_id(monkeypatch) -> None:
    monkeypatch.setattr(serpapi_provider, "serpapi_configured", lambda: True)
    monkeypatch.setattr(serpapi_provider, "SERPAPI_API_KEY", "test-key")
    captured: dict = {}

    def fake_get(url, params, timeout):
        captured.update(params)
        return FakeResponse({"destinations": []})

    monkeypatch.setattr(serpapi_provider.httpx, "get", fake_get)

    serpapi_provider.search_with_serpapi(
        _request(
            destination_mode="countries",
            destinations=["Japan"],
            date_mode="exact",
            custom_start="2027-03-26",
            custom_end="2027-04-03",
        )
    )
    assert captured["arrival_area_id"] == "/m/03_3d"
    assert "arrival_id" not in captured


def test_serpapi_city_mode_targets_each_airport(monkeypatch) -> None:
    monkeypatch.setattr(serpapi_provider, "serpapi_configured", lambda: True)
    monkeypatch.setattr(serpapi_provider, "SERPAPI_API_KEY", "test-key")
    arrival_ids: list[str] = []

    def fake_get(url, params, timeout):
        if "arrival_id" in params:
            arrival_ids.append(params["arrival_id"])
        return FakeResponse({"destinations": []})

    monkeypatch.setattr(serpapi_provider.httpx, "get", fake_get)

    serpapi_provider.search_with_serpapi(
        _request(
            destination_mode="cities",
            destinations=["Tokyo"],
            date_mode="exact",
            custom_start="2027-03-26",
            custom_end="2027-04-03",
        )
    )
    assert sorted(arrival_ids) == ["HND", "NRT"]


def test_serpapi_fast_mode_covers_each_date_window(monkeypatch) -> None:
    monkeypatch.setattr(serpapi_provider, "serpapi_configured", lambda: True)
    monkeypatch.setattr(serpapi_provider, "SERPAPI_API_KEY", "test-key")
    outbound_dates: list[str] = []

    def fake_get(url, params, timeout):
        outbound_dates.append(params["outbound_date"])
        return FakeResponse({"destinations": []})

    monkeypatch.setattr(serpapi_provider.httpx, "get", fake_get)

    serpapi_provider.search_with_serpapi(
        _request(
            date_mode="range",
            date_windows=[
                {
                    "outbound_start": "2027-03-20",
                    "outbound_end": "2027-03-20",
                    "return_start": "2027-03-26",
                    "return_end": "2027-03-26",
                },
                {
                    "outbound_start": "2027-03-27",
                    "outbound_end": "2027-03-27",
                    "return_start": "2027-04-03",
                    "return_end": "2027-04-03",
                },
            ],
        )
    )
    assert set(outbound_dates) == {"2027-03-20", "2027-03-27"}
