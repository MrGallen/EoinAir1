from datetime import date

from app.holidays import get_holiday, list_holidays, next_holiday


def test_easter_dates_are_corrected() -> None:
    holiday = get_holiday("2027-easter")
    assert holiday is not None
    assert holiday["start"] == "2027-03-20"
    assert holiday["end"] == "2027-04-04"


def test_christmas_ends_on_last_day_off() -> None:
    holiday = get_holiday("2026-christmas")
    assert holiday is not None
    assert holiday["end"] == "2027-01-05"
    assert holiday["reopen"] == "2027-01-06"


def test_ids_are_unique() -> None:
    ids = [holiday["id"] for holiday in list_holidays()]
    assert len(ids) == len(set(ids))


def test_next_holiday() -> None:
    holiday = next_holiday(date(2026, 11, 2))
    assert holiday is not None
    assert holiday["id"] == "2026-november-break"
