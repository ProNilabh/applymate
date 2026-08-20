"""Component C endpoints: rank everything, then STOP — the ranked list is
read-only until the user selects (spec §6)."""
from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session, select

from ..db import get_session
from ..models import Job
from ..services.matching import rank_all

router = APIRouter(tags=["jobs"])


@router.get("/jobs")
def list_jobs(session: Session = Depends(get_session)):
    jobs = session.exec(select(Job).order_by(Job.created_at.desc())).all()
    return {"jobs": [j.model_dump(exclude={"raw_fields"}) for j in jobs]}


@router.post("/rank")
def rank(session: Session = Depends(get_session)):
    try:
        return rank_all(session)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
