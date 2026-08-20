"""Component E (spec §8): the apply co-pilot.

Opens the job's application page in a HEADED browser, pre-fills every field it
can confidently map from the UserProfile, attaches the CV and approved cover
letter, visually flags what it could not fill, and then HANDS OFF.

┌─────────────────────────────────────────────────────────────────────────┐
│ THE SYSTEM NEVER CLICKS SUBMIT. There is no code path in this module    │
│ (or anywhere in ApplyMate) that submits a form or presses an apply      │
│ button. The user reviews the prepared form in the live browser window,  │
│ fixes flagged fields, and submits it themselves. Fully-automatic        │
│ submission is deliberately out of scope for legal/ToS/anti-bot reasons  │
│ (non-negotiable #1) — do not add it.                                    │
└─────────────────────────────────────────────────────────────────────────┘

Architecture note: Playwright's sync API is bound to the thread that created
it, so each application gets a dedicated worker thread (CopilotSession) that
owns the browser and processes commands from a queue: prefill, apply_answers,
resume, close. The browser stays open between commands so the human can take
over at any time (login walls, CAPTCHAs, final review).
"""
import logging
import queue
import threading
from pathlib import Path

from sqlmodel import Session

from ..config import settings
from ..db import engine
from ..models import Application, AppState, Job, UserProfile, utcnow
from ..schemas import UserProfileData
from ..state_machine import TRANSITIONS, transition
from .letter_pdf import letter_to_pdf

log = logging.getLogger(__name__)

# One live browser session per application id.
SESSIONS: dict[int, "CopilotSession"] = {}

# ---------------------------------------------------------------------------
# Field-mapping heuristics
# ---------------------------------------------------------------------------

# Canonical profile fields we are CONFIDENT about auto-filling.
SAFE_SYNONYMS: dict[str, list[str]] = {
    "first_name": ["first name", "firstname", "given name", "vorname", "prénom", "prenom"],
    "last_name": ["last name", "lastname", "surname", "family name", "nachname", "nom"],
    "full_name": ["full name", "your name", "complete name"],
    "email": ["email", "e-mail", "mail address"],
    "phone": ["phone", "mobile", "telephone", "telefon", "handy", "contact number"],
    "address": ["street", "address line", "adresse", "strasse", "straße"],
    "city": ["city", "town", "ort", "stadt", "ville"],
    "postal_code": ["postal code", "zip", "plz", "postcode", "postleitzahl"],
    "country": ["country", "land", "pays", "nation"],
    "linkedin": ["linkedin"],
    "github": ["github"],
    "website": ["website", "portfolio", "personal site", "webseite", "homepage"],
    "current_title": ["current title", "current position", "job title", "aktuelle position"],
    "current_company": ["current company", "current employer", "aktueller arbeitgeber"],
}

# Anything matching these is NEVER auto-filled from heuristics — it is either
# a fact only the user knows, a judgement call, or a sensitive question.
FLAG_TOKENS: list[tuple[str, str]] = [
    ("salary", "Desired/expected salary is your call — not in the CV."),
    ("compensation", "Compensation expectations are your call."),
    ("notice", "Notice period is a fact only you know."),
    ("start date", "Earliest start date is a fact only you know."),
    ("available", "Availability is a fact only you know."),
    ("sponsor", "Work authorization/sponsorship — confirm the exact option yourself."),
    ("visa", "Work authorization/visa — confirm the exact option yourself."),
    ("authoriz", "Work authorization — confirm the exact option yourself."),
    ("work permit", "Work authorization — confirm the exact option yourself."),
    ("arbeitsbewilligung", "Work authorization — confirm the exact option yourself."),
    ("gender", "Demographic/EEO question — answer it yourself (or decline)."),
    ("race", "Demographic/EEO question — answer it yourself (or decline)."),
    ("ethnicit", "Demographic/EEO question — answer it yourself (or decline)."),
    ("disability", "Demographic/EEO question — answer it yourself (or decline)."),
    ("veteran", "Demographic/EEO question — answer it yourself (or decline)."),
    ("how did you hear", "Referral source — answer it yourself."),
    ("referr", "Referral question — answer it yourself."),
    ("agree", "Consent is yours to give — tick it yourself."),
    ("consent", "Consent is yours to give — tick it yourself."),
    ("terms", "Consent is yours to give — tick it yourself."),
    ("privacy", "Consent is yours to give — tick it yourself."),
    ("why ", "Custom screening question — your words, not the machine's."),
    ("describe", "Custom screening question — your words, not the machine's."),
    ("tell us", "Custom screening question — your words, not the machine's."),
]

