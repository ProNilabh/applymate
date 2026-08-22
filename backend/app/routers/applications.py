"""The application lifecycle endpoints. Every state change goes through the
state machine; every human checkpoint from the spec lives here:

- selection (spec §6): user picks which ranked jobs advance — POST /select
- letter review (spec §7): edit/approve/regenerate — nothing auto-approves
- apply hand-off (spec §8): pre-fill + flag, USER submits, then marks it here
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlmodel import Session, select

from ..db import get_session
from ..llm.client import LLMCallFailed, LLMNotConfigured
from ..llm.cover_letter import draft_cover_letter
from ..models import Application, AppState, Job, StatusEvent, UserProfile, utcnow
from ..schemas import UserProfileData
from ..services.apply_copilot import get_session as get_copilot
from ..services.apply_copilot import start_session
from ..state_machine import transition

router = APIRouter(prefix="/applications", tags=["applications"])

QUEUE_STATES = [AppState.needs_review, AppState.needs_human_input, AppState.blocked_anti_bot]


def _app_or_404(session: Session, app_id: int) -> Application:
    app = session.get(Application, app_id)
    if not app:
        raise HTTPException(404, "Application not found.")
    return app


def _with_job(session: Session, app: Application) -> dict:
    job = session.get(Job, app.job_id)
    d = app.model_dump()
    d["state"] = app.state.value
    d["job"] = job.model_dump(exclude={"raw_fields"}) if job else None
    return d


@router.get("")
def list_applications(states: str = "", session: Session = Depends(get_session)):
    query = select(Application)
    if states:
        wanted = [AppState(s.strip()) for s in states.split(",") if s.strip()]
        query = query.where(Application.state.in_(wanted))
    apps = session.exec(query).all()
    out = [_with_job(session, a) for a in apps]
    out.sort(key=lambda a: (-(a.get("fit_score") or 0), a["id"]))
    return {"applications": out}


@router.get("/queue")
def review_queue(session: Session = Depends(get_session)):
    """The inbox (spec §10): everything in a needs_* / blocked_* state, oldest
    first, each with a plain-language prompt of exactly what's needed."""
    apps = session.exec(
        select(Application).where(Application.state.in_(QUEUE_STATES))
    ).all()
    apps.sort(key=lambda a: a.updated_at)
    return {"items": [_with_job(session, a) for a in apps]}


@router.get("/{app_id}")
def get_application(app_id: int, session: Session = Depends(get_session)):
    app = _app_or_404(session, app_id)
    events = session.exec(
        select(StatusEvent)
        .where(StatusEvent.application_id == app_id)
        .order_by(StatusEvent.created_at.desc())
    ).all()
    detail = _with_job(session, app)
    detail["events"] = [e.model_dump() for e in events[:20]]
    return detail


# ---------------- Selection (HUMAN CHECKPOINT, spec §6) ----------------

class SelectPayload(BaseModel):
    application_ids: list[int]


@router.post("/select")
def select_applications(payload: SelectPayload, session: Session = Depends(get_session)):
    """The ONLY way jobs advance past `ranked`: an explicit user selection.
    This checkpoint exists on purpose — the machine ranks, the human decides
    what is worth pursuing."""
    moved = []
    for app_id in payload.application_ids:
        app = _app_or_404(session, app_id)
        transition(session, app, AppState.selected, note="User selected this job")
        moved.append(app_id)
    return {"selected": moved}


@router.post("/{app_id}/reject")
def reject(app_id: int, session: Session = Depends(get_session)):
    app = _app_or_404(session, app_id)
    transition(session, app, AppState.rejected, note="User discarded")
    return {"ok": True}


# ---------------- Cover letters (Component D) ----------------

class LetterRequest(BaseModel):
    tone: str = "professional"
    length: str = "standard"
    instructions: str = ""


