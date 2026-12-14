"""Shared task planning for route-based providers."""

from dataclasses import dataclass
from datetime import date
from typing import Optional

from .models import SearchRequest
from .route_universe import RoutePlan, plan_candidate_route_pairs


@dataclass(frozen=True)
class TaskPlan:
    tasks: list[tuple[str, str, date, date]]
    route_count: int
    total_route_pairs: int
    route_limit: int
    routes_truncated: bool
    date_pair_count: int
    total_tasks: int

    @property
    def truncated(self) -> bool:
        return len(self.tasks) < self.total_tasks


def plan_search_tasks(
    request: SearchRequest,
    date_pairs: list[tuple[date, date]],
    max_requests: int,
) -> TaskPlan:
    if not date_pairs:
        return TaskPlan([], 0, 0, 0, False, 0, 0)

    routes = plan_candidate_route_pairs(request)
    tasks: list[tuple[str, str, date, date]] = []
    for pair_offset in range(len(date_pairs)):
        for index, (origin, destination) in enumerate(routes.pairs):
            departure, returning = date_pairs[
                (index + pair_offset) % len(date_pairs)
            ]
            if len(tasks) >= max_requests:
                return _task_plan(routes, date_pairs, tasks)
            tasks.append((origin, destination, departure, returning))
    return _task_plan(routes, date_pairs, tasks)


def _task_plan(
    routes: RoutePlan,
    date_pairs: list[tuple[date, date]],
    tasks: list[tuple[str, str, date, date]],
) -> TaskPlan:
    return TaskPlan(
        tasks=tasks,
        route_count=len(routes.pairs),
        total_route_pairs=routes.total_pairs,
        route_limit=routes.limit,
        routes_truncated=routes.truncated,
        date_pair_count=len(date_pairs),
        total_tasks=len(routes.pairs) * len(date_pairs),
    )


def build_search_tasks(
    request: SearchRequest,
    date_pairs: list[tuple[date, date]],
    max_requests: int,
) -> list[tuple[str, str, date, date]]:
    return plan_search_tasks(request, date_pairs, max_requests).tasks


def coverage_notice(plan: TaskPlan, provider_name: str) -> Optional[str]:
    parts: list[str] = []
    if plan.routes_truncated:
        parts.append(
            "Route coverage was capped at "
            f"{plan.route_count} of {plan.total_route_pairs} matching route options."
        )
    if plan.truncated:
        parts.append(
            f"{provider_name} checked {len(plan.tasks)} of "
            f"{plan.total_tasks} route/date combinations because of its "
            "request limit."
        )
    return " ".join(parts) or None
