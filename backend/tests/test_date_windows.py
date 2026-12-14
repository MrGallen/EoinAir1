from datetime import date

import pytest

from app.date_windows import (
    calendar_days,
    date_pair_allowed,
    generate_date_pairs,
    nights,
    range_bounds,
    resolve_window,
)
from app.models import SearchRequest


def test_resolve_holiday_window() -> None:
    request = SearchRequest(holiday="2027-easter")
    assert resolve_window(request) == (date(2027, 3, 20), date(2027, 4, 4))


def test_custom_dates_win() -> None:
    request = SearchRequest(
        holiday="2027-easter",
        custom_start="2027-03-26",
        custom_end="2027-04-03",
    )
    assert resolve_window(request) == (date(2027, 3, 26), date(2027, 4, 3))


def test_calendar_days_and_nights_are_inclusive() -> None:
    departure = date(2027, 3, 26)
    returning = date(2027, 4, 3)
    assert calendar_days(departure, returning) == 9
    assert nights(departure, returning) == 8


def test_unknown_holiday_is_rejected() -> None:
    request = SearchRequest(holiday="not-a-holiday")
    with pytest.raises(ValueError, match="Unknown holiday"):
        resolve_window(request)


def test_partial_custom_dates_are_rejected() -> None:
    with pytest.raises(ValueError, match="supplied together"):
        SearchRequest(custom_start="2027-03-26")


def test_exact_mode_returns_only_the_selected_dates() -> None:
    request = SearchRequest(
        custom_start="2027-03-26",
        custom_end="2027-04-03",
        date_mode="exact",
    )
    assert generate_date_pairs(request, date(2027, 3, 26), date(2027, 4, 3)) == [
        (date(2027, 3, 26), date(2027, 4, 3))
    ]


def test_flexible_pairs_respect_weekdays_and_min_days() -> None:
    request = SearchRequest(
        custom_start="2027-03-26",
        custom_end="2027-04-04",
        outbound_days=["Fri"],
        return_days=["Sun"],
        min_days=5,
        max_days=10,
        date_mode="flexible",
    )
    assert generate_date_pairs(request, date(2027, 3, 26), date(2027, 4, 4)) == [
        (date(2027, 3, 26), date(2027, 4, 4))
    ]


def test_date_pair_allowed_is_locale_independent() -> None:
    request = SearchRequest(
        custom_start="2027-03-26",
        custom_end="2027-04-04",
        outbound_days=["Fri"],
        return_days=["Sun"],
        min_days=5,
        max_days=14,
        date_mode="flexible",
    )
    start = date(2027, 3, 26)
    end = date(2027, 4, 4)
    assert date_pair_allowed(start, end, request, start, end)
    assert not date_pair_allowed(date(2027, 3, 27), end, request, start, end)


def test_exact_date_pair_allowed_only_matches_exact_dates() -> None:
    request = SearchRequest(
        custom_start="2027-03-26",
        custom_end="2027-04-03",
        date_mode="exact",
    )
    start = date(2027, 3, 26)
    end = date(2027, 4, 3)
    assert date_pair_allowed(start, end, request, start, end)
    assert not date_pair_allowed(date(2027, 3, 27), end, request, start, end)


def test_range_pairs_cross_each_outbound_and_return_date() -> None:
    request = SearchRequest(
        holiday="2027-easter",
        date_mode="range",
        range_outbound_start="2027-03-20",
        range_outbound_end="2027-03-22",
        range_return_start="2027-03-26",
        range_return_end="2027-03-28",
    )
    start, end = resolve_window(request)
    pairs = generate_date_pairs(request, start, end)
    assert len(pairs) == 9
    assert (date(2027, 3, 20), date(2027, 3, 26)) in pairs
    assert (date(2027, 3, 22), date(2027, 3, 28)) in pairs
    assert all(returning > departure for departure, returning in pairs)


def test_range_skips_return_dates_on_or_before_departure() -> None:
    request = SearchRequest(
        custom_start="2027-03-20",
        custom_end="2027-03-28",
        date_mode="range",
        range_outbound_start="2027-03-20",
        range_outbound_end="2027-03-22",
        range_return_start="2027-03-21",
        range_return_end="2027-03-23",
    )
    pairs = generate_date_pairs(
        request, date(2027, 3, 20), date(2027, 3, 28)
    )
    assert pairs == [
        (date(2027, 3, 20), date(2027, 3, 21)),
        (date(2027, 3, 20), date(2027, 3, 22)),
        (date(2027, 3, 20), date(2027, 3, 23)),
        (date(2027, 3, 21), date(2027, 3, 22)),
        (date(2027, 3, 21), date(2027, 3, 23)),
        (date(2027, 3, 22), date(2027, 3, 23)),
    ]


