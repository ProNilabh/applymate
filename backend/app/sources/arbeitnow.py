"""Arbeitnow — verified live at build time (Aug 2026). Fully free public API,
NO key required, so this source works out of the box. Coverage is mostly
Germany/Europe + remote (a UK variant exists at arbeitnow.co.uk). 100 jobs per
page with next/prev pagination; supports ?search= and ?visa_sponsorship=."""
import re
from datetime import datetime, timezone

import requests

from ..schemas import NormalizedJob, SearchParams
from .base import SourceAdapter

_TAG = re.compile(r"<[^>]+>")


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
