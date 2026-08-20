"""Component A (spec §4): raw CV text → strict UserProfileData JSON.
No hand-written regex parsers — the LLM handles the messy variety of CV
formats. Missing fields are surfaced, never guessed."""
from pydantic import ValidationError

from ..schemas import UserProfileData
from .client import complete_json

_SYSTEM = """You extract structured data from CVs/resumes.

Return ONLY a JSON object — no prose, no markdown fences — with exactly this shape:

{
  "personal": {"full_name": str|null, "email": str|null, "phone": str|null,
               "address": str|null, "city": str|null, "country": str|null,
               "links": {"linkedin": str|null, "github": str|null,
                          "website": str|null, "other": [str]}},
  "summary": str|null,
  "skills": [str],
  "work_history": [{"title": str, "company": str, "location": str|null,
                     "start": str|null, "end": str|null, "bullets": [str]}],
  "education": [{"degree": str, "institution": str, "location": str|null,
                  "start": str|null, "end": str|null, "details": [str]}],
  "certifications": [str],
  "languages": [{"language": str, "level": str|null}],
  "work_authorization": [{"country": str, "status": str,
                           "details": str|null, "stated_in_cv": true}]
}

Hard rules:
1. Use null for anything not present in the CV. NEVER invent or infer values.
2. work_authorization is the strictest rule of all: include an entry ONLY if
   the CV explicitly states citizenship, nationality, a visa, or a work
   permit (e.g. "Swiss citizen", "Permit B", "eligible to work in the EU").
   Record exactly what is stated. If nothing explicit is written, return an
   empty list []. Do not treat address or education location as authorization.
3. Keep bullets as written in the CV (light cleanup of whitespace only).
4. Dates stay as strings exactly as written (e.g. "Mar 2023", "2021–2024").
5. Deduplicate skills; keep them short (single skill per entry)."""


def parse_cv_text(raw_text: str) -> tuple[UserProfileData, list[str]]:
    payload = complete_json(
        _SYSTEM,
        f"CV text follows. Extract the JSON.\n\n<cv>\n{raw_text[:60000]}\n</cv>",
        max_tokens=6000,
    )
    try:
        data = UserProfileData.model_validate(payload)
    except ValidationError:
        # One repair pass: show the model its own output + the error.
        payload = complete_json(
            _SYSTEM,
            "Your previous output failed schema validation. Return corrected "
            f"JSON only.\n\nPrevious output:\n{payload}\n\nCV text:\n{raw_text[:60000]}",
            max_tokens=6000,
        )
        data = UserProfileData.model_validate(payload)
    return data, data.missing_required()