RESUME_FILE_TOKENS = ["resume", "cv", "lebenslauf", "curriculum"]
COVER_FILE_TOKENS = ["cover", "anschreiben", "motivation", "begleitschreiben"]

_DISCOVER_JS = r"""
() => {
  const els = Array.from(document.querySelectorAll('input, textarea, select'));
  const out = [];
  let i = 0;
  const visible = (el) => {
    const r = el.getBoundingClientRect();
    const st = window.getComputedStyle(el);
    return r.width > 0 && r.height > 0 && st.visibility !== 'hidden' && st.display !== 'none';
  };
  for (const el of els) {
    const tag = el.tagName.toLowerCase();
    const type = (el.getAttribute('type') || (tag === 'textarea' ? 'textarea' : tag === 'select' ? 'select' : 'text')).toLowerCase();
    if (['hidden', 'submit', 'button', 'image', 'reset'].includes(type)) continue;
    if (type !== 'file' && !visible(el)) continue;
    const amId = 'am-' + (i++);
    el.setAttribute('data-am-id', amId);
    let label = '';
    try {
      if (el.labels && el.labels.length) label = el.labels[0].innerText;
      if (!label && el.id) {
        const l = document.querySelector('label[for="' + CSS.escape(el.id) + '"]');
        if (l) label = l.innerText;
      }
      if (!label) label = el.getAttribute('aria-label') || '';
      if (!label) {
        const wrap = el.closest('label');
        if (wrap) label = wrap.innerText;
      }
      if (!label) {
        const prev = el.previousElementSibling;
        if (prev && ['LABEL','SPAN','P','DIV'].includes(prev.tagName) && prev.innerText.length < 120) {
          label = prev.innerText;
        }
      }
    } catch (e) { /* keep going */ }
    out.push({
      amId,
      tag,
      type,
      name: el.getAttribute('name') || '',
      id: el.id || '',
      placeholder: el.getAttribute('placeholder') || '',
      label: (label || '').replace(/\s+/g, ' ').trim().slice(0, 200),
      required: !!el.required,
      accept: el.getAttribute('accept') || '',
      options: tag === 'select'
        ? Array.from(el.options).map(o => o.text.trim()).slice(0, 120)
        : null,
    });
  }
  return out;
}
"""

_WALL_JS = r"""
() => {
  const hasPw = !!document.querySelector('input[type="password"]');
  const capSel = 'iframe[src*="recaptcha"], iframe[src*="hcaptcha"], iframe[src*="turnstile"], iframe[src*="captcha"], [class*="captcha" i], #captcha';
  const hasCaptcha = !!document.querySelector(capSel);
  const bodyText = (document.body ? document.body.innerText : '').toLowerCase();
  const challenge = ['verify you are human', 'unusual traffic', 'checking your browser',
                     'are you a robot', 'access denied'].some(t => bodyText.includes(t));
  return { hasPw, hasCaptcha, challenge };
}
"""

_HIGHLIGHT_JS = r"""
(payload) => {
  const style = (amId, css, title) => {
    const el = document.querySelector('[data-am-id="' + amId + '"]');
    if (!el) return;
    Object.assign(el.style, css);
    if (title) el.title = title;
  };
  for (const amId of payload.filled) {
    style(amId, { outline: '2px solid rgba(20,128,74,.55)', outlineOffset: '1px' },
          'ApplyMate: pre-filled from your profile — please verify');
  }
  for (const amId of payload.flagged) {
    style(amId, { outline: '3px solid #E8842B', outlineOffset: '2px',
                  boxShadow: '0 0 0 4px rgba(232,132,43,.18)' },
          'ApplyMate: needs YOUR input');
  }
  const first = payload.flagged[0] || payload.filled[0];
  if (first) {
    const el = document.querySelector('[data-am-id="' + first + '"]');
    if (el && el.scrollIntoView) el.scrollIntoView({ behavior: 'smooth', block: 'center' });
  }
}
"""


