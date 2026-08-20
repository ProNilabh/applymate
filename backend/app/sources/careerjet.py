"""Careerjet — verified at build time (Aug 2026): the CURRENT API is v4 at
https://search.api.careerjet.net/v4/query with HTTP Basic auth (username =
your publisher API key, password = empty). Keys come from a Careerjet
Publisher account (careerjet.com/partners) — approval is not instant, which
is why this adapter degrades gracefully when unconfigured. The older
public.api.careerjet.net/search?affid=… interface is legacy; we target v4
and fall back defensively on field names shared by both versions."""
import requests

from ..config import settings
from ..schemas import NormalizedJob, SearchParams
from .base import SourceAdapter

_LOCALE_BY_COUNTRY = {
    "ch": "en_CH", "de": "de_DE", "at": "de_AT", "gb": "en_GB", "uk": "en_GB",
    "us": "en_US", "in": "en_IN", "fr": "fr_FR", "it": "it_IT", "es": "es_ES",
    "nl": "nl_NL", "ca": "en_CA", "au": "en_AU", "sg": "en_SG",
}


def normalize(item: dict) -> NormalizedJob:
    salary_min = item.get("salary_min")
    salary_max = item.get("salary_max")
    try:
        salary_min = float(salary_min) if salary_min not in (None, "") else None
        salary_max = float(salary_max) if salary_max not in (None, "") else None
    except (TypeError, ValueError):
        salary_min = salary_max = None
    return NormalizedJob(
        title=item.get("title", "") or "",
        company=item.get("company", "") or "",
        location=item.get("locations") or item.get("location", "") or "",
        description=item.get("description", "") or "",
        url=item.get("url", "") or "",
        source="careerjet",
        salary_min=salary_min,
        salary_max=salary_max,
        salary_currency=(item.get("salary_currency_code") or "") or "",
        posted_date=item.get("date", "") or "",
        raw={"site": item.get("site")},
    )


class CareerjetSource(SourceAdapter):
    name = "careerjet"
    note = "Needs a Careerjet Publisher account (approval takes time)."

    def availability(self) -> tuple[bool, str]:
        if settings.careerjet_api_key:
            return True, ""
        return False, (
            "Set CAREERJET_API_KEY (publisher account at careerjet.com/partners)."
        )

    def search(self, params: SearchParams) -> list[NormalizedJob]:
        keywords = " ".join([params.role] + params.keywords).strip()
        out: list[NormalizedJob] = []
        locations = params.locations or [None]
        for loc in locations:
            cc = (loc.country_code or "").lower() if loc is not None else ""
            query = {
                "keywords": keywords,
                "locale_code": _LOCALE_BY_COUNTRY.get(cc, "en_GB"),
                "pagesize": min(params.max_per_source, 50),
                "page": 1,
                # Careerjet historically requires end-user context; harmless on v4.
                "user_ip": "127.0.0.1",
                "user_agent": "ApplyMate/1.0 (personal job-search assistant)",
            }
            if loc is not None and loc.city:
                query["location"] = loc.city
            resp = requests.get(
                "https://search.api.careerjet.net/v4/query",
                params=query,
                auth=(settings.careerjet_api_key, ""),
                timeout=30,
            )
            resp.raise_for_status()
            payload = resp.json()
            jobs = payload.get("jobs") or payload.get("hits") or []
            for item in jobs:
                out.append(normalize(item))
        return out
