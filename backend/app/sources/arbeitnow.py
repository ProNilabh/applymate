"""Arbeitnow — verified live at build time (Aug 2026). Fully free public API,
NO key required, so this source works out of the box. Coverage is mostly
Germany/Europe + remote (a UK variant exists at arbeitnow.co.uk). Paginated
with next/prev.

The API accepts ?search= but IGNORES it — re-verified 2026-08-22: a nonsense
query and an empty query both return the identical full page of 175 newest
jobs. It has no location or remote filter either. Everything the user asked
for therefore has to be applied client-side below; this is the only source
that needs no key, so it is what a new user sees first."""
import re
from datetime import datetime, timezone

import requests

from ..schemas import NormalizedJob, SearchParams
from .base import SourceAdapter

_TAG = re.compile(r"<[^>]+>")


def _query_pattern(params: SearchParams) -> re.Pattern | None:
    """One word-boundary alternation over the role phrase and each keyword.
    None means the caller expressed no preference, so nothing is filtered.

    Two deliberate choices. Word boundaries: a plain substring test matches
    "nurse" inside "nursery" (a childcare benefit) and quietly readmits the
    noise this filter exists to remove. And the role is matched as a whole
    phrase, never split into words — "engineer" on its own matches most of the
    board."""
    terms = [t.strip() for t in [params.role, *params.keywords] if t and t.strip()]
    if not terms:
        return None
    alternation = "|".join(re.escape(t) for t in terms)
    return re.compile(rf"\b(?:{alternation})\b", re.IGNORECASE)


def _matches_query(job: NormalizedJob, pattern: re.Pattern | None) -> bool:
    """Relevance filter for a source whose API returns everything regardless of
    the query. Deliberately permissive (any term, title OR body): the ranker
    scores whatever survives, so the job here is only to drop postings with no
    connection at all to what was asked for."""
    if pattern is None:
        return True
    return bool(pattern.search(f"{job.title} {job.description}"))


def normalize(item: dict) -> NormalizedJob:
    created = item.get("created_at")
    posted = ""
    if isinstance(created, (int, float)):
        posted = datetime.fromtimestamp(created, tz=timezone.utc).strftime("%Y-%m-%d")
    return NormalizedJob(
        title=item.get("title", "") or "",
        company=item.get("company_name", "") or "",
        location=item.get("location", "") or "",
        remote=item.get("remote"),
        description=_TAG.sub(" ", item.get("description", "") or "").strip(),
        url=item.get("url", "") or "",
        source="arbeitnow",
        posted_date=posted,
        raw={"slug": item.get("slug"), "tags": item.get("tags"), "job_types": item.get("job_types")},
    )


class ArbeitnowSource(SourceAdapter):
    name = "arbeitnow"
    note = "Free, no key. Mostly Germany/Europe + remote roles."

    def availability(self) -> tuple[bool, str]:
        return True, ""

    def search(self, params: SearchParams) -> list[NormalizedJob]:
        query = " ".join([params.role] + params.keywords).strip()
        out: list[NormalizedJob] = []
        for page in (1, 2):
            resp = requests.get(
                "https://www.arbeitnow.com/api/job-board-api",
                params={"search": query, "page": page},
                timeout=30,
            )
            resp.raise_for_status()
            data = resp.json().get("data", []) or []
            if not data:
                break
            out.extend(normalize(item) for item in data)
        # ?search= is still sent above in case the API starts honouring it, but
        # it is a no-op today, so relevance has to be enforced here (see
        # _matches_query). Without this the user gets the newest German
        # postings whatever role they searched for.
        pattern = _query_pattern(params)
        out = [j for j in out if _matches_query(j, pattern)]
        # The API has no remote filter either. `remote` is a plain bool here, so
        # "hybrid" is not expressible — treat it like "any" rather than guess.
        if params.remote == "remote":
            out = [j for j in out if j.remote]
        elif params.remote == "onsite":
            out = [j for j in out if not j.remote]
        # The API has no location filter, so filter client-side against the
        # requested cities (keep remote roles when remote is acceptable).
        if params.locations:
            wanted = [loc.city.lower() for loc in params.locations if loc.city]
            keep_remote = params.remote in ("any", "remote", "hybrid")

            def keep(job: NormalizedJob) -> bool:
                loc = (job.location or "").lower()
                if wanted and any(city in loc for city in wanted):
                    return True
                return bool(job.remote) and keep_remote

            out = [j for j in out if keep(j)]
        return out[: params.max_per_source]
