"""Component D (spec §7): tailored cover letters grounded in BOTH documents —
real specifics from the job description matched against real bullets from the
CV. A generic letter is worse than none. Output always lands in an editable
box; the AI never has final say on wording."""
import re

from ..schemas import UserProfileData
from .client import complete_text
from .ranker import profile_brief

_SYSTEM = """You draft cover letters for a specific candidate and a specific job.

Non-negotiable grounding rules:
1. Every claim about the candidate must come from the CV data provided.
   NEVER invent experience, numbers, tools, or achievements.
2. Reference at least two real specifics from the job posting (their stack,
   team, product, named responsibilities) and connect each to a real CV bullet.
3. If the hiring manager's name is unknown, open with "Dear Hiring Team,".
4. No placeholders like [X] or {company} — write the actual text.
5. Plain text only (no markdown). Sign off with the candidate's real name.
6. Do not use em-dashes. Vary sentence length naturally.

Length: "short" ≈ 170–230 words, "standard" ≈ 280–350 words.
Tone options: "professional" (default, humble and respectful), "warm",
"direct". Follow the requested tone and length exactly."""

# Signals that a posting expects a cover/motivation letter (used at
# aggregation time to set Job.requires_cover_letter).
COVER_LETTER_PATTERN = re.compile(
    r"cover letter|motivation letter|letter of motivation|motivational letter|"
    r"anschreiben|motivationsschreiben|begleitschreiben|lettre de motivation",
    re.IGNORECASE,
)


def infer_requires_cover_letter(description: str) -> bool:
    return bool(COVER_LETTER_PATTERN.search(description or ""))


def draft_cover_letter(
    profile: UserProfileData,
    job_title: str,
    company: str,
    job_description: str,
    tone: str = "professional",
    length: str = "standard",
    instructions: str = "",
) -> str:
    brief = profile_brief(profile)
    bullets = []
    for w in profile.work_history[:5]:
        for b in w.bullets[:5]:
            bullets.append(f"- [{w.title} @ {w.company}] {b}")
    user = (
        f"Tone: {tone}\nLength: {length}\n"
        + (f"Extra instructions from the candidate: {instructions}\n" if instructions else "")
        + f"\n<candidate>\n{brief}\n\nCV bullets:\n" + "\n".join(bullets[:25])
        + f"\n</candidate>\n\n<job>\nTitle: {job_title}\nCompany: {company}\n"
        f"Description:\n{(job_description or '')[:6000]}\n</job>\n\n"
        "Write the cover letter now (plain text, ready to paste)."
    )
    return complete_text(_SYSTEM, user, max_tokens=1200, temperature=0.4)
