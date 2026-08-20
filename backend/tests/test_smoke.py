"""Smoke tests: fast, offline, no API keys needed. They pin down the parts
that must never regress — the state machine's human checkpoints, cross-source
de-dup, cover-letter inference, adapter normalization, cold-email compliance,
and that the API boots."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite:///./data/test.db")

import pytest  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlmodel import Session, SQLModel, create_engine  # noqa: E402

from app.llm.cold_email import OPT_OUT_LINE, _ensure_compliance  # noqa: E402
from app.llm.cover_letter import infer_requires_cover_letter  # noqa: E402
from app.main import app as fastapi_app  # noqa: E402
from app.models import Application, AppState  # noqa: E402
from app.services.dedupe import dedupe_key  # noqa: E402
from app.sources import adzuna, arbeitnow, jooble, jsearch  # noqa: E402
from app.state_machine import TRANSITIONS, transition  # noqa: E402


# ---------------- state machine ----------------

def _mem_session():
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    return Session(engine)


def test_happy_path_transitions():
    s = _mem_session()
    a = Application(job_id=1, profile_id=1, state=AppState.found)
    s.add(a); s.commit(); s.refresh(a)
    for target in [AppState.ranked, AppState.selected, AppState.drafting,
                   AppState.needs_review, AppState.ready_to_submit, AppState.submitted]:
        a = transition(s, a, target)
    assert a.state == AppState.submitted


def test_cannot_skip_human_selection():
    """`ranked` may only go to selected/rejected — nothing self-advances."""
    s = _mem_session()
    a = Application(job_id=1, profile_id=1, state=AppState.ranked)
    s.add(a); s.commit(); s.refresh(a)
    for illegal in [AppState.drafting, AppState.ready_to_submit, AppState.submitted]:
        with pytest.raises(HTTPException):
            transition(s, a, illegal)
    assert TRANSITIONS[AppState.ranked] == {AppState.selected, AppState.rejected}


def test_submitted_is_terminal():
    assert TRANSITIONS[AppState.submitted] == set()


# ---------------- dedupe ----------------

def test_dedupe_same_role_across_sources():
    k1 = dedupe_key("Data Analyst", "Children First GmbH", "Zürich, Switzerland")
    k2 = dedupe_key("Data  Analyst", "children first", "Zurich")
    assert k1 == k2


def test_dedupe_distinguishes_cities():
    assert dedupe_key("Data Analyst", "Acme AG", "Zürich") != dedupe_key(
        "Data Analyst", "Acme AG", "Geneva"
    )


# ---------------- cover-letter inference ----------------

def test_requires_cover_letter_inference():
    assert infer_requires_cover_letter("Please include a cover letter and CV.")
    assert infer_requires_cover_letter("Bewerbung mit Anschreiben und Lebenslauf")
    assert not infer_requires_cover_letter("Apply with your resume via the link.")


# ---------------- adapter normalization (fixtures, no network) ----------------

def test_adzuna_normalize():
    job = adzuna.normalize({
        "title": "ML Engineer", "company": {"display_name": "Acme AG"},
        "location": {"display_name": "Zürich, Switzerland", "area": ["Schweiz", "Zürich"]},
        "description": "Build models…", "redirect_url": "https://adzuna.example/x",
        "salary_min": 90000, "salary_max": 110000, "created": "2026-08-01T00:00:00Z",
        "id": "123", "category": {"label": "IT Jobs"},
    })
    assert job.source == "adzuna" and job.company == "Acme AG" and job.salary_min == 90000


def test_jsearch_normalize():
    job = jsearch.normalize({
        "job_title": "Data Analyst", "employer_name": "Beta GmbH",
        "job_city": "Berlin", "job_state": "", "job_country": "DE",
        "job_is_remote": False, "job_description": "SQL and dashboards",
        "job_apply_link": "https://x", "job_min_salary": None, "job_max_salary": None,
        "job_posted_at_datetime_utc": "2026-08-02T10:00:00Z", "job_id": "abc",
        "job_publisher": "Indeed",
    })
    assert job.source == "jsearch" and "Berlin" in job.location and job.remote is False


def test_jooble_normalize_strips_html():
    job = jooble.normalize({
        "title": "Praktikant", "company": "Gamma", "location": "Zug",
        "snippet": "<b>Python</b>&nbsp;skills", "link": "https://j", "updated": "2026-08-01",
        "id": 1, "type": "Full-time", "salary": "", "source": "gamma.ch",
    })
    assert "<b>" not in job.description and "Python" in job.description


def test_arbeitnow_normalize():
    job = arbeitnow.normalize({
        "title": "Backend Dev", "company_name": "Delta", "location": "Munich",
        "remote": True, "description": "<p>Go services</p>", "url": "https://a",
        "created_at": 1754006400, "slug": "s", "tags": [], "job_types": [],
    })
    assert job.remote is True and "Go services" in job.description


# ---------------- cold-email compliance ----------------

def test_opt_out_enforced_even_if_model_forgets():
    body = "Hello Ms. Example,\n\nI admire Acme.\n\nBest regards,\nNilabh Pandey"
    fixed = _ensure_compliance(body, "Nilabh Pandey")
    assert OPT_OUT_LINE.split(",")[0] in fixed
    assert fixed.rstrip().endswith("Nilabh Pandey")


# ---------------- API boots ----------------

def test_health_and_sources_status():
    client = TestClient(fastapi_app)
    assert client.get("/health").json()["ok"] is True
    payload = client.get("/sources/status").json()
    names = {s["name"] for s in payload["sources"]}
    assert {"adzuna", "jsearch", "jooble", "arbeitnow", "careerjet"} <= names
    # Arbeitnow needs no key and must always be available out of the box.
    arb = next(s for s in payload["sources"] if s["name"] == "arbeitnow")
    assert arb["configured"] is True


def test_no_submit_or_send_endpoints_exist():
    """Guardrail test for non-negotiable #1: the API surface contains no
    route that submits an application or sends an email."""
    # The OpenAPI schema is the authoritative public surface across
    # FastAPI versions (app.routes hides included-router internals).
    paths = set(fastapi_app.openapi()["paths"].keys())
    assert not any("send" in p for p in paths)
    assert not any(p.endswith("/submit") for p in paths)
    assert "/applications/{app_id}/mark-submitted" in paths  # user records it


# ---------------- LLM provider resolution ----------------

def test_llm_auto_picks_first_free_provider_with_fallbacks(monkeypatch):
    from app.config import settings as cfg
    from app.llm import client

    monkeypatch.setattr(cfg, "llm_provider", "auto")
    monkeypatch.setattr(cfg, "llm_fallbacks", "")
    monkeypatch.setattr(cfg, "anthropic_api_key", "")
    monkeypatch.setattr(cfg, "gemini_api_key", "g-key")
    monkeypatch.setattr(cfg, "groq_api_key", "q-key")
    monkeypatch.setattr(cfg, "openrouter_api_key", "")
    monkeypatch.setattr(cfg, "llm_base_url", "")
    monkeypatch.setattr(cfg, "ollama_model", "llama3.1:8b")
    assert client.resolve_chain() == ["gemini", "groq", "ollama"]


def test_llm_unconfigured_raises_helpful_error(monkeypatch):
    from app.config import settings as cfg
    from app.llm import client

    for field in ["anthropic_api_key", "gemini_api_key", "groq_api_key",
                  "openrouter_api_key", "llm_base_url", "ollama_model"]:
        monkeypatch.setattr(cfg, field, "")
    monkeypatch.setattr(cfg, "llm_provider", "auto")
    with pytest.raises(client.LLMNotConfigured):
        client.get_llm()
