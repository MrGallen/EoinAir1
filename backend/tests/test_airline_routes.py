from app.airline_routes import _normalise, load_snapshot


def test_bundled_snapshot_covers_recent_routes() -> None:
    origins = load_snapshot()["origins"]
    codes = {
        route["code"]
        for entry in origins.values()
        for route in entry["routes"]
    }
    for code in (
        "TOS",
        "BGO",
        "TLL",
        "SFO",
        "LAX",
        "LAS",
        "MIA",
        "YYZ",
        "YYT",
        "PEK",
        "PVG",
        "RVN",
    ):
        assert code in codes


def test_normalise_keeps_only_supported_origins_and_route_metadata() -> None:
    payload = _normalise(
        {
            "DUB": {
                "city_name": "Dublin",
                "country_code": "IE",
                "name": "Dublin Airport",
                "routes": [
                    {"iata": "TOS"},
                    {"iata": "TOS"},
                    {"iata": "TLL"},
                ],
            },
            "LHR": {
                "city_name": "London",
                "routes": [{"iata": "JFK"}],
            },
            "TOS": {
                "city_name": "Tromso",
                "country_code": "NO",
                "name": "Tromso Airport",
            },
            "TLL": {
                "city_name": "Tallinn",
                "country_code": "EE",
                "name": "Tallinn Airport",
            },
        }
    )

    assert set(payload["origins"]) == {"DUB"}
    assert payload["origins"]["DUB"]["routes"] == [
        {
            "code": "TOS",
            "city": "Tromso",
            "country": "NO",
            "name": "Tromso Airport",
        },
        {
            "code": "TLL",
            "city": "Tallinn",
            "country": "EE",
            "name": "Tallinn Airport",
        },
    ]
