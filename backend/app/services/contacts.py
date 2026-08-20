"""Component F (spec §9): Apollo.io people search + email lookup.

Verified against Apollo's docs at build time (Aug 2026):
- POST /api/v1/mixed_people/api_search — the API-optimized search endpoint.
  (NOT /mixed_people/search, which returns 403 on lower plans.) Search itself
  consumes no credits and returns NO email addresses by design.
- POST /api/v1/people/match — People Enrichment. Reveals the WORK email and
  costs credits, so it only runs when the user clicks "Reveal email" for a
  specific person. We never set reveal_personal_emails: work emails only
  (compliance guardrail, spec §9).
API access requires an Apollo plan that includes it (Basic excludes the API).
"""
import requests

from ..config import settings

_BASE = "https://api.apollo.io/api/v1"


class ApolloError(RuntimeError):
    pass


def _headers() -> dict:
    if not settings.apollo_api_key:
        raise ApolloError("APOLLO_API_KEY is not set. Add it to your .env file.")
    return {
        "X-Api-Key": settings.apollo_api_key,
        "Content-Type": "application/json",
        "Cache-Control": "no-cache",
    }


def _raise_for(resp: requests.Response) -> None:
    if resp.status_code == 401:
        raise ApolloError("Apollo rejected the API key (401). Check APOLLO_API_KEY.")
    if resp.status_code == 403:
        raise ApolloError(
            "Apollo returned 403. Your plan may not include API access to this "
            "endpoint (the API requires a plan above Basic)."
        )
    if resp.status_code == 429:
        raise ApolloError("Apollo rate limit reached. Wait a bit and retry.")
    if not resp.ok:
        raise ApolloError(f"Apollo error {resp.status_code}: {resp.text[:300]}")


def search_people(
    company: str, titles: list[str] | None = None, page: int = 1, per_page: int = 10
) -> list[dict]:
    body: dict = {
        "q_organization_name": company,
        "page": page,
        "per_page": min(per_page, 25),
    }
    if titles:
        body["person_titles"] = titles
    resp = requests.post(
        f"{_BASE}/mixed_people/api_search", headers=_headers(), json=body, timeout=30
    )
    _raise_for(resp)
    people = resp.json().get("people", []) or []
    out = []
    for p in people:
        org = p.get("organization") or {}
        out.append(
            {
                "apollo_id": p.get("id", ""),
                "name": p.get("name", ""),
                "title": p.get("title", ""),
                "company": org.get("name") or company,
                "linkedin_url": p.get("linkedin_url", "") or "",
                # Search never returns emails; status hints whether one exists.
                "email_status": p.get("email_status", "") or "locked",
            }
        )
    return out


def reveal_email(apollo_id: str) -> dict:
    """Explicit, per-person, user-triggered — this call consumes Apollo credits."""
    resp = requests.post(
        f"{_BASE}/people/match",
        headers=_headers(),
        json={"id": apollo_id},  # deliberately no reveal_personal_emails
        timeout=30,
    )
    _raise_for(resp)
    person = resp.json().get("person") or {}
    email = person.get("email") or ""
    status = person.get("email_status") or ""
    confidence = {
        "verified": "high",
        "extrapolated": "medium",
        "guessed": "low",
        "unverified": "low",
    }.get(status, "medium" if email else "low")
    return {"email": email, "email_status": status, "confidence": confidence}
