"""Prefect orchestration (spec §2, build step 8).

Prefect is the right tool for a stateful pause-and-resume pipeline: these
flows run the machine work and then pause_flow_run() at exactly the points
where a human decision is required. The FastAPI state machine enforces the
same checkpoints when you use the app without a Prefect server — Prefect adds
observability, retries, and scheduled runs on top.

Run it (optional):
    prefect server start                      # terminal 1
    python -m app.orchestration.flows         # terminal 2 (example run)
"""
from prefect import flow, task

try:  # Prefect 3.x
    from prefect.flow_runs import pause_flow_run
except ImportError:  # Prefect 2.x fallback
    from prefect import pause_flow_run  # type: ignore

from sqlmodel import Session, select

from ..db import engine, init_db
from ..models import Application, AppState
from ..schemas import SearchParams
from ..services.matching import rank_all
from ..sources.base import run_search


@task(retries=1, retry_delay_seconds=10)
def search_task(params: dict) -> dict:
    with Session(engine) as session:
        return run_search(session, SearchParams.model_validate(params))


@task
def rank_task() -> dict:
    with Session(engine) as session:
        return rank_all(session)


@flow(name="applymate-intake-and-rank")
def intake_and_rank(params: dict, wait_for_selection_hours: int = 48) -> dict:
    """Aggregate → normalize → de-dupe → rank → PAUSE."""
    report = search_task(params)
    ranking = rank_task()

    # ── HUMAN CHECKPOINT (spec §1 step 3–4) ────────────────────────────────
    # The machine's job ends at a ranked list. This pause exists ON PURPOSE:
    # the user opens the ApplyMate UI, reviews fit scores + reasons, and
    # selects which jobs to pursue. Resuming without selections does nothing
    # downstream — selection is the only way forward.
    pause_flow_run(timeout=wait_for_selection_hours * 3600)

    return {"search": report, "ranking": ranking}


@task
def draft_letters_for_selected() -> int:
    """Kick selected applications into drafting via the same service layer the
    API uses (only where a letter is warranted — spec §7)."""
    from ..routers.applications import _generate_letter_internal

    drafted = 0
    with Session(engine) as session:
        selected = session.exec(
            select(Application).where(Application.state == AppState.selected)
        ).all()
        for app in selected:
            if _generate_letter_internal(session, app.id, auto_only=True):
                drafted += 1
    return drafted


@flow(name="applymate-materials")
def materials_flow(review_wait_hours: int = 48) -> dict:
    drafted = draft_letters_for_selected()

    # ── HUMAN CHECKPOINT (spec §7) ─────────────────────────────────────────
    # Drafts land in `needs_review`. The pause exists because the human owns
    # the wording: they edit, approve, or regenerate in the UI. Nothing here
    # approves a letter, pre-fills a form, or submits anything.
    if drafted:
        pause_flow_run(timeout=review_wait_hours * 3600)
    return {"drafted": drafted}


if __name__ == "__main__":
    init_db()
    example = SearchParams(
        role="data analyst intern",
        locations=[{"city": "Zurich", "country_code": "ch"}],
    )
    print(intake_and_rank(example.model_dump()))
