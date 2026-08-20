"""JSearch (OpenWeb Ninja) via RapidAPI — verified live at build time
(Aug 2026). Free Basic plan on RapidAPI is capped at roughly 200 requests per
month (hard cap; sources report 200–500, treat 200 as the safe planning
number). Aggregates Google for Jobs, so listings from Indeed, LinkedIn,
Glassdoor and ZipRecruiter surface here WITHOUT scraping those sites —
this is also the closest legal stand-in for the retired Indeed API."""
import requests

from ..config import settings
from ..schemas import NormalizedJob, SearchParams
from .base import SourceAdapter


def normalize(item: dict) -> NormalizedJob:
    remote = item.get("job_is_remote")
    return NormalizedJob(
        title=item.get("job_title", "") or "",
        company=item.get("employer_name", "") or "",
        location=", ".join(
            p for p in [item.get("job_city"), item.get("job_state"), item.get("job_country")] if p
        ),
        country=(item.get("job_country") or "")[:10],
        remote=bool(remote) if remote is not None else None,
        description=item.get("job_description", "") or "",
        url=item.get("job_apply_link", "") or "",
        source="jsearch",
        salary_min=item.get("job_min_salary"),
        salary_max=item.get("job_max_salary"),
        salary_currency=(item.get("job_salary_currency") or "") or "",
        posted_date=item.get("job_posted_at_datetime_utc", "") or "",
        raw={"job_id": item.get("job_id"), "publisher": item.get("job_publisher")},
    )


class JSearchSource(SourceAdapter):
    name = "jsearch"
    note = (
        "RapidAPI free plan ~200 req/month (hard cap). Covers Google for Jobs "
        "(incl. Indeed/LinkedIn/Glassdoor listings) — plan searches sparingly."
    )

    def availability(self) -> tuple[bool, str]:
        if settings.rapidapi_key:
            return True, ""
        return False, "Set RAPIDAPI_KEY (subscribe to JSearch Basic on rapidapi.com, free)."

    def search(self, params: SearchParams) -> list[NormalizedJob]:
        out: list[NormalizedJob] = []
        queries = []
        base = " ".join([params.role] + params.keywords).strip()
        if params.locations:
            for loc in params.locations:
                q = base
                if loc.city:
                    q += f" in {loc.city}"
                queries.append((q, (loc.country_code or "").lower()))
        else:
            queries.append((base, ""))
        for q, cc in queries:
            request_params = {"query": q, "page": 1, "num_pages": 1, "date_posted": "month"}
            if cc:
                request_params["country"] = cc
            if params.remote == "remote":
                request_params["work_from_home"] = "true"
            resp = requests.get(
                "https://jsearch.p.rapidapi.com/search",
                headers={
                    "X-RapidAPI-Key": settings.rapidapi_key,
                    "X-RapidAPI-Host": "jsearch.p.rapidapi.com",
                },
                params=request_params,
                timeout=30,
            )
            resp.raise_for_status()
            for item in resp.json().get("data", []) or []:
                out.append(normalize(item))
        return out[: params.max_per_source * max(1, len(queries))]