def _generate_letter_internal(
    session: Session, app_id: int, auto_only: bool = False,
    tone: str = "professional", length: str = "standard", instructions: str = "",
) -> bool:
    """Shared by the API and the Prefect flow. When auto_only=True, drafts only
    where the posting asks for a letter or the fit is strong (spec §7) —
    otherwise it stays a one-click option in the UI, never forced."""
    app = _app_or_404(session, app_id)
    job = session.get(Job, app.job_id)
    profile = session.exec(select(UserProfile)).first()
    if not profile or not profile.data:
        raise HTTPException(400, "Upload a CV first.")
    if auto_only and not (job.requires_cover_letter or (app.fit_score or 0) >= 75):
        return False
    if app.state == AppState.selected:
        transition(session, app, AppState.drafting, note="Drafting cover letter")
    elif app.state == AppState.needs_review:
        transition(session, app, AppState.drafting, note="Regenerating cover letter")
    elif app.state != AppState.drafting:
        raise HTTPException(409, f"Can't draft a letter from state '{app.state.value}'.")

    try:
        letter = draft_cover_letter(
            UserProfileData.model_validate(profile.data),
            job.title, job.company, job.description,
            tone=tone, length=length, instructions=instructions,
        )
    except LLMNotConfigured as exc:
        transition(session, app, AppState.selected, note="LLM not configured")
        raise HTTPException(503, str(exc))
    except LLMCallFailed as exc:
        # Same rollback as above: leaving it in `drafting` with no letter would
        # strand the application in a state the review queue can't act on.
        transition(session, app, AppState.selected, note="LLM call failed")
        raise HTTPException(502, str(exc))

    history = list(app.cover_letter_history or [])
    if app.cover_letter:
        history.append(app.cover_letter)
    app.cover_letter_history = history[-5:]
    app.cover_letter = letter
    app.cover_letter_status = "draft"
    app.updated_at = utcnow()
    session.add(app)
    session.commit()
    # HUMAN CHECKPOINT (spec §7): the draft lands in an editable box and waits.
    transition(
        session, app, AppState.needs_review,
        note="Cover letter drafted",
        human_prompt=f"Review the drafted cover letter for '{job.title}' at "
                     f"{job.company} — edit, approve, or regenerate. Your words, your call.",
    )
    return True


@router.post("/{app_id}/cover-letter/generate")
def generate_letter(app_id: int, req: LetterRequest, session: Session = Depends(get_session)):
    _generate_letter_internal(
        session, app_id, tone=req.tone, length=req.length, instructions=req.instructions
    )
    return get_application(app_id, session)


class LetterEdit(BaseModel):
    text: str


@router.put("/{app_id}/cover-letter")
def edit_letter(app_id: int, edit: LetterEdit, session: Session = Depends(get_session)):
    """User edits always win — saved verbatim, no AI rewriting."""
    app = _app_or_404(session, app_id)
    app.cover_letter = edit.text
    if app.cover_letter_status == "approved":
        app.cover_letter_status = "draft"  # edits reopen review
    elif app.cover_letter_status == "none":
        app.cover_letter_status = "draft"
    app.updated_at = utcnow()
    session.add(app)
    session.commit()
    return {"ok": True, "cover_letter_status": app.cover_letter_status}


@router.post("/{app_id}/cover-letter/approve")
def approve_letter(app_id: int, session: Session = Depends(get_session)):
    app = _app_or_404(session, app_id)
    if not app.cover_letter.strip():
        raise HTTPException(400, "There is no letter text to approve.")
    app.cover_letter_status = "approved"
    session.add(app)
    session.commit()
    transition(
        session, app, AppState.ready_to_submit,
        note="User approved the cover letter",
    )
    return get_application(app_id, session)


@router.post("/{app_id}/skip-letter")
def skip_letter(app_id: int, session: Session = Depends(get_session)):
    app = _app_or_404(session, app_id)
    app.cover_letter_status = "skipped"
    session.add(app)
    session.commit()
    transition(session, app, AppState.ready_to_submit, note="User skipped the cover letter")
    return get_application(app_id, session)


