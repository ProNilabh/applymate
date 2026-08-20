"""The state machine (spec §3).

found → ranked → selected → drafting → needs_review → ready_to_submit → submitted
plus escalations: needs_human_input, blocked_anti_bot, rejected.

Every transition is validated here and logged to StatusEvent. Endpoints never
set Application.state directly.
"""
from fastapi import HTTPException
from sqlmodel import Session

from .models import Application, AppState, StatusEvent, utcnow

TRANSITIONS: dict[AppState, set[AppState]] = {
    AppState.found: {AppState.ranked, AppState.rejected},
    # HUMAN CHECKPOINT: leaving `ranked` only happens because the user
    # explicitly selected (or rejected) the job. Nothing advances on its own.
    AppState.ranked: {AppState.selected, AppState.rejected},
    AppState.selected: {AppState.drafting, AppState.ready_to_submit, AppState.rejected},
    AppState.drafting: {AppState.needs_review, AppState.selected},
    # HUMAN CHECKPOINT: `needs_review` is where the drafted cover letter waits
    # for the user to edit/approve/regenerate. The AI never has final say.
    AppState.needs_review: {AppState.drafting, AppState.ready_to_submit, AppState.rejected},
    # HUMAN CHECKPOINT: `ready_to_submit` means materials are prepared and the
    # form may be pre-filled — the USER clicks submit in their browser, then
    # marks it submitted here. The system has no path that submits anything.
    AppState.ready_to_submit: {
        AppState.needs_human_input,
        AppState.blocked_anti_bot,
        AppState.submitted,
        AppState.rejected,
    },
    # From escalation states the user may resolve things directly in the live
    # browser and submit there — marking `submitted` is always their action.
    AppState.needs_human_input: {
        AppState.ready_to_submit,
        AppState.submitted,
        AppState.rejected,
    },
    AppState.blocked_anti_bot: {
        AppState.ready_to_submit,
        AppState.needs_human_input,
        AppState.submitted,
        AppState.rejected,
    },
    AppState.submitted: set(),
    AppState.rejected: set(),
}


def transition(
    session: Session,
    application: Application,
    to_state: AppState,
    note: str = "",
    human_prompt: str | None = None,
) -> Application:
    if to_state not in TRANSITIONS.get(application.state, set()):
        raise HTTPException(
            status_code=409,
            detail=f"Invalid transition {application.state.value} → {to_state.value}",
        )
    event = StatusEvent(
        application_id=application.id,
        from_state=application.state.value,
        to_state=to_state.value,
        note=note,
    )
    application.state = to_state
    if human_prompt is not None:
        application.human_prompt = human_prompt
    elif to_state not in (
        AppState.needs_review,
        AppState.needs_human_input,
        AppState.blocked_anti_bot,
    ):
        application.human_prompt = ""
    application.updated_at = utcnow()
    session.add(event)
    session.add(application)
    session.commit()
    session.refresh(application)
    return application
