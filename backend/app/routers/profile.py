"""Component A endpoints. Single-user MVP: one profile row, replaced on
re-upload. Missing fields are returned so the UI can ask the user — the
parser never guesses (non-negotiable #3)."""
import shutil
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from pydantic import BaseModel
from sqlmodel import Session, select

from ..config import settings
from ..db import get_session
from ..llm.client import LLMCallFailed, LLMNotConfigured
from ..llm.cv_parser import parse_cv_text
from ..models import UserProfile, utcnow
from ..schemas import UserProfileData, WorkAuthorization
from ..services.cv_ingest import extract_text

router = APIRouter(prefix="/profile", tags=["profile"])


def _get_or_404(session: Session) -> UserProfile:
    profile = session.exec(select(UserProfile)).first()
    if not profile:
        raise HTTPException(404, "No profile yet — upload a CV first.")
    return profile


@router.post("/cv")
async def upload_cv(file: UploadFile, session: Session = Depends(get_session)):
    suffix = Path(file.filename or "cv").suffix.lower()
    if suffix not in (".pdf", ".docx"):
        raise HTTPException(400, "Upload a PDF or DOCX CV.")
    dest = settings.uploads_dir / f"cv{suffix}"
    with dest.open("wb") as out:
        shutil.copyfileobj(file.file, out)

    try:
        raw_text = extract_text(dest)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    if not raw_text.strip():
        raise HTTPException(400, "Couldn't extract text from that file — is it a scan? Try a text-based PDF.")

    try:
        data, missing = parse_cv_text(raw_text)
    except LLMNotConfigured as exc:
        raise HTTPException(503, str(exc))
    except LLMCallFailed as exc:
        raise HTTPException(502, str(exc))
    except ValueError as exc:
        raise HTTPException(502, f"CV parsing failed: {exc}")

    profile = session.exec(select(UserProfile)).first() or UserProfile()
    profile.cv_filename = file.filename or dest.name
    profile.cv_path = str(dest)
    profile.raw_text = raw_text
    profile.data = data.model_dump()
    profile.missing_fields = missing
    profile.updated_at = utcnow()
    session.add(profile)
    session.commit()
    session.refresh(profile)
    return {"profile": profile.data, "missing_fields": missing, "cv_filename": profile.cv_filename}


@router.get("")
def get_profile(session: Session = Depends(get_session)):
    profile = session.exec(select(UserProfile)).first()
    if not profile:
        return {"profile": None, "missing_fields": [], "cv_filename": "", "preferences": {}}
    return {
        "profile": profile.data,
        "missing_fields": profile.missing_fields,
        "cv_filename": profile.cv_filename,
        "preferences": profile.preferences
        or {"fit_weak_threshold": settings.fit_weak_threshold},
    }


class ProfilePatch(BaseModel):
    data: dict


@router.put("")
def update_profile(patch: ProfilePatch, session: Session = Depends(get_session)):
    profile = _get_or_404(session)
    merged = {**(profile.data or {}), **patch.data}
    validated = UserProfileData.model_validate(merged)  # keep the schema strict
    profile.data = validated.model_dump()
    profile.missing_fields = validated.missing_required()
    profile.updated_at = utcnow()
    session.add(profile)
    session.commit()
    return {"profile": profile.data, "missing_fields": profile.missing_fields}


class WorkAuthPayload(BaseModel):
    work_authorization: list[WorkAuthorization]


@router.put("/work-authorization")
def set_work_authorization(payload: WorkAuthPayload, session: Session = Depends(get_session)):
    """The user states their own work authorization. This is the ONLY other
    way the field gets populated (besides an explicit statement in the CV) —
    it is reused on application forms and must be correct, so we ask."""
    profile = _get_or_404(session)
    data = UserProfileData.model_validate(profile.data or {})
    data.work_authorization = payload.work_authorization
    profile.data = data.model_dump()
    profile.missing_fields = data.missing_required()
    profile.updated_at = utcnow()
    session.add(profile)
    session.commit()
    return {"profile": profile.data, "missing_fields": profile.missing_fields}


class PreferencesPayload(BaseModel):
    preferences: dict


@router.put("/preferences")
def set_preferences(payload: PreferencesPayload, session: Session = Depends(get_session)):
    profile = _get_or_404(session)
    profile.preferences = {**(profile.preferences or {}), **payload.preferences}
    profile.updated_at = utcnow()
    session.add(profile)
    session.commit()
    return {"preferences": profile.preferences}
