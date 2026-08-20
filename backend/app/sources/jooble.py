"""Jooble — verified live at build time (Aug 2026). Free API key issued via
the request form at jooble.org/api/about (emailed to you). Auth is the key in
the URL path; searches are POSTs with a JSON body. Response jobs carry an
HTML `snippet` rather than a full description."""
import re

import requests

from ..config import settings
from ..schemas import NormalizedJob, SearchParams
from .base import SourceAdapter

_TAG = re.compile(r"<[^>]+>")


def _strip_html(text: str) -> str:
    return _TAG.sub(" ", text or "").replace("&nbsp;", " ").strip()


def normalize(item: dict) -> NormalizedJob:
    return NormalizedJob(
        title=item.get("title", "") or "",
        company=item.get("company", "") or "",
        location=item.get("location", "") or "",
        description=_strip_html(item.get("snippet", "")),
        url=item.get("link", "") or "",
        source="jooble",
        posted_date=item.get("updated", "") or "",
        raw={
            "id": item.get("id"),
            "type": item.get("type"),
            "salary_text": item.get("salary"),
            "origin": item.get("source"),
        },
    )


class JoobleSource(SourceAdapter):
    name = "jooble"
    note = "Free key via request form. Snippets only (no full descriptions)."

    def availability(self) -> tuple[bool, str]:
        if settings.jooble_api_key:
            return True, ""
        return False, "Set JOOBLE_API_KEY (request a free key at jooble.org/api/about)."

    def search(self, params: SearchParams) -> list[NormalizedJob]:
        keywords = " ".join([params.role] + params.keywords).strip()
        out: list[NormalizedJob] = []
        locations = params.locations or [None]
        for loc in locations:
            body = {
                "keywords": keywords,
                "page": "1",
                "ResultOnPage": str(min(params.max_per_source, 50)),
            }
            if loc is not None and loc.city:
                body["location"] = loc.city
            resp = requests.post(
                f"https://jooble.org/api/{settings.jooble_api_key}",
                json=body,
                timeout=30,
            )
            resp.raise_for_status()
            for item in resp.json().get("jobs", []) or []:
                out.append(normalize(item))
        return out
