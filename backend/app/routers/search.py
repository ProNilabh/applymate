"""Component B endpoints: run aggregation across configured sources, report
per-source results honestly, and expose which sources are configured."""
from fastapi import APIRouter, Depends
from sqlmodel import Session

from ..db import get_session
from ..models import SearchQueryRecord
from ..schemas import SearchParams
from ..sources.base import get_registry, run_search

router = APIRouter(tags=["search"])

COVERAGE_NOTE = (
    '"Search all sites on the internet" is not achievable or legal. ApplyMate '
    "uses aggregator APIs (never scraping of LinkedIn or other ToS-protected "
    "sites); a handful of good aggregators cover the large majority of real "
    "postings. Indeed retired its public API, but Indeed listings surface via "
    "JSearch (Google for Jobs)."
)


@router.get("/sources/status")
def sources_status():
    out = []
    for adapter in get_registry():
        ok, why = adapter.availability()
        out.append({"name": adapter.name, "configured": ok, "how_to_enable": why, "note": adapter.note})
    return {"sources": out, "coverage_note": COVERAGE_NOTE}


@router.post("/search/run")
def search_run(params: SearchParams, session: Session = Depends(get_session)):
    result = run_search(session, params)
    record = SearchQueryRecord(params=params.model_dump(), source_report=result["sources"])
    session.add(record)
    session.commit()
    return {**result, "coverage_note": COVERAGE_NOTE}
