from app import serpapi_routes


class _Response:
    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return {
            "destinations": [
                {
                    "name": "Tromso",
                    "number_of_stops": 0,
                    "destination_airport": {"code": "TOS"},
                },
                {
                    "name": "Las Vegas",
                    "number_of_stops": 0,
                    "destination_airport": {"code": "LAS"},
                },
                {
                    "name": "Connected",
                    "number_of_stops": 1,
                    "destination_airport": {"code": "MIA"},
                },
                {
                    "name": "Duplicate",
                    "number_of_stops": 0,
                    "destination_airport": {"code": "TOS"},
                },
                {
                    "name": "Unknown",
                    "number_of_stops": 0,
                    "destination_airport": {"code": "ZZZ"},
                },
                {"name": "No airport"},
            ]
        }


def test_fetch_origin_parses_travel_explore_destinations(monkeypatch) -> None:
    monkeypatch.setattr(
        serpapi_routes.httpx,
        "get",
        lambda *args, **kwargs: _Response(),
    )
    assert serpapi_routes._fetch_origin("DUB") == [
        {"code": "TOS", "city": "Tromso", "country": "NO"},
        {"code": "LAS", "city": "Las Vegas", "country": "US"},
    ]
