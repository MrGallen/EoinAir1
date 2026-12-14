from datetime import date

from app.filters import dedupe_results, finalize_results
from app.models import FlightResult, SearchRequest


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
        "stops": 0,
        "airlines": ["TP"],
        "airline_names": ["TAP"],
        "source": "test",
    }
    payload.update(overrides)
    return FlightResult(**payload)


def test_direct_filter() -> None:
    request = _request()
    departure = date(2027, 3, 20)
    end = date(2027, 4, 4)
    assert len(finalize_results([_result()], request, departure, end)) == 1
    assert finalize_results([_result(stops=1)], request, departure, end) == []


def test_indirect_only_filter() -> None:
    request = _request(direct=False, indirect=True)
    departure = date(2027, 3, 20)
    end = date(2027, 4, 4)
    assert finalize_results([_result()], request, departure, end) == []
    assert len(finalize_results([_result(stops=1)], request, departure, end)) == 1


def test_uk_ireland_is_always_excluded() -> None:
    request = _request(destination_regions=["all_except_uk_ie"])
    departure = date(2027, 3, 20)
    end = date(2027, 4, 4)
    result = _result(destination="LHR", destination_country="United Kingdom")
    assert finalize_results([result], request, departure, end) == []


def test_region_filter() -> None:
    request = _request(destination_regions=["north_america"])
    departure = date(2027, 3, 20)
    end = date(2027, 4, 4)
    assert finalize_results([_result()], request, departure, end) == []


def test_min_days_uses_calendar_days() -> None:
    request = _request(min_days=10, max_days=14)
    departure = date(2027, 3, 20)
    end = date(2027, 4, 4)
    assert finalize_results([_result()], request, departure, end) == []


def test_time_filter_excludes_unknown_times() -> None:
    request = _request(
        outbound_time_from="08:00",
        outbound_time_to="12:00",
        return_time_from="08:00",
        return_time_to="12:00",
    )
    departure = date(2027, 3, 20)
    end = date(2027, 4, 4)
    unknown = _result()
    matching = _result(departure_time="09:30", return_time="10:15")
    assert finalize_results([unknown], request, departure, end) == []
    assert len(finalize_results([matching], request, departure, end)) == 1


def test_dedupe_keeps_one_copy() -> None:
    result = _result()
    assert len(dedupe_results([result, _result()])) == 1


def test_dedupe_merges_itineraries_and_keeps_cheapest() -> None:
    richer = _result(
        price=120.0,
        departure_time="07:10",
        return_time="18:30",
        duration_minutes=250,
        currency="EUR",
        booking_url="https://example.com/google",
        source="google_flights",
    )
    cheaper = _result(
        price=80.0,
        departure_time="07:10",
        return_time="18:30",
        destination_city="",
        destination_country="",
        region=None,
        duration_minutes=None,
        currency=None,
        booking_url=None,
        source="ryanair",
    )

    results = dedupe_results([richer, cheaper])

    assert len(results) == 1
    result = results[0]
    assert result.price == 80.0
    assert result.destination_city == "Lisbon"
    assert result.destination_country == "Portugal"
    assert result.region == "europe"
    assert result.duration_minutes == 250
    assert result.currency == "EUR"
    assert result.booking_url == "https://example.com/google"
    assert result.source == "google_flights + ryanair"


def test_dedupe_keeps_different_departure_times() -> None:
    morning = _result(departure_time="07:10", return_time="18:30", price=80.0)
    evening = _result(departure_time="19:10", return_time="21:30", price=90.0)

    results = dedupe_results([morning, evening])

    assert len(results) == 2


def test_dedupe_merges_unknown_time_rows() -> None:
    first = _result(price=90.0, source="serpapi")
    second = _result(price=75.0, source="ryanair")

    results = dedupe_results([first, second])

    assert len(results) == 1
    assert results[0].price == 75.0
    assert results[0].source == "ryanair + serpapi"


def test_explicit_country_filters_results() -> None:
    request = _request(
        destination_mode="countries", destinations=["Japan"]
    )
    departure = date(2027, 3, 20)
    end = date(2027, 4, 4)
    tokyo = _result(
        destination="NRT",
        destination_city="Tokyo",
        destination_country="Japan",
        region="asia_pacific",
    )
    lisbon = _result()
    assert finalize_results([tokyo, lisbon], request, departure, end) == [tokyo]


def test_explicit_uk_airport_is_allowed() -> None:
    request = _request(
        destination_mode="airports",
        destinations=["LHR"],
        destination_regions=["all_except_uk_ie"],
    )
    departure = date(2027, 3, 20)
    end = date(2027, 4, 4)
    london = _result(
        destination="LHR",
        destination_city="London",
        destination_country="United Kingdom",
        region="united_kingdom",
    )
    assert finalize_results([london], request, departure, end) == [london]
