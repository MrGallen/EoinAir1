import hashlib
import json
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

import threading
import uuid
from fastapi import APIRouter, HTTPException

from ..config import (
    CACHE_MAX_ENTRIES,
    CACHE_TTL_MINUTES,
    EMPTY_CACHE_TTL_MINUTES,
    aerlingus_configured,
    duffel_configured,
    easyjet_configured,
    serpapi_configured,
)
from ..date_windows import resolve_window
from ..destination_targets import destination_options, validate_destination_targets
from ..filters import finalize_results
from ..holidays import list_holidays
from ..models import (
    DEFAULT_ORIGINS,
    DEFAULT_REGIONS,
    REGION_LABELS,
    FlightResult,
    SearchRequest,
    SearchResponse,
)
from ..providers.aerlingus_provider import search_with_aerlingus
from ..providers.duffel_provider import search_with_duffel
from ..providers.easyjet_provider import search_with_easyjet
from ..providers.fast_flights_provider import search_with_fast_flights
from ..providers.google_flights_provider import search_with_google_flights
from ..providers.ryanair_provider import search_with_ryanair
from ..providers.serpapi_provider import search_with_serpapi
from ..recommendations import build_recommendations
from ..providers.swoop_provider import search_with_swoop

router = APIRouter()

_CACHE: OrderedDict[str, tuple[datetime, SearchResponse]] = OrderedDict()
CACHE_TTL = timedelta(minutes=CACHE_TTL_MINUTES)
EMPTY_CACHE_TTL = timedelta(minutes=EMPTY_CACHE_TTL_MINUTES)

_JOBS: dict[str, dict[str, object]] = {}
_JOB_LOCK = threading.Lock()
_JOB_TTL = timedelta(minutes=30)

ORIGIN_LABELS = {
    "DUB": "Dublin",
    "NOC": "Knock",
    "BFS": "Belfast International",
    "BHD": "Belfast City",
    "LDY": "Derry",
    "SNN": "Shannon",
}