def _flatten_profile(data: UserProfileData) -> dict[str, str]:
    p = data.personal
    full = (p.full_name or "").strip()
    parts = full.split()
    first = parts[0] if parts else ""
    last = " ".join(parts[1:]) if len(parts) > 1 else ""
    current = data.work_history[0] if data.work_history else None
    return {
        "first_name": first,
        "last_name": last,
        "full_name": full,
        "email": p.email or "",
        "phone": p.phone or "",
        "address": p.address or "",
        "city": p.city or "",
        "postal_code": "",
        "country": p.country or "",
        "linkedin": p.links.linkedin or "",
        "github": p.links.github or "",
        "website": p.links.website or "",
        "current_title": current.title if current else "",
        "current_company": current.company if current else "",
    }


def _haystack(field: dict) -> str:
    return " ".join(
        [field.get("label", ""), field.get("name", ""), field.get("placeholder", ""), field.get("id", "")]
    ).lower()


def _match_flag(hay: str) -> str | None:
    for token, reason in FLAG_TOKENS:
        if token in hay:
            return reason
    return None


def _match_safe(hay: str) -> str | None:
    # Longest-synonym-first so "first name" wins over generic overlaps.
    best: tuple[int, str] | None = None
    for field, synonyms in SAFE_SYNONYMS.items():
        for syn in synonyms:
            if syn in hay and (best is None or len(syn) > best[0]):
                best = (len(syn), field)
    return best[1] if best else None


def _work_auth_hint(hay: str, data: UserProfileData) -> str:
    """We never auto-answer authorization questions (polarity traps: 'Do you
    REQUIRE sponsorship?' vs 'Are you AUTHORIZED?'). Instead the flag reason
    carries the user's own stored answer as a reminder (non-negotiable #3)."""
    for auth in data.work_authorization:
        if auth.country and auth.country.lower() in hay:
            return f" Your stored answer for {auth.country}: {auth.status}."
    if data.work_authorization:
        stored = "; ".join(f"{a.country}: {a.status}" for a in data.work_authorization)
        return f" Your stored answers: {stored}."
    return " No work authorization stored yet — set it on the Profile page."