# ---------------- Apply co-pilot (Component E) ----------------

@router.post("/{app_id}/apply/start")
def apply_start(app_id: int, session: Session = Depends(get_session)):
    app = _app_or_404(session, app_id)
    if app.state not in (AppState.ready_to_submit, AppState.needs_human_input, AppState.blocked_anti_bot):
        raise HTTPException(
            409, "Prepare materials first (approve or skip the cover letter)."
        )
    job = session.get(Job, app.job_id)
    if not job or not job.url:
        raise HTTPException(400, "This listing has no application URL.")
    try:
        copilot = start_session(app.id, job.url)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    copilot.send("prefill")
    app.apply_status = "opening browser…"
    app.updated_at = utcnow()
    session.add(app)
    session.commit()
    return {"ok": True, "status": copilot.status}


@router.get("/{app_id}/apply/status")
def apply_status(app_id: int, session: Session = Depends(get_session)):
    app = _app_or_404(session, app_id)
    copilot = get_copilot(app_id)
    return {
        "state": app.state.value,
        "human_prompt": app.human_prompt,
        "apply_status": app.apply_status,
        "browser_open": bool(copilot and copilot.browser_open),
        "live_status": copilot.status if copilot else "no active browser session",
        "form_map": app.form_map,
        "flagged_fields": app.flagged_fields,
    }


@router.post("/{app_id}/apply/resume")
def apply_resume(app_id: int, session: Session = Depends(get_session)):
    """After the user clears a login/CAPTCHA wall in the live browser, this
    re-runs the mapping on the same page (spec §8)."""
    _app_or_404(session, app_id)
    copilot = get_copilot(app_id)
    if not copilot or not copilot.is_alive():
        raise HTTPException(409, "The browser session is closed — click 'Open & pre-fill' again.")
    copilot.send("prefill")
    return {"ok": True}


class HumanAnswers(BaseModel):
    answers: dict[str, str]  # am_id (or label) → the user's answer


@router.post("/{app_id}/human-input")
def human_input(app_id: int, payload: HumanAnswers, session: Session = Depends(get_session)):
    """Stores the USER's answers to flagged fields and, if the browser is
    still open, types them in. The system contributes no answers of its own —
    these are facts only the user knows (non-negotiable #3)."""
    app = _app_or_404(session, app_id)
    label_by_am = {f.get("amId"): f.get("label") for f in (app.flagged_fields or [])}
    stored = dict(app.human_answers or {})
    for key, value in payload.answers.items():
        if not str(value).strip():
            continue
        stored[key] = value
        if key in label_by_am and label_by_am[key]:
            stored[label_by_am[key]] = value  # label-keyed copy survives re-opens
    app.human_answers = stored
    app.updated_at = utcnow()
    session.add(app)
    session.commit()

    copilot = get_copilot(app_id)
    if copilot and copilot.is_alive():
        copilot.send("apply_answers", payload.answers)
        return {"ok": True, "applied_in_browser": True}
    # Browser closed: answers are saved and auto-applied on the next pre-fill.
    if app.state == AppState.needs_human_input:
        transition(
            session, app, AppState.ready_to_submit,
            note="Answers recorded; will be applied on next pre-fill",
        )
    return {"ok": True, "applied_in_browser": False}


@router.post("/{app_id}/apply/close")
def apply_close(app_id: int):
    copilot = get_copilot(app_id)
    if copilot and copilot.is_alive():
        copilot.send("close")
    return {"ok": True}


@router.post("/{app_id}/mark-submitted")
def mark_submitted(app_id: int, session: Session = Depends(get_session)):
    """The user clicked submit THEMSELVES in the browser and records it here.
    This endpoint records history; it performs no submission of any kind."""
    app = _app_or_404(session, app_id)
    copilot = get_copilot(app_id)
    if copilot and copilot.is_alive():
        copilot.send("close")
    transition(session, app, AppState.submitted, note="User submitted the application themselves")
    return get_application(app_id, session)
