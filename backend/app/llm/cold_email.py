"""Component F (spec §9): personalized cold emails as ready-to-send DRAFTS.
Nothing in this codebase can send email. Compliance guardrails are enforced
in code, not just prompted: every draft must identify the sender and carry an
opt-out line, and drafting is one-contact-at-a-time by design (no bulk blast).
"""
from ..schemas import UserProfileData
from .client import complete_json
from .ranker import profile_brief

OPT_OUT_LINE = (
    "If you'd prefer not to receive messages from me, just reply and let me "
    "know and I won't contact you again."
)

_SYSTEM = """You draft short, personalized cold outreach emails for a job seeker.

Return ONLY JSON: {"subject": "...", "body": "..."}

Hard rules:
1. Maximum ~160 words in the body. Short paragraphs.
2. Personalized: reference the specific company (and role, if given) and tie
   ONE or TWO concrete points from the candidate's real background to it.
   Never invent facts about the candidate or the company.
3. The email must clearly identify the sender: full name and current
   role/status (from the CV data) appear in the signature.
4. Humble, respectful, concise tone. One modest ask (e.g. a referral pointer,
   or whether an application would be welcome). No pushy sales language.
5. End the body with exactly this opt-out line as the final paragraph before
   the signature:
   "{opt_out}"
6. Plain text. No placeholders. No em-dashes."""


def _ensure_compliance(body: str, sender_name: str) -> str:
    out = body.strip()
    if OPT_OUT_LINE.split(",")[0].lower() not in out.lower():
        # Enforce in code what the prompt requires: opt-out is not optional.
        if sender_name and sender_name in out:
            head, _, tail = out.rpartition(sender_name)
            out = head.rstrip() + "\n\n" + OPT_OUT_LINE + "\n\n" + sender_name + tail
        else:
            out = out + "\n\n" + OPT_OUT_LINE
    if sender_name and sender_name not in out:
        out = out + f"\n\nBest regards,\n{sender_name}"
    return out


def draft_cold_email(
    profile: UserProfileData,
    contact_name: str,
    contact_title: str,
    company: str,
    role_context: str = "",
    angle: str = "",
) -> dict:
    brief = profile_brief(profile)
    user = (
        f"<candidate>\n{brief}\n</candidate>\n\n"
        f"Recipient: {contact_name} ({contact_title}) at {company}.\n"
        + (f"Role context: {role_context}\n" if role_context else "")
        + (f"Angle requested by the candidate: {angle}\n" if angle else "")
        + "\nDraft the email JSON now."
    )
    payload = complete_json(
        _SYSTEM.replace("{opt_out}", OPT_OUT_LINE), user, max_tokens=800, temperature=0.4
    )
    subject = str(payload.get("subject", "")).strip()[:200]
    body = _ensure_compliance(
        str(payload.get("body", "")), profile.personal.full_name or ""
    )
    return {"subject": subject, "body": body}
