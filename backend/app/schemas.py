"""Pydantic I/O schemas (spec §3). UserProfileData is the strict shape the
CV parser must return; SearchParams is the search form; NormalizedJob is the
common shape every source adapter maps into."""
from typing import Optional

from pydantic import BaseModel, Field


# ---------- UserProfile ----------

class Links(BaseModel):
    linkedin: Optional[str] = None
    github: Optional[str] = None
    website: Optional[str] = None
    other: list[str] = Field(default_factory=list)


class PersonalInfo(BaseModel):
    full_name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    address: Optional[str] = None
    city: Optional[str] = None
    country: Optional[str] = None
    links: Links = Field(default_factory=Links)


class WorkItem(BaseModel):
    title: str = ""
    company: str = ""
    location: Optional[str] = None
    start: Optional[str] = None
    end: Optional[str] = None
    bullets: list[str] = Field(default_factory=list)


class EducationItem(BaseModel):
    degree: str = ""
    institution: str = ""
    location: Optional[str] = None
    start: Optional[str] = None
    end: Optional[str] = None
    details: list[str] = Field(default_factory=list)


class LanguageSkill(BaseModel):
    language: str
    level: Optional[str] = None


class WorkAuthorization(BaseModel):
    """NEVER inferred (non-negotiable #3). Only recorded when the CV states it
    explicitly, or when the user enters it themselves in the UI."""

    country: str
    status: str  # e.g. "citizen", "permit B", "needs sponsorship", "authorized"
    details: Optional[str] = None
    stated_in_cv: bool = False


class UserProfileData(BaseModel):
    personal: PersonalInfo = Field(default_factory=PersonalInfo)
    summary: Optional[str] = None
    skills: list[str] = Field(default_factory=list)
    work_history: list[WorkItem] = Field(default_factory=list)
    education: list[EducationItem] = Field(default_factory=list)
    certifications: list[str] = Field(default_factory=list)
    languages: list[LanguageSkill] = Field(default_factory=list)
    work_authorization: list[WorkAuthorization] = Field(default_factory=list)

    def missing_required(self) -> list[str]:
        missing = []
        if not self.personal.full_name:
            missing.append("personal.full_name")
        if not self.personal.email:
            missing.append("personal.email")
        if not self.personal.phone:
            missing.append("personal.phone")
        if not self.work_authorization:
            # Not an error — a prompt. We ask, we never guess.
            missing.append("work_authorization")
        return missing


# ---------- Search ----------

class SearchLocation(BaseModel):
    city: str = ""
    country_code: str = ""  # ISO-2, lowercase (ch, de, gb, in, us, ...)


class SearchParams(BaseModel):
    role: str
    keywords: list[str] = Field(default_factory=list)
    exclusions: list[str] = Field(default_factory=list)
    locations: list[SearchLocation] = Field(default_factory=list)
    sector: str = ""
    seniority: str = ""       # internship / junior / mid / senior / any
    remote: str = "any"       # any / remote / hybrid / onsite
    max_per_source: int = 50


# ---------- Sources ----------

class NormalizedJob(BaseModel):
    title: str
    company: str = ""
    location: str = ""
    country: str = ""
    remote: Optional[bool] = None
    description: str = ""
    url: str = ""
    source: str = ""
    salary_min: Optional[float] = None
    salary_max: Optional[float] = None
    salary_currency: str = ""
    posted_date: str = ""
    raw: dict = Field(default_factory=dict)


class SourceReport(BaseModel):
    name: str
    ok: bool
    count: int = 0
    error: str = ""
    note: str = ""
