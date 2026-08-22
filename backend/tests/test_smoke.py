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
from app.schemas import SearchParams  # noqa: E402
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


# ---------------- arbeitnow client-side filtering ----------------
# The API accepts ?search= but ignores it (a nonsense query returns the same
# full page as an empty one) and has no location or remote filter, so every
# part of the user's query has to be enforced client-side.

def _arb_raw(title, description="", remote=False, company="X"):
    return {
        "title": title, "company_name": company, "location": "Berlin",
        "remote": remote, "description": description, "url": "https://a",
        "created_at": 1754006400, "slug": "s", "tags": [], "job_types": [],
    }


def test_arbeitnow_relevance_filter_drops_unrelated_roles():
    pattern = arbeitnow._query_pattern(SearchParams(role="Data Analyst", keywords=["python"]))
    assert arbeitnow._matches_query(arbeitnow.normalize(_arb_raw("Senior Data Analyst (m/f/d)")), pattern)
    # matched on a keyword in the body rather than the title
    assert arbeitnow._matches_query(
        arbeitnow.normalize(_arb_raw("ML Engineer", "Strong Python skills")), pattern
    )
    assert not arbeitnow._matches_query(
        arbeitnow.normalize(_arb_raw("Kalkulator:in Ladeinfrastruktur", "Energieinfrastruktur")), pattern
    )


def test_arbeitnow_relevance_respects_word_boundaries():
    """Live regression: searching "Nurse" returned Product Designer roles whose
    perks mention a "nursery", because matching was a bare substring test."""
    pattern = arbeitnow._query_pattern(SearchParams(role="Nurse"))
    assert not arbeitnow._matches_query(
        arbeitnow.normalize(_arb_raw("Senior Product Designer", "On-site nursery for staff")), pattern
    )
    assert arbeitnow._matches_query(
        arbeitnow.normalize(_arb_raw("Registered Nurse (m/f/d)")), pattern
    )


def test_arbeitnow_empty_query_keeps_everything():
    """No role and no keywords means no opinion — don't filter to nothing."""
    pattern = arbeitnow._query_pattern(SearchParams(role=""))
    assert pattern is None
    assert arbeitnow._matches_query(arbeitnow.normalize(_arb_raw("Anything At All")), pattern)


class _FakeResp:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload


def test_arbeitnow_remote_filter_applies_without_a_location(monkeypatch):
    """Regression: `remote` was only honoured inside the `if params.locations`
    branch, so a remote-only search with no city silently returned onsite roles."""
    page1 = {"data": [
        _arb_raw("Data Analyst", company="Onsite Co", remote=False),
        _arb_raw("Data Analyst", company="Remote Co", remote=True),
    ]}

    def fake_get(url, params=None, timeout=None):
        return _FakeResp(page1 if params.get("page") == 1 else {"data": []})

    monkeypatch.setattr(arbeitnow.requests, "get", fake_get)
    src = arbeitnow.ArbeitnowSource()

    assert [j.company for j in src.search(SearchParams(role="Data Analyst", remote="remote"))] == ["Remote Co"]
    assert [j.company for j in src.search(SearchParams(role="Data Analyst", remote="onsite"))] == ["Onsite Co"]
    assert {j.company for j in src.search(SearchParams(role="Data Analyst", remote="any"))} == {"Onsite Co", "Remote Co"}


def test_arbeitnow_search_applies_relevance_end_to_end(monkeypatch):
    page1 = {"data": [
        _arb_raw("Senior Data Analyst (m/f/d)", company="Relevant"),
        _arb_raw("Product Engineer Customisable Furniture", company="Irrelevant"),
    ]}

    def fake_get(url, params=None, timeout=None):
        return _FakeResp(page1 if params.get("page") == 1 else {"data": []})

    monkeypatch.setattr(arbeitnow.requests, "get", fake_get)
    found = arbeitnow.ArbeitnowSource().search(SearchParams(role="Data Analyst"))
    assert [j.company for j in found] == ["Relevant"]


# ---------------- LLM call failures surface readably ----------------

def test_llm_call_failure_is_typed_and_names_the_key_to_fix(monkeypatch):
    """A rejected key used to escape the routers as an opaque HTTP 500."""
    from app.llm import client

    class _Boom:
        def invoke(self, _messages):
            raise RuntimeError(
                "Error code: 401 - {'type': 'authentication_error', "
                "'message': 'API key is invalid.'}"
            )

    monkeypatch.setattr(client, "get_llm", lambda **kw: _Boom())
    monkeypatch.setattr(client, "resolve_chain", lambda: ["gemini"])

    with pytest.raises(client.LLMCallFailed) as err:
        client.complete_text("sys", "user")
    message = str(err.value)
    assert "gemini" in message and "GEMINI_API_KEY" in message
    # the .env-vs-OS-env precedence trap is the actual fix most of the time
    assert "environment variable" in message


def test_llm_rate_limit_message_points_at_fallbacks():
    from app.llm import client

    message = client._call_failed_message(RuntimeError("Error code: 429 rate limit"), ["groq"])
    assert "fallback" in message.lower()


def test_llm_call_failure_still_degrades_ranking_instead_of_erroring():
    """matching.rank_all catches broad exceptions to keep the pipeline alive on
    similarity-only scores; LLMCallFailed must stay inside that net."""
    from app.llm.client import LLMCallFailed

    assert issubclass(LLMCallFailed, Exception)
    assert not issubclass(LLMCallFailed, HTTPException)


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
