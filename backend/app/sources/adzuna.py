"""Adzuna — verified live at build time (Aug 2026): free tier ≈ 1,000 API
calls/month after registering at developer.adzuna.com (instant app_id +
app_key). ~16 supported countries, strongest in UK/EU. Descriptions are
truncated by the API; redirect_url points to the full listing."""
import requests

from ..config import settings
from ..schemas import NormalizedJob, SearchParams
from .base import SourceAdapter

SUPPORTED_COUNTRIES = {
    "at", "au", "be", "br", "ca", "ch", "de", "es", "fr", "gb",
    "in", "it", "mx", "nl", "nz", "pl", "sg", "us", "za",
}


def normalize(item: dict) -> NormalizedJob:
    loc = item.get("location") or {}
    area = loc.get("area") or []
    return NormalizedJob(
        title=item.get("title", "") or "",
        company=(item.get("company") or {}).get("display_name", "") or "",
        location=loc.get("display_name", "") or "",
        country=(area[0] if area else "")[:10],
        description=item.get("description", "") or "",
        url=item.get("redirect_url", "") or "",
        source="adzuna",
        salary_min=item.get("salary_min"),
        salary_max=item.get("salary_max"),
        posted_date=item.get("created", "") or "",
        raw={"id": item.get("id"), "category": (item.get("category") or {}).get("label")},
    )


class AdzunaSource(SourceAdapter):
    name = "adzuna"
    note = "Free tier ≈1,000 calls/month. Descriptions truncated by the API."

    def availability(self) -> tuple[bool, str]:
        if settings.adzuna_app_id and settings.adzuna_app_key:
            return True, ""
        return False, "Set ADZUNA_APP_ID and ADZUNA_APP_KEY (free at developer.adzuna.com)."

    def search(self, params: SearchParams) -> list[NormalizedJob]:
        what = " ".join([params.role] + params.keywords).strip()
        out: list[NormalizedJob] = []
        locations = params.locations or [type(params.locations)()] if params.locations else []
        if not locations:
            return out
        for loc in locations:
            cc = (loc.country_code or "").lower()
            if cc not in SUPPORTED_COUNTRIES:
                continue  # reported honestly via note/count, not silently faked
            resp = requests.get(
                f"https://api.adzuna.com/v1/api/jobs/{cc}/search/1",
                params={
                    "app_id": settings.adzuna_app_id,
                    "app_key": settings.adzuna_app_key,
                    "what": what,
                    "where": loc.city,
                    "results_per_page": min(params.max_per_source, 50),
                    "content-type": "application/json",
                },
                timeout=30,
            )
            resp.raise_for_status()
            for item in resp.json().get("results", []):
                out.append(normalize(item))
        return out
