import os
from datetime import date, timedelta

import httpx
import pytest

from app.config import RYANAIR_URL
from app.providers.aerlingus_provider import _post

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        os.getenv("RUN_LIVE_TESTS") != "1",
        reason="set RUN_LIVE_TESTS=1 to run live network smoke tests",
    ),
]


def test_ryanair_fare_finder_reachable() -> None:
    start = date.today() + timedelta(days=30)
    end = start + timedelta(days=3)
    response = httpx.get(
        RYANAIR_URL,
        params={
            "outboundDepartureDateFrom": start.isoformat(),
            "outboundDepartureDateTo": end.isoformat(),
            "inboundDepartureDateFrom": start.isoformat(),
            "inboundDepartureDateTo": end.isoformat(),
            "market": "en-ie",
            "adultPaxCount": 1,
            "currency": "EUR",
            "limit": 20,
            "departureAirportIataCode": "DUB",
        },
        timeout=30,
    )
    assert response.status_code == 200
    assert "fares" in response.json()


def test_aerlingus_sputnik_reachable() -> None:
    start = date.today() + timedelta(days=30)
    end = start + timedelta(days=7)
    legs = _post(["DUB"], ["LIS"], start, end, None)
    assert isinstance(legs, list)
