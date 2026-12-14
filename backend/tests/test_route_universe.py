from datetime import date

from app import search_tasks
from app.models import SearchRequest
from app.search_tasks import TaskPlan, coverage_notice
from app.route_universe import (
    RoutePlan,
    _routes_for_origin,
    candidate_route_pairs,
    load_static_routes,
    plan_candidate_route_pairs,
)


def _request(**overrides) -> SearchRequest:
    payload = {
        "holiday": "2027-easter",
        "origins": ["DUB"],
        "destination_regions": ["europe"],
        "min_days": 5,
        "max_days": 14,
    }
    payload.update(overrides)
    return SearchRequest(**payload)


def test_static_routes_include_croatia_and_norway() -> None:
    routes = load_static_routes()
    assert "DUB" in routes
    assert "DBV" in routes["DUB"]
    assert "OSL" in routes["DUB"]
    assert "NOC" in routes


def test_route_discovery_merges_all_route_sources(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.route_universe.load_static_routes",
        lambda: {"DUB": ("OLD",)},
    )
    monkeypatch.setattr(
        "app.route_universe.airline_routes_for_origin",
        lambda origin: ("TOS",),
    )
    monkeypatch.setattr(
        "app.route_universe.official_routes_for_origin",
        lambda origin: ("ACE",),
    )
    monkeypatch.setattr(
        "app.route_universe.serpapi_routes_for_origin",
        lambda origin: ("LAS",),
    )
    monkeypatch.setattr(
        "app.route_universe._ryanair_routes",
        lambda origin: ("BGY",),
    )

    origin, routes = _routes_for_origin("DUB")

    assert origin == "DUB"
    assert routes == {"OLD", "TOS", "ACE", "LAS", "BGY"}


def test_route_pairs_filter_by_region_and_uk_ie(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.route_universe.discover_routes",
        lambda origins: {"DUB": {"DBV", "OSL", "LHR", "JFK"}},
    )
    pairs = candidate_route_pairs(_request())
    assert ("DUB", "DBV") in pairs
    assert ("DUB", "OSL") in pairs
    assert ("DUB", "LHR") not in pairs
    assert ("DUB", "JFK") not in pairs


def test_all_routes_tasks_use_real_origin_pairs(monkeypatch) -> None:
    monkeypatch.setattr(
        search_tasks,
        "plan_candidate_route_pairs",
        lambda request: RoutePlan(
            (("DUB", "DBV"), ("NOC", "OSL")),
            total_pairs=2,
            limit=2,
            truncated=False,
        ),
    )
    pairs = [(date(2027, 3, 26), date(2027, 4, 3))]
    tasks = search_tasks.build_search_tasks(
        _request(search_depth="max"),
        pairs,
        10,
    )
    assert tasks == [
        ("DUB", "DBV", pairs[0][0], pairs[0][1]),
        ("NOC", "OSL", pairs[0][0], pairs[0][1]),
    ]


def test_fast_tasks_use_real_origin_pairs(monkeypatch) -> None:
    monkeypatch.setattr(
        search_tasks,
        "plan_candidate_route_pairs",
        lambda request: RoutePlan(
            (("DUB", "DBV"), ("NOC", "OSL")),
            total_pairs=2,
            limit=2,
            truncated=False,
        ),
    )
    pairs = [(date(2027, 3, 26), date(2027, 4, 3))]
    tasks = search_tasks.build_search_tasks(
        _request(origins=["DUB", "NOC"], search_depth="fast"),
        pairs,
        10,
    )
    assert tasks == [
        ("DUB", "DBV", pairs[0][0], pairs[0][1]),
        ("NOC", "OSL", pairs[0][0], pairs[0][1]),
    ]


def test_indirect_search_adds_long_haul_fallback(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.route_universe.discover_routes",
        lambda origins: {"DUB": {"DBV"}},
    )

    direct = plan_candidate_route_pairs(
        _request(
            destination_regions=["asia_pacific"],
            direct=True,
            indirect=False,
        )
    )
    indirect = plan_candidate_route_pairs(
        _request(
            destination_regions=["asia_pacific"],
            direct=False,
            indirect=True,
        )
    )

    assert ("DUB", "SIN") not in direct.pairs
    assert ("DUB", "SIN") in indirect.pairs
    assert ("DUB", "NRT") in indirect.pairs


def test_fast_route_plan_caps_each_origin(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.route_universe.discover_routes",
        lambda origins: {
            origin: {f"{origin}{index:02d}" for index in range(20)}
            for origin in origins
        },
    )
    monkeypatch.setattr(
        "app.route_universe._destination_meta",
        lambda code, metadata: {
            "code": code,
            "city": code,
            "country": "Spain",
            "region": "europe",
            "priority": 1,
        },
    )

    plan = plan_candidate_route_pairs(
        _request(origins=["NOC", "DUB"], search_depth="fast")
    )

    assert len(plan.pairs) == 36
    assert sum(origin == "DUB" for origin, _ in plan.pairs) == 18
    assert sum(origin == "NOC" for origin, _ in plan.pairs) == 18
    assert plan.total_pairs == 40
    assert plan.limit == 36
    assert plan.truncated is True


def test_coverage_notice_reports_route_and_request_caps() -> None:
    pairs = [(date(2027, 3, 26), date(2027, 4, 3))]
    plan = TaskPlan(
        tasks=[("DUB", "DBV", pairs[0][0], pairs[0][1])] * 3,
        route_count=18,
        total_route_pairs=40,
        route_limit=36,
        routes_truncated=True,
        date_pair_count=6,
        total_tasks=108,
    )
    notice = coverage_notice(plan, "Google Flights")
    assert "18 of 40 matching route options" in notice
    assert "3 of 108 route/date combinations" in notice


def test_explicit_country_filters_route_pairs(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.route_universe.discover_routes",
        lambda origins: {"DUB": {"NRT", "HND", "LIS"}},
    )
    plan = plan_candidate_route_pairs(
        _request(destination_mode="countries", destinations=["Japan"])
    )
    assert {destination for _, destination in plan.pairs} == {"NRT", "HND"}


def test_explicit_country_indirect_fallback_uses_target_airports(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.route_universe.discover_routes",
        lambda origins: {"DUB": set()},
    )
    plan = plan_candidate_route_pairs(
        _request(
            destination_mode="countries",
            destinations=["Japan"],
            direct=False,
            indirect=True,
        )
    )
    assert ("DUB", "NRT") in plan.pairs
    assert ("DUB", "HND") in plan.pairs
    assert all(destination not in {"LIS", "LHR"} for _, destination in plan.pairs)
