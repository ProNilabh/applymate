"""Core entities (spec §3). Every application is an object moving through
explicit states — the whole app is a queue of these objects."""
from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from sqlalchemy import JSON, Column, Text
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class AppState(str, Enum):
    # Main pipeline
    found = "found"
    ranked = "ranked"
    selected = "selected"
    drafting = "drafting"
    needs_review = "needs_review"
    ready_to_submit = "ready_to_submit"
    submitted = "submitted"
    # Escalations (can interrupt at any point)
    needs_human_input = "needs_human_input"
    blocked_anti_bot = "blocked_anti_bot"
    rejected = "rejected"


REVIEW_STATES = {AppState.needs_review, AppState.needs_human_input, AppState.blocked_anti_bot}


class UserProfile(SQLModel, table=True):
    """Parsed CV as structured JSON (spec §4). Single-user MVP: one row."""

    id: Optional[int] = Field(default=None, primary_key=True)
    cv_filename: str = ""
    cv_path: str = ""
    raw_text: str = Field(default="", sa_column=Column(Text))
    data: dict = Field(default_factory=dict, sa_column=Column(JSON))
    # Fields the parser could not find; surfaced to the user, never guessed.
    missing_fields: list = Field(default_factory=list, sa_column=Column(JSON))
    preferences: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class SearchQueryRecord(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    params: dict = Field(default_factory=dict, sa_column=Column(JSON))
    source_report: list = Field(default_factory=list, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=utcnow)


class Job(SQLModel, table=True):
    """Normalized listing (spec §3), de-duplicated across sources."""

    id: Optional[int] = Field(default=None, primary_key=True)
    dedupe_key: str = Field(index=True, unique=True)
    title: str
    company: str = ""
    location: str = ""
    country: str = ""
    remote: Optional[bool] = None
    description: str = Field(default="", sa_column=Column(Text))
    url: str = ""
    source: str = ""  # first source that found it
    sources: list = Field(default_factory=list, sa_column=Column(JSON))
    salary_min: Optional[float] = None
    salary_max: Optional[float] = None
    salary_currency: str = ""
    posted_date: str = ""
    requires_cover_letter: bool = False  # inferred from description
    raw_fields: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=utcnow)


class Application(SQLModel, table=True):
    """Job + UserProfile + current state. The heart of the system."""

    id: Optional[int] = Field(default=None, primary_key=True)
    job_id: int = Field(foreign_key="job.id", index=True)
    profile_id: int = Field(foreign_key="userprofile.id")
    state: AppState = Field(default=AppState.found, index=True)

    # Ranking (Component C)
    prefilter_score: Optional[float] = None  # embedding/similarity first pass
    fit_score: Optional[int] = None          # LLM 0–100
    fit_reason: str = ""

    # Cover letter (Component D)
    cover_letter: str = Field(default="", sa_column=Column(Text))
    cover_letter_status: str = "none"  # none | draft | approved | skipped
    cover_letter_history: list = Field(default_factory=list, sa_column=Column(JSON))

    # Apply co-pilot (Component E)
    form_map: list = Field(default_factory=list, sa_column=Column(JSON))      # fields filled
    flagged_fields: list = Field(default_factory=list, sa_column=Column(JSON))  # needs human
    human_answers: dict = Field(default_factory=dict, sa_column=Column(JSON))
    apply_status: str = ""  # free-text status line from the co-pilot session

    # What the user needs to do right now (shown in the review queue).
    human_prompt: str = ""

    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class StatusEvent(SQLModel, table=True):
    """Audit trail of every state transition."""

    id: Optional[int] = Field(default=None, primary_key=True)
    application_id: int = Field(foreign_key="application.id", index=True)
    from_state: str = ""
    to_state: str = ""
    note: str = ""
    created_at: datetime = Field(default_factory=utcnow)


class Contact(SQLModel, table=True):
    """Person at a company (Component F)."""

    id: Optional[int] = Field(default=None, primary_key=True)
    apollo_id: str = Field(default="", index=True)
    name: str = ""
    title: str = ""
    company: str = Field(default="", index=True)
    email: str = ""            # empty until user explicitly reveals (costs credits)
    email_status: str = ""     # verified / unverified / guessed / locked
    confidence: str = ""       # high / medium / low
    source: str = "apollo"
    linkedin_url: str = ""
    created_at: datetime = Field(default_factory=utcnow)


class EmailDraft(SQLModel, table=True):
    """Cold-email draft. There is deliberately no 'sent' state and no send
    action anywhere in this codebase — the user sends from their own client
    (non-negotiable #1)."""

    id: Optional[int] = Field(default=None, primary_key=True)
    contact_id: int = Field(foreign_key="contact.id", index=True)
    application_id: Optional[int] = Field(default=None, foreign_key="application.id")
    subject: str = ""
    body: str = Field(default="", sa_column=Column(Text))
    status: str = "draft"  # draft | approved  (never "sent" — sending is manual)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
