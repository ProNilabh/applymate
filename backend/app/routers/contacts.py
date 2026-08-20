"""Component F endpoints: find HR / hiring contacts at a company. Search is
credit-free and email-free; revealing an email is a separate, explicit,
per-person user action because it consumes Apollo credits."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlmodel import Session, select

from ..db import get_session
from ..models import Contact
from ..services.contacts import ApolloError, reveal_email, search_people

router = APIRouter(prefix="/contacts", tags=["contacts"])

DEFAULT_TITLES = ["Recruiter", "Talent Acquisition", "HR Manager", "Hiring Manager", "Head of People"]


class ContactSearch(BaseModel):
    company: str
    titles: list[str] = []
    per_page: int = 8


@router.post("/search")
def contact_search(payload: ContactSearch, session: Session = Depends(get_session)):
    titles = payload.titles or DEFAULT_TITLES
    try:
        people = search_people(payload.company, titles, per_page=payload.per_page)
    except ApolloError as exc:
        raise HTTPException(502, str(exc))

    saved = []
    for p in people:
        contact = None
        if p["apollo_id"]:
            contact = session.exec(
                select(Contact).where(Contact.apollo_id == p["apollo_id"])
            ).first()
        if not contact:
            contact = Contact()
        contact.apollo_id = p["apollo_id"]
        contact.name = p["name"]
        contact.title = p["title"]
        contact.company = p["company"]
        contact.linkedin_url = p["linkedin_url"]
        contact.email_status = contact.email_status or p["email_status"]
        session.add(contact)
        session.commit()
        session.refresh(contact)
        saved.append(contact.model_dump())
    return {"contacts": saved}


@router.get("")
def list_contacts(company: str = "", session: Session = Depends(get_session)):
    query = select(Contact)
    if company:
        query = query.where(Contact.company == company)
    contacts = session.exec(query.order_by(Contact.created_at.desc())).all()
    return {"contacts": [c.model_dump() for c in contacts]}


@router.post("/{contact_id}/reveal-email")
def reveal(contact_id: int, session: Session = Depends(get_session)):
    contact = session.get(Contact, contact_id)
    if not contact:
        raise HTTPException(404, "Contact not found.")
    if not contact.apollo_id:
        raise HTTPException(400, "This contact has no Apollo id to enrich.")
    try:
        result = reveal_email(contact.apollo_id)
    except ApolloError as exc:
        raise HTTPException(502, str(exc))
    contact.email = result["email"]
    contact.email_status = result["email_status"]
    contact.confidence = result["confidence"]
    session.add(contact)
    session.commit()
    session.refresh(contact)
    return contact.model_dump()