def _cache_key(request: SearchRequest) -> str:
    payload = {
        "request": request.model_dump(),
        "serpapi_configured": serpapi_configured(),
        "duffel_configured": duffel_configured(),
        "easyjet_configured": easyjet_configured(),
        "aerlingus_configured": aerlingus_configured(),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


ProviderCall = Callable[[SearchRequest], tuple[list[FlightResult], Optional[str]]]


def _run_provider(
    provider: str,
    request: SearchRequest,
) -> tuple[list[FlightResult], Optional[str]]:
    if provider == "swoop":
        return search_with_swoop(request)
    if provider == "google_flights":
        return search_with_google_flights(request)
    if provider == "fast_flights":
        return search_with_fast_flights(request)
    if provider == "ryanair":
        return search_with_ryanair(request)
    if provider == "easyjet":
        return search_with_easyjet(request)
    if provider == "aerlingus":
        return search_with_aerlingus(request)
    if provider == "serpapi":
        return search_with_serpapi(request)
    if provider == "duffel":
        return search_with_duffel(request)
    raise ValueError(f"Unknown provider: {provider}")


def _search_auto(
    request: SearchRequest,
) -> tuple[
    list[FlightResult],
    Optional[str],
    Optional[str],
    list[str],
    list[dict],
]:
    """Run every available source and merge their results."""
    providers: list[tuple[str, ProviderCall]] = []
    notices_by_provider: dict[str, str] = {}

    if request.date_mode == "range":
        if request.return_time_from or request.return_time_to:
            notices_by_provider["google_flights"] = (
                "Google Flights was skipped in date-range mode because it "
                "does not expose return departure times."
            )
            notices_by_provider["fast_flights"] = (
                "fast-flights was skipped in date-range mode with a return-time "
                "filter because it only supports exact date pairs."
            )
        else:
            providers.append(("google_flights", search_with_google_flights))
            notices_by_provider["google_flights"] = (
                "Google Flights sampled several date pairs across the range."
            )
    elif request.return_time_from or request.return_time_to:
        providers.append(("fast_flights", search_with_fast_flights))
        notices_by_provider["google_flights"] = (
            "Google Flights (swoop) was skipped because it does not expose "
            "return departure times."
        )
    else:
        providers.append(("google_flights", search_with_google_flights))

    providers.append(("ryanair", search_with_ryanair))

    if easyjet_configured():
        providers.append(("easyjet", search_with_easyjet))

    if aerlingus_configured():
        if request.has_time_filter():
            notices_by_provider["aerlingus"] = (
                "Aer Lingus was skipped because its Sputnik fares do not "
                "include departure times."
            )
        elif request.indirect and not request.direct:
            notices_by_provider["aerlingus"] = (
                "Aer Lingus was skipped because its Sputnik fares do not "
                "include stop counts."
            )
        else:
            providers.append(("aerlingus", search_with_aerlingus))

    if serpapi_configured():
        if request.has_time_filter():
            notices_by_provider["serpapi"] = (
                "SerpApi was skipped because its deals feed does not include "
                "departure times."
            )
        else:
            providers.append(("serpapi", search_with_serpapi))

    if duffel_configured():
        providers.append(("duffel", search_with_duffel))

    provider_order = [name for name, _ in providers]
    for name in notices_by_provider:
        if name not in provider_order:
            provider_order.append(name)
    results: list[FlightResult] = []
    sources: set[str] = set()
    tried: set[str] = set()
    stats: list[dict] = []
    empty_providers: list[str] = []

    def call(provider: str, function: ProviderCall):
        started = time.perf_counter()
        try:
            provider_results, message = function(request)
        except Exception as exc:  # pragma: no cover - defensive
            provider_results, message = [], f"{provider} search failed: {exc}"
        return provider, provider_results, message, time.perf_counter() - started

    with ThreadPoolExecutor(max_workers=max(1, len(providers))) as pool:
        futures = {
            pool.submit(call, provider, function): provider
            for provider, function in providers
        }
        for future in as_completed(futures):
            provider, provider_results, message, elapsed = future.result()
            tried.add(provider)
            if provider_results:
                results.extend(provider_results)
                sources.add(provider)
            elif not message:
                empty_providers.append(provider)
            if message:
                notices_by_provider[provider] = message
            stats.append(
                {
                    "provider": provider,
                    "results": len(provider_results),
                    "seconds": round(elapsed, 2),
                    "message": message,
                }
            )

    if not results:
        for provider in empty_providers:
            notices_by_provider.setdefault(
                provider, f"{provider} returned no results."
            )

    ordered_tried = [name for name in provider_order if name in tried]
    ordered_sources = [name for name in provider_order if name in sources]
    ordered_stats = sorted(
        stats,
        key=lambda item: provider_order.index(item["provider"])
        if item["provider"] in provider_order
        else len(provider_order),
    )
    ordered_notices = [
        notices_by_provider[name]
        for name in provider_order
        if name in notices_by_provider
    ]
    source = " + ".join(ordered_sources) or None
    notice = " ".join(dict.fromkeys(ordered_notices)) or None
    return results, source, notice, ordered_tried, ordered_stats


@router.get("/config")
def config():
    return {
        "origins": [
            {"code": code, "label": ORIGIN_LABELS.get(code, code)}
            for code in ORIGIN_LABELS
        ],
        "default_origins": DEFAULT_ORIGINS,
        "regions": [
            {"id": region_id, "label": label}
            for region_id, label in REGION_LABELS.items()
        ],
        "default_regions": DEFAULT_REGIONS,
        "destination_modes": [
            {"id": "regions", "label": "Regions"},
            {"id": "countries", "label": "Countries"},
            {"id": "cities", "label": "Cities"},
            {"id": "airports", "label": "Airports"},
            {"id": "anywhere", "label": "Anywhere"},
        ],
        "destination_options": destination_options(),
        "providers": {
            "auto": True,
            "google_flights": True,
            "fast_flights": True,
            "swoop": True,
            "ryanair": True,
            "easyjet": True,
            "aerlingus": aerlingus_configured(),
            "serpapi": serpapi_configured(),
            "duffel": duffel_configured(),
        },
    }


@router.get("/holidays")
def holidays():
    return {"holidays": list_holidays()}


def _cleanup_jobs() -> None:
    now = datetime.now(timezone.utc)
    with _JOB_LOCK:
        stale = [
            job_id
            for job_id, job in _JOBS.items()
            if now - job["created_at"] > _JOB_TTL
        ]
        for job_id in stale:
            _JOBS.pop(job_id, None)


def _run_search_job(job_id: str, request: SearchRequest) -> None:
    try:
        response = search(request)
    except Exception as exc:  # pragma: no cover - defensive
        with _JOB_LOCK:
            if job_id in _JOBS:
                _JOBS[job_id]["status"] = "failed"
                _JOBS[job_id]["error"] = str(exc)
        return
    with _JOB_LOCK:
        if job_id in _JOBS:
            _JOBS[job_id]["status"] = "completed"
            _JOBS[job_id]["response"] = response


@router.post("/search", status_code=202)
def start_search(request: SearchRequest):
    try:
        resolve_window(request)
        validate_destination_targets(request)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    _cleanup_jobs()
    job_id = uuid.uuid4().hex
    with _JOB_LOCK:
        _JOBS[job_id] = {
            "status": "running",
            "created_at": datetime.now(timezone.utc),
            "response": None,
            "error": None,
        }
    threading.Thread(
        target=_run_search_job,
        args=(job_id, request),
        daemon=True,
    ).start()
    return {"job_id": job_id, "status": "running"}


@router.get("/search/{job_id}")
def get_search(job_id: str):
    with _JOB_LOCK:
        job = _JOBS.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Unknown search job")
    status = job["status"]
    if status == "running":
        return {"job_id": job_id, "status": "running"}
    if status == "failed":
        return {"job_id": job_id, "status": "failed", "error": job["error"]}
    return {"job_id": job_id, "status": "completed", "response": job["response"]}


def search(request: SearchRequest):
    try:
        start, end = resolve_window(request)
        validate_destination_targets(request)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    key = _cache_key(request)
    now = datetime.now(timezone.utc)
    cached = _CACHE.pop(key, None)
    if cached is not None:
        cached_at, cached_response = cached
        ttl = CACHE_TTL if cached_response.results else EMPTY_CACHE_TTL
        if now - cached_at < ttl:
            _CACHE[key] = cached
            return cached_response.model_copy(update={"cached": True})

    if request.provider == "auto":
        results, source, notice, tried, provider_stats = _search_auto(request)
        message = None
    else:
        tried = [request.provider]
        started = time.perf_counter()
        results, message = _run_provider(request.provider, request)
        provider_stats = [
            {
                "provider": request.provider,
                "results": len(results),
                "seconds": round(time.perf_counter() - started, 2),
                "message": message,
            }
        ]
        source = request.provider if results else None
        notice = message

    results = finalize_results(results, request, start, end)
    recommendations, recommendations_total, recommendations_currency = (
        build_recommendations(results)
    )

    if not results:
        base = message or notice or "No flights matched these filters."
        message = (
            f"{base} Try widening the dates, budget, or direct/indirect filters."
        )
        notice = None
    elif notice:
        message = None
    else:
        message = None

    response = SearchResponse(
        results=results,
        total=len(results),
        recommendations=recommendations,
        recommendations_total=recommendations_total,
        recommendations_currency=recommendations_currency,
        message=message,
        source=source,
        notice=notice if results else None,
        providers_tried=tried,
        provider_stats=provider_stats,
    )
    _CACHE[key] = (now, response)
    while len(_CACHE) > CACHE_MAX_ENTRIES:
        _CACHE.popitem(last=False)
    return response
