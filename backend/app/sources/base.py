"""Component B (spec §5): aggregator-API adapters only. We do NOT scrape
LinkedIn or any site whose ToS forbids automated access (non-negotiable #2).
"Search all sites on the internet" is not achievable or legal; several good
aggregators cover the large majority of real postings — and the UI says so.

Each adapter: takes SearchParams, calls its API, returns NormalizedJob list.
availability() reports honestly whether the source is configured, so the app
tells the user exactly which sources ran and how many results each returned.
"""
import logging
from abc import ABC, abstractmethod

from sqlmodel import Session, select

from ..llm.cover_letter import infer_requires_cover_letter
from ..models import Job
from ..schemas import NormalizedJob, SearchParams, SourceReport
from ..services.dedupe import dedupe_key

log = logging.getLogger(__name__)


class SourceAdapter(ABC):
    name: str = "base"
    note: str = ""

    @abstractmethod
    def availability(self) -> tuple[bool, str]:
        """(is_configured, human explanation)"""

    @abstractmethod
    def search(self, params: SearchParams) -> list[NormalizedJob]:
        ...


def get_registry() -> list[SourceAdapter]:
    from .adzuna import AdzunaSource
    from .arbeitnow import ArbeitnowSource
    from .careerjet import CareerjetSource
    from .jooble import JoobleSource
    from .jsearch import JSearchSource

    return [
        AdzunaSource(),
        JSearchSource(),
        JoobleSource(),
        ArbeitnowSource(),
        CareerjetSource(),
    ]


def _excluded(job: NormalizedJob, exclusions: list[str]) -> bool:
    hay = f"{job.title} {job.company} {job.description}".lower()
    return any(term.lower() in hay for term in exclusions if term.strip())


def run_search(session: Session, params: SearchParams) -> dict:
    """Run every configured adapter, normalize, de-duplicate into the Job
    table, and report per-source results (spec §5)."""
    reports: list[SourceReport] = []
    created = updated = 0

    for adapter in get_registry():
        ok, why = adapter.availability()
        if not ok:
            reports.append(
                SourceReport(name=adapter.name, ok=False, error=why, note=adapter.note)
            )
            continue
        try:
            results = adapter.search(params)
        except Exception as exc:
            log.exception("Source %s failed", adapter.name)
            reports.append(
                SourceReport(name=adapter.name, ok=False, error=str(exc)[:300], note=adapter.note)
            )
            continue

        kept = 0
        for nj in results:
            if not nj.title:
                continue
            if _excluded(nj, params.exclusions):
                continue
            key = dedupe_key(nj.title, nj.company, nj.location)
            existing = session.exec(select(Job).where(Job.dedupe_key == key)).first()
            if existing:
                srcs = set(existing.sources or [existing.source])
                if nj.source not in srcs:
                    srcs.add(nj.source)
                    existing.sources = sorted(srcs)
                if len(nj.description or "") > len(existing.description or ""):
                    existing.description = nj.description
                    existing.requires_cover_letter = infer_requires_cover_letter(nj.description)
                session.add(existing)
                updated += 1
            else:
                session.add(
                    Job(
                        dedupe_key=key,
                        title=nj.title[:300],
                        company=nj.company[:300],
                        location=nj.location[:300],
                        country=nj.country[:10],
                        remote=nj.remote,
                        description=nj.description or "",
                        url=nj.url[:1000],
                        source=nj.source,
                        sources=[nj.source],
                        salary_min=nj.salary_min,
                        salary_max=nj.salary_max,
                        salary_currency=nj.salary_currency[:10],
                        posted_date=nj.posted_date[:40],
                        requires_cover_letter=infer_requires_cover_letter(nj.description),
                        raw_fields=nj.raw,
                    )
                )
                created += 1
            kept += 1
        session.commit()
        reports.append(
            SourceReport(name=adapter.name, ok=True, count=kept, note=adapter.note)
        )

    total = len(session.exec(select(Job)).all())
    return {
        "created": created,
        "updated": updated,
        "total_jobs": total,
        "sources": [r.model_dump() for r in reports],
    }
