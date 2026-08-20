"""Component C (spec §6): LLM assigns each job a fit score (0–100) and a
one-line reason, grounded in the actual CV. Runs in chunks to keep calls
bounded. If the LLM is unavailable, the caller falls back to the similarity
prefilter so the pipeline still works."""
from ..schemas import UserProfileData
from .client import complete_json

_SYSTEM = """You score how well jobs fit a specific candidate.

Return ONLY a JSON array, one object per job, in the same order:
[{"id": <job id as given>, "score": <int 0-100>, "reason": "<one line>"}]

Scoring guide:
- 80–100 strong: core skills and level clearly match.
- 55–79 decent: real overlap, some gaps.
- 30–54 weak: partial overlap or level mismatch (e.g. requires 5y senior exp).
- 0–29 poor: different field or hard blockers.

The reason must be ONE short line, concrete, and start with "Strong:", "Decent:",
"Weak:" or "Poor:" — e.g. "Strong: matches your Python + ML background".
Base it only on the CV summary and job text given. No prose outside the JSON."""


def profile_brief(data: UserProfileData) -> str:
    lines = []
    if data.personal.full_name:
        lines.append(f"Name: {data.personal.full_name}")
    if data.summary:
        lines.append(f"Summary: {data.summary}")
    if data.skills:
        lines.append("Skills: " + ", ".join(data.skills[:40]))
    for w in data.work_history[:4]:
        b = "; ".join(w.bullets[:3])
        lines.append(f"Role: {w.title} at {w.company} ({w.start or ''}–{w.end or ''}). {b}")
    for e in data.education[:3]:
        lines.append(f"Education: {e.degree}, {e.institution} ({e.end or ''})")
    if data.languages:
        lines.append(
            "Languages: "
            + ", ".join(f"{l.language} ({l.level})" if l.level else l.language for l in data.languages)
        )
    return "\n".join(lines)


def llm_rank(
    profile: UserProfileData, jobs: list[dict], chunk_size: int = 8
) -> dict[int, tuple[int, str]]:
    """jobs: [{"id", "title", "company", "location", "description"}] →
    {job_id: (score, reason)}"""
    brief = profile_brief(profile)
    results: dict[int, tuple[int, str]] = {}
    for i in range(0, len(jobs), chunk_size):
        chunk = jobs[i : i + chunk_size]
        job_lines = []
        for j in chunk:
            desc = (j.get("description") or "")[:1200]
            job_lines.append(
                f'<job id="{j["id"]}">\nTitle: {j.get("title","")}\n'
                f'Company: {j.get("company","")}\nLocation: {j.get("location","")}\n'
                f"Description: {desc}\n</job>"
            )
        user = f"<candidate>\n{brief}\n</candidate>\n\n" + "\n\n".join(job_lines)
        payload = complete_json(_SYSTEM, user, max_tokens=2048)
        if isinstance(payload, list):
            for item in payload:
                try:
                    jid = int(item["id"])
                    score = max(0, min(100, int(item["score"])))
                    results[jid] = (score, str(item.get("reason", ""))[:300])
                except (KeyError, TypeError, ValueError):
                    continue
    return results
