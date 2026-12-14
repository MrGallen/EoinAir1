"""Pick the best separate round trip for each destination."""

from typing import Optional

from .config import RECOMMENDATION_LIMIT
from .models import FlightResult


def _score(result: FlightResult) -> tuple:
    return (
        result.price,
        result.stops if result.stops is not None else 99,
        result.duration_minutes
        if result.duration_minutes is not None
        else 10**9,
        result.departure_date,
        result.return_date or "",
    )


def build_recommendations(
    results: list[FlightResult],
    limit: Optional[int] = None,
) -> tuple[list[FlightResult], Optional[float], Optional[str]]:
    """Return the cheapest sensible round trip for each destination.

    Recommendations are separate round trips. Each one departs from, and
    returns to, the same selected origin airport. If several selected origins
    serve the same destination, the cheapest origin wins.
    """
    by_destination: dict[str, FlightResult] = {}
    for result in results:
        key = result.destination.upper()
        current = by_destination.get(key)
        if current is None or _score(result) < _score(current):
            by_destination[key] = result

    ordered = sorted(by_destination.values(), key=_score)
    cap = RECOMMENDATION_LIMIT if limit is None else max(0, limit)
    recommended = ordered[:cap]
    if not recommended:
        return [], None, None
    total = round(sum(result.price for result in recommended), 2)
    currency = next(
        (result.currency for result in recommended if result.currency),
        None,
    )
    return recommended, total, currency
