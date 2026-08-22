"""Component F endpoints: cold-email DRAFTS. There is intentionally no send
endpoint anywhere in ApplyMate — the user copies the approved draft into
their own mail client (or uses the mailto link the UI builds). Low-volume,
individually personalized, sender-identified, opt-out included (spec §9)."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlmodel import Session, select

from ..db import get_session
from ..llm.client import LLMCallFailed, LLMNotConfigured
from ..llm.cold_email import draft_cold_email
from ..models import Application, Contact, EmailDraft, Job, UserProfile, utcnow
from ..schemas import UserProfileData

router = APIRouter(prefix="/emails", tags=["emails"])

COMPLIANCE_NOTE = (
    "Cold outreach is subject to GDPR (EU), the Swiss revDSG, and CAN-SPAM "
    "(US) depending on where the recipient is. ApplyMate is designed for "
    "low-volume, human-reviewed, targeted outreach only: every draft is "
    "individually personalized, identifies you as the sender, uses work email "
    "addresses only, and carries an opt-out line. You review and send each "
    "one yourself — the tool cannot send email."
)


class DraftRequest(BaseModel):
    contact_id: int
    application_id: int | None = None
    angle: str = ""


@router.post("/draft")
def create_draft(req: DraftRequest, session: Session = Depends(get_session)):
    contact = session.get(Contact, req.contact_id)
    if not contact:
        raise HTTPException(404, "Contact not found.")
    profile = session.exec(select(UserProfile)).first()
    if not profile or not profile.data:
        raise HTTPException(400, "Upload a CV first — drafts are grounded in your background.")

    role_context = ""
    if req.application_id:
        app = session.get(Application, req.application_id)
        if app:
            job = session.get(Job, app.job_id)
            if job:
                role_context = f"{job.title} at {job.company}"

    try:
        result = draft_cold_email(
            UserProfileData.model_validate(profile.data),
            contact.name, contact.title, contact.company,
            role_context=role_context, angle=req.angle,
        )
    except LLMNotConfigured as exc:
        raise HTTPException(503, str(exc))
    except LLMCallFailed as exc:
        raise HTTPException(502, str(exc))

    draft = EmailDraft(
        contact_id=contact.id,
        application_id=req.application_id,
        subject=result["subject"],
        body=result["body"],
        status="draft",
    )
    session.add(draft)
    session.commit()
    session.refresh(draft)
    return {"draft": draft.model_dump(), "compliance_note": COMPLIANCE_NOTE}


@router.get("")
def list_drafts(session: Session = Depends(get_session)):
    drafts = session.exec(select(EmailDraft).order_by(EmailDraft.created_at.desc())).all()
    contacts = {c.id: c for c in session.exec(select(Contact)).all()}
    out = []
    for d in drafts:
        item = d.model_dump()
        c = contacts.get(d.contact_id)
        item["contact"] = c.model_dump() if c else None
        out.append(item)
    return {"drafts": out, "compliance_note": COMPLIANCE_NOTE}


class DraftEdit(BaseModel):
    subject: str
    body: str


@router.put("/{draft_id}")
def edit_draft(draft_id: int, edit: DraftEdit, session: Session = Depends(get_session)):
    draft = session.get(EmailDraft, draft_id)
    if not draft:
        raise HTTPException(404, "Draft not found.")
    draft.subject = edit.subject
    draft.body = edit.body
    draft.status = "draft"  # edits reopen review
    draft.updated_at = utcnow()
    session.add(draft)
    session.commit()
    return {"ok": True}


@router.post("/{draft_id}/approve")
def approve_draft(draft_id: int, session: Session = Depends(get_session)):
    """Approval marks it ready for YOU to send from your own mail client.
    Nothing is transmitted by this endpoint."""
    draft = session.get(EmailDraft, draft_id)
    if not draft:
        raise HTTPException(404, "Draft not found.")
    draft.status = "approved"
    draft.updated_at = utcnow()
    session.add(draft)
    session.commit()
    return {"ok": True}
