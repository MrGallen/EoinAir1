"""Date-window helpers shared by providers and filters."""

from datetime import date, timedelta

from .holidays import get_holiday
from .models import DAY_NAMES, SearchRequest


def parse_iso_date(value: str) -> date:
    return date.fromisoformat(value)


def weekday_name(value: date) -> str:
    """Locale-independent weekday label (``Mon``..``Sun``)."""
    return DAY_NAMES[value.weekday()]


def resolve_window(request: SearchRequest) -> tuple[date, date]:
    if request.custom_start and request.custom_end:
        start = parse_iso_date(request.custom_start)
        end = parse_iso_date(request.custom_end)
    elif request.holiday:
        holiday = get_holiday(request.holiday)
        if holiday is None:
            raise ValueError(f"Unknown holiday: {request.holiday}")
        start = parse_iso_date(holiday["start"])
        end = parse_iso_date(holiday["end"])
    else:
        raise ValueError("Select a holiday or supply both custom dates")

    if end < start:
        raise ValueError("The return date cannot be before the departure date")

    if request.date_mode == "range":
        for out_start, out_end, ret_start, ret_end in date_windows_for_request(
            request
        ):
            if not (
                within_window(out_start, start, end)
                and within_window(out_end, start, end)
                and within_window(ret_start, start, end)
                and within_window(ret_end, start, end)
            ):
                raise ValueError("Range dates must be inside the holiday window")

    return start, end


def date_windows_for_request(
    request: SearchRequest,
) -> list[tuple[date, date, date, date]]:
    if request.date_windows:
        return [
            (
                parse_iso_date(window.outbound_start),
                parse_iso_date(window.outbound_end),
                parse_iso_date(window.return_start),
                parse_iso_date(window.return_end),
            )
            for window in request.date_windows
        ]
    return [range_bounds(request)]


def range_bounds(request: SearchRequest) -> tuple[date, date, date, date]:
    if request.date_windows:
        windows = [
            (
                parse_iso_date(window.outbound_start),
                parse_iso_date(window.outbound_end),
                parse_iso_date(window.return_start),
                parse_iso_date(window.return_end),
            )
            for window in request.date_windows
        ]
        return (
            min(window[0] for window in windows),
            max(window[1] for window in windows),
            min(window[2] for window in windows),
            max(window[3] for window in windows),
        )
    assert request.range_outbound_start is not None
    assert request.range_outbound_end is not None
    assert request.range_return_start is not None
    assert request.range_return_end is not None
    return (
        parse_iso_date(request.range_outbound_start),
        parse_iso_date(request.range_outbound_end),
        parse_iso_date(request.range_return_start),
        parse_iso_date(request.range_return_end),
    )


def calendar_days(departure: date, returning: date) -> int:
    return (returning - departure).days + 1


def nights(departure: date, returning: date) -> int:
    return (returning - departure).days


def within_window(value: date, start: date, end: date) -> bool:
    return start <= value <= end


def generate_date_pairs(
    request: SearchRequest,
    start: date,
    end: date,
) -> list[tuple[date, date]]:
    """Return the outbound/return date pairs a search should try.

    ``exact`` mode searches only the two dates shown in the UI. ``range``
    mode searches every outbound date against every return date in each
    requested date window. ``flexible`` mode enumerates every allowed
    outbound/return weekday combination inside the holiday window, respecting
    the minimum/maximum trip length.
    """
    if request.date_mode == "exact":
        return [(start, end)]

    if request.date_mode == "range":
        pairs: list[tuple[date, date]] = []
        seen: set[tuple[date, date]] = set()
        for out_start, out_end, ret_start, ret_end in date_windows_for_request(
            request
        ):
            outbound = out_start
            while outbound <= out_end:
                returning = ret_start
                while returning <= ret_end:
                    pair = (outbound, returning)
                    if returning > outbound and pair not in seen:
                        seen.add(pair)
                        pairs.append(pair)
                    returning += timedelta(days=1)
                outbound += timedelta(days=1)
        return pairs

    max_days = request.max_days if request.max_days is not None else 60
    pairs: list[tuple[date, date]] = []
    outbound = start
    while outbound <= end:
        if weekday_name(outbound) in request.outbound_days:
            last_return = min(end, outbound + timedelta(days=max_days - 1))
            returning = outbound + timedelta(days=1)
            while returning <= last_return:
                if weekday_name(returning) in request.return_days:
                    days = calendar_days(outbound, returning)
                    if days >= request.min_days:
                        pairs.append((outbound, returning))
                returning += timedelta(days=1)
        outbound += timedelta(days=1)
    return pairs


def date_pair_allowed(
    departure: date,
    returning: date,
    request: SearchRequest,
    start: date,
    end: date,
) -> bool:
    """Whether a provider result matches the requested dates and filters."""
    if returning <= departure:
        return False
    if departure < start or departure > end or returning > end:
        return False

    if request.date_mode == "exact":
        return departure == start and returning == end

    if request.date_mode == "range":
        return any(
            out_start <= departure <= out_end
            and ret_start <= returning <= ret_end
            for out_start, out_end, ret_start, ret_end in date_windows_for_request(
                request
            )
        )

    if weekday_name(departure) not in request.outbound_days:
        return False
    if weekday_name(returning) not in request.return_days:
        return False

    days = calendar_days(departure, returning)
    if days < request.min_days:
        return False
    if request.max_days is not None and days > request.max_days:
        return False
    return True
