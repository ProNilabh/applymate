"""Spec §5: de-duplicate across sources — same role at same company, matched
on normalized title + company + location."""
import re
import unicodedata

_LEGAL_SUFFIXES = {
    "gmbh", "ag", "inc", "ltd", "llc", "sa", "sarl", "sagl", "plc", "co",
    "corp", "corporation", "kg", "ug", "se", "bv", "nv", "oy", "ab", "as",
    "gmbh&co", "limited", "group", "holding",
}


def _slug(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"[^a-z0-9]+", " ", text.lower())
    tokens = [t for t in text.split() if t not in _LEGAL_SUFFIXES]
    return " ".join(tokens).strip()


def _city_token(location: str) -> str:
    # First comma-segment of a location string is almost always the city.
    return _slug((location or "").split(",")[0])


def dedupe_key(title: str, company: str, location: str) -> str:
    return f"{_slug(title)}|{_slug(company)}|{_city_token(location)}"