def test_range_dates_must_be_inside_window() -> None:
    request = SearchRequest(
        holiday="2027-easter",
        date_mode="range",
        range_outbound_start="2027-03-19",
        range_outbound_end="2027-03-22",
        range_return_start="2027-03-26",
        range_return_end="2027-03-28",
    )
    with pytest.raises(ValueError, match="inside the holiday window"):
        resolve_window(request)


def test_range_date_pair_allowed_only_matches_ranges() -> None:
    request = SearchRequest(
        holiday="2027-easter",
        date_mode="range",
        range_outbound_start="2027-03-20",
        range_outbound_end="2027-03-22",
        range_return_start="2027-03-26",
        range_return_end="2027-03-28",
    )
    start, end = resolve_window(request)
    assert date_pair_allowed(
        date(2027, 3, 21), date(2027, 3, 27), request, start, end
    )
    assert not date_pair_allowed(
        date(2027, 3, 23), date(2027, 3, 27), request, start, end
    )


def test_range_mode_requires_all_four_dates() -> None:
    with pytest.raises(ValueError, match="Range mode needs"):
        SearchRequest(
            holiday="2027-easter",
            date_mode="range",
            range_outbound_start="2027-03-20",
        )


def test_multiple_date_windows_generate_a_union() -> None:
    request = SearchRequest(
        holiday="2027-easter",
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
    start, end = resolve_window(request)
    assert generate_date_pairs(request, start, end) == [
        (date(2027, 3, 20), date(2027, 3, 26)),
        (date(2027, 3, 27), date(2027, 4, 3)),
    ]


def test_date_pair_allowed_accepts_any_window_but_not_gaps() -> None:
    request = SearchRequest(
        holiday="2027-easter",
        date_mode="range",
        date_windows=[
            {
                "outbound_start": "2027-03-20",
                "outbound_end": "2027-03-21",
                "return_start": "2027-03-26",
                "return_end": "2027-03-27",
            },
            {
                "outbound_start": "2027-03-27",
                "outbound_end": "2027-03-28",
                "return_start": "2027-04-02",
                "return_end": "2027-04-03",
            },
        ],
    )
    start, end = resolve_window(request)
    assert date_pair_allowed(
        date(2027, 3, 20), date(2027, 3, 26), request, start, end
    )
    assert date_pair_allowed(
        date(2027, 3, 28), date(2027, 4, 3), request, start, end
    )
    assert not date_pair_allowed(
        date(2027, 3, 24), date(2027, 4, 1), request, start, end
    )


def test_range_bounds_returns_envelope_for_multiple_windows() -> None:
    request = SearchRequest(
        holiday="2027-easter",
        date_mode="range",
        date_windows=[
            {
                "outbound_start": "2027-03-20",
                "outbound_end": "2027-03-21",
                "return_start": "2027-03-26",
                "return_end": "2027-03-27",
            },
            {
                "outbound_start": "2027-03-27",
                "outbound_end": "2027-03-28",
                "return_start": "2027-04-02",
                "return_end": "2027-04-03",
            },
        ],
    )
    assert range_bounds(request) == (
        date(2027, 3, 20),
        date(2027, 3, 28),
        date(2027, 3, 26),
        date(2027, 4, 3),
    )


def test_multiple_windows_must_stay_inside_holiday() -> None:
    request = SearchRequest(
        holiday="2027-easter",
        date_mode="range",
        date_windows=[
            {
                "outbound_start": "2027-03-20",
                "outbound_end": "2027-03-21",
                "return_start": "2027-03-26",
                "return_end": "2027-03-27",
            },
            {
                "outbound_start": "2027-04-10",
                "outbound_end": "2027-04-11",
                "return_start": "2027-04-20",
                "return_end": "2027-04-21",
            },
        ],
    )
    with pytest.raises(ValueError, match="inside the holiday window"):
        resolve_window(request)