class CopilotSession(threading.Thread):
    def __init__(self, application_id: int):
        super().__init__(daemon=True, name=f"copilot-{application_id}")
        self.application_id = application_id
        self.commands: "queue.Queue[tuple[str, dict | None]]" = queue.Queue()
        self.status = "starting"
        self.error = ""
        self.open = True

    @property
    def browser_open(self) -> bool:
        return self.open and self.is_alive()

    def send(self, command: str, payload: dict | None = None) -> None:
        self.commands.put((command, payload))

    # ---- lifecycle -------------------------------------------------------

    def run(self) -> None:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self._fail(
                "Playwright is not installed. Run: pip install playwright && playwright install chromium"
            )
            return

        with Session(engine) as db:
            app = db.get(Application, self.application_id)
            job = db.get(Job, app.job_id) if app else None
            profile = db.get(UserProfile, app.profile_id) if app else None
        if not app or not job or not profile:
            self._fail("Application, job, or profile not found.")
            return
        if not (job.url or "").startswith(("http://", "https://")):
            self._fail("This job has no usable application URL.")
            return

        try:
            with sync_playwright() as p:
                self.status = "opening browser"
                browser = p.chromium.launch(headless=settings.headless)
                context = browser.new_context(
                    viewport={"width": 1440, "height": 900} if settings.headless else None,
                    no_viewport=not settings.headless,
                )
                page = context.new_page()
                self.status = "loading application page"
                page.goto(job.url, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(2500)  # let JS-heavy forms render
                self.status = "page loaded"

                while self.open:
                    try:
                        cmd, payload = self.commands.get(timeout=1.0)
                    except queue.Empty:
                        if page.is_closed():
                            self.status = "browser closed by user"
                            break
                        continue
                    if cmd == "close":
                        break
                    if page.is_closed():
                        self.status = "browser closed by user"
                        break
                    if cmd in ("prefill", "resume"):
                        page.wait_for_timeout(1000)
                        self._handle_prefill(page)
                    elif cmd == "apply_answers":
                        self._handle_answers(page, payload or {})
                browser.close()
        except Exception as exc:  # noqa: BLE001 — surface anything to the UI
            log.exception("Co-pilot session failed")
            self._fail(str(exc)[:300])
        finally:
            self.open = False
            SESSIONS.pop(self.application_id, None)
            if not self.error and "closed" not in self.status:
                self.status = "session ended"

    def _fail(self, message: str) -> None:
        self.error = message
        self.status = f"error: {message}"
        with Session(engine) as db:
            app = db.get(Application, self.application_id)
            if app:
                app.apply_status = self.status
                app.updated_at = utcnow()
                db.add(app)
                db.commit()

    # ---- state helpers ---------------------------------------------------

    def _set_state(
        self, db: Session, app: Application, target: AppState, note: str, prompt: str
    ) -> None:
        if app.state == target:
            app.human_prompt = prompt
            app.updated_at = utcnow()
            db.add(app)
            db.commit()
            return
        if target in TRANSITIONS.get(app.state, set()):
            transition(db, app, target, note=note, human_prompt=prompt)
        else:
            # Don't crash the worker over an unexpected state; record instead.
            app.human_prompt = prompt
            app.apply_status = f"{note} (state {app.state.value} kept)"
            app.updated_at = utcnow()
            db.add(app)
            db.commit()

    # ---- core: pre-fill --------------------------------------------------

    def _handle_prefill(self, page) -> None:
        with Session(engine) as db:
            app = db.get(Application, self.application_id)
            profile = db.get(UserProfile, app.profile_id)
            data = UserProfileData.model_validate(profile.data or {})

            # 1) Anti-bot / login wall? Hand control to the human (spec §8).
            wall = page.evaluate(_WALL_JS)
            if wall.get("hasCaptcha") or wall.get("challenge") or wall.get("hasPw"):
                reason = (
                    "a CAPTCHA / verification challenge"
                    if wall.get("hasCaptcha") or wall.get("challenge")
                    else "a login or account-creation step"
                )
                self.status = f"blocked: {reason} — take over in the browser window"
                app.apply_status = self.status
                self._set_state(
                    db, app, AppState.blocked_anti_bot,
                    note=f"Co-pilot hit {reason}",
                    prompt=(
                        f"The application page shows {reason}. Complete it in the "
                        "open browser window, then press 'Resume pre-fill' here."
                    ),
                )
                return

            # 2) Discover fields and map them.
            self.status = "scanning form fields"
            fields = page.evaluate(_DISCOVER_JS)
            values = _flatten_profile(data)
            filled: list[dict] = []
            flagged: list[dict] = []
            filled_ids: list[str] = []
            flagged_ids: list[str] = []

            for f in fields:
                hay = _haystack(f)
                am_id = f["amId"]
                locator = page.locator(f'[data-am-id="{am_id}"]')
                ftype, tag = f["type"], f["tag"]

                # 2a) File uploads: CV + approved cover letter.
                if ftype == "file":
                    tokens = hay + " " + (f.get("accept") or "").lower()
                    try:
                        if any(t in tokens for t in COVER_FILE_TOKENS):
                            if app.cover_letter_status == "approved" and app.cover_letter.strip():
                                pdf = letter_to_pdf(app.cover_letter, app.id)
                                locator.set_input_files(str(pdf))
                                filled.append({"amId": am_id, "label": f["label"] or "Cover letter upload",
                                               "value": pdf.name})
                                filled_ids.append(am_id)
                            else:
                                flagged.append({"amId": am_id, "label": f["label"] or "Cover letter upload",
                                                "type": ftype,
                                                "reason": "Wants a cover letter file — approve one first (or attach manually)."})
                                flagged_ids.append(am_id)
                        elif any(t in tokens for t in RESUME_FILE_TOKENS) or "pdf" in tokens:
                            if profile.cv_path and Path(profile.cv_path).exists():
                                locator.set_input_files(profile.cv_path)
                                filled.append({"amId": am_id, "label": f["label"] or "CV upload",
                                               "value": Path(profile.cv_path).name})
                                filled_ids.append(am_id)
                            else:
                                flagged.append({"amId": am_id, "label": f["label"] or "File upload",
                                                "type": ftype,
                                                "reason": "CV file not found on disk — re-upload it on the Profile page."})
                                flagged_ids.append(am_id)
                        else:
                            flagged.append({"amId": am_id, "label": f["label"] or "File upload",
                                            "type": ftype,
                                            "reason": "Unrecognized file field — attach the right document yourself."})
                            flagged_ids.append(am_id)
                    except Exception as exc:  # noqa: BLE001
                        flagged.append({"amId": am_id, "label": f["label"] or "File upload", "type": ftype,
                                        "reason": f"Could not attach automatically ({str(exc)[:80]})."})
                        flagged_ids.append(am_id)
                    continue

                # 2b) Cover-letter TEXT boxes get the approved letter pasted in.
                if tag == "textarea" and any(t in hay for t in ("cover letter", "anschreiben", "motivation")):
                    if app.cover_letter_status == "approved" and app.cover_letter.strip():
                        try:
                            locator.fill(app.cover_letter)
                            filled.append({"amId": am_id, "label": f["label"] or "Cover letter",
                                           "value": "(approved letter pasted)"})
                            filled_ids.append(am_id)
                        except Exception:  # noqa: BLE001
                            flagged.append({"amId": am_id, "label": f["label"] or "Cover letter",
                                            "type": "textarea",
                                            "reason": "Could not paste the letter — paste it manually."})
                            flagged_ids.append(am_id)
                    else:
                        flagged.append({"amId": am_id, "label": f["label"] or "Cover letter",
                                        "type": "textarea",
                                        "reason": "Posting asks for a cover letter here — approve one first."})
                        flagged_ids.append(am_id)
                    continue

                # 2c) Facts only the user knows, sensitive or judgement fields → FLAG.
                flag_reason = _match_flag(hay)
                if flag_reason:
                    if any(t in hay for t in ("sponsor", "visa", "authoriz", "work permit", "arbeitsbewilligung")):
                        flag_reason += _work_auth_hint(hay, data)
                    flagged.append({"amId": am_id,
                                    "label": f["label"] or f["name"] or f["placeholder"] or "(unlabelled)",
                                    "type": ftype, "options": f.get("options"), "reason": flag_reason})
                    flagged_ids.append(am_id)
                    continue

                # 2d) Confident profile fields.
                mapped = _match_safe(hay)
                if ftype == "email" and not mapped:
                    mapped = "email"
                if ftype == "tel" and not mapped:
                    mapped = "phone"
                value = values.get(mapped or "", "")
                if mapped and value:
                    try:
                        if tag == "select":
                            # Only select when an option clearly matches the value.
                            options = f.get("options") or []
                            hit = next(
                                (o for o in options
                                 if value.lower() in o.lower() or o.lower() in value.lower()),
                                None,
                            )
                            if hit:
                                locator.select_option(label=hit)
                                filled.append({"amId": am_id, "label": f["label"] or mapped, "value": hit})
                                filled_ids.append(am_id)
                            elif f.get("required"):
                                flagged.append({"amId": am_id, "label": f["label"] or mapped,
                                                "type": "select", "options": options,
                                                "reason": "No option clearly matched — pick it yourself."})
                                flagged_ids.append(am_id)
                        elif ftype in ("checkbox", "radio"):
                            pass  # never guess toggles
                        else:
                            locator.fill(value)
                            filled.append({"amId": am_id, "label": f["label"] or mapped, "value": value})
                            filled_ids.append(am_id)
                    except Exception:  # noqa: BLE001
                        flagged.append({"amId": am_id, "label": f["label"] or mapped, "type": ftype,
                                        "reason": "Could not fill automatically — enter it yourself."})
                        flagged_ids.append(am_id)
                    continue

                # 2e) Anything else that's required and unmapped → flag it.
                if f.get("required"):
                    flagged.append({"amId": am_id,
                                    "label": f["label"] or f["name"] or f["placeholder"] or "(unlabelled)",
                                    "type": ftype, "options": f.get("options"),
                                    "reason": "Required field the co-pilot couldn't confidently map."})
                    flagged_ids.append(am_id)

            # 2f) Re-apply answers the USER recorded earlier (these are their
            # own words/facts, not the machine's — typing them is mechanical).
            stored = dict(app.human_answers or {})
            if stored and flagged:
                still_flagged: list[dict] = []
                for fd in flagged:
                    ans = stored.get(fd["amId"]) or stored.get(fd.get("label") or "")
                    ok = False
                    if ans and fd.get("type") not in ("file", "checkbox", "radio"):
                        try:
                            loc = page.locator(f'[data-am-id="{fd["amId"]}"]')
                            if fd.get("type") == "select":
                                loc.select_option(label=str(ans))
                            else:
                                loc.fill(str(ans))
                            filled.append({"amId": fd["amId"], "label": fd["label"],
                                           "value": f"{ans} (your saved answer)"})
                            filled_ids.append(fd["amId"])
                            if fd["amId"] in flagged_ids:
                                flagged_ids.remove(fd["amId"])
                            ok = True
                        except Exception:  # noqa: BLE001
                            ok = False
                    if not ok:
                        still_flagged.append(fd)
                flagged = still_flagged

            # 3) Visual flagging in the live page (spec §8: distinct colour).
            try:
                page.evaluate(_HIGHLIGHT_JS, {"filled": filled_ids, "flagged": flagged_ids})
            except Exception:  # cosmetic only  # noqa: BLE001
                pass

            # 4) Persist + route the state.
            app.form_map = filled
            app.flagged_fields = flagged
            if flagged:
                self.status = f"pre-filled {len(filled)} field(s); {len(flagged)} need you"
                app.apply_status = self.status
                self._set_state(
                    db, app, AppState.needs_human_input,
                    note="Pre-fill left flagged fields",
                    prompt=(f"{len(flagged)} field(s) need your answer (orange outline in the "
                            "browser). Answer them there, or record answers here and press "
                            "'Type answers into form'. Then review everything and submit yourself."),
                )
            else:
                self.status = f"pre-filled {len(filled)} field(s); ready for your review"
                app.apply_status = self.status
                self._set_state(
                    db, app, AppState.ready_to_submit,
                    note="Pre-fill complete, nothing flagged",
                    prompt=("Everything mappable is pre-filled. Review the form in the browser, "
                            "make any edits, and CLICK SUBMIT YOURSELF — then mark it submitted here."),
                )
            # HUMAN CHECKPOINT (spec §8): the co-pilot's job ends here, before
            # any submit action. Submission is the user's, always.

    # ---- answers recorded in the UI → typed into flagged fields ----------

    def _handle_answers(self, page, answers: dict) -> None:
        with Session(engine) as db:
            app = db.get(Application, self.application_id)
            typed = 0
            for am_id, value in answers.items():
                if not str(value).strip():
                    continue
                try:
                    locator = page.locator(f'[data-am-id="{am_id}"]')
                    tag = locator.evaluate("el => el.tagName.toLowerCase()")
                    if tag == "select":
                        locator.select_option(label=str(value))
                    else:
                        locator.fill(str(value))
                    typed += 1
                except Exception:  # noqa: BLE001 — leave it flagged
                    continue
            self.status = f"typed {typed} of your answers into the form — review and submit yourself"
            app.apply_status = self.status
            app.updated_at = utcnow()
            db.add(app)
            db.commit()


# ---------------------------------------------------------------------------
# Public API used by the router
# ---------------------------------------------------------------------------

def start_session(application_id: int, url: str | None = None) -> CopilotSession:
    """Ensure a live session exists and return it. The caller sends commands
    (the router sends "prefill" right after). `url` is accepted for interface
    symmetry; the session reads the job URL from the database itself."""
    existing = SESSIONS.get(application_id)
    if existing and existing.browser_open:
        return existing
    session = CopilotSession(application_id)
    SESSIONS[application_id] = session
    session.start()
    return session


def get_session(application_id: int) -> CopilotSession | None:
    return SESSIONS.get(application_id)


def send_command(application_id: int, command: str, payload: dict | None = None) -> bool:
    session = SESSIONS.get(application_id)
    if not session or not session.open or not session.is_alive():
        return False
    session.commands.put((command, payload))
    return True
