# ApplyMate

A human-in-the-loop job & internship application assistant. The machine does the
repetitive work — finding, de-duplicating, ranking, drafting, pre-filling — and
stops at every point that matters. You decide, you edit, you submit.

**Two things this tool can never do, by design:** submit an application, or send
an email. There is no code path for either; a test in the suite fails if one is
ever added.

---

## How the human-in-the-loop flow works

```
search APIs ──▶ found ──▶ ranked ──▶ [YOU select] ──▶ selected ──▶ drafting
                                                                      │
                          needs_review  ◀─────────────────────────────┘
                     [YOU edit / approve / regenerate the letter]
                               │
                        ready_to_submit ──▶ apply co-pilot pre-fills the form
                               │                    │
                               │         needs_human_input / blocked_anti_bot
                               │            [YOU answer flags / clear walls]
                               ▼
                    [YOU click submit on the site] ──▶ mark as submitted
```

Every transition is enforced by a state machine (`app/state_machine.py`).
`ranked` can only move forward through an explicit selection by you. Cover
letters land in an editable box and wait. The apply co-pilot fills what it
confidently can, outlines it green, outlines everything else **orange = needs
you**, and never touches a submit button. The "Review queue" tab is your inbox:
everything waiting on a decision, oldest first, with a plain-language prompt.

## What it deliberately does NOT do

- **No auto-submit.** You review the live form and click submit yourself.
- **No email sending.** Drafts only; you send from your own mail client
  (a `mailto:` shortcut and a Copy button are provided).
- **No LinkedIn / Indeed / ToS-protected scraping.** Sources are official APIs
  only. "Search every site on the internet" is neither achievable nor legal;
  a handful of aggregators covers most real postings.
- **No guessed answers.** Work authorization, salary, notice period, start
  date, EEO questions, consent boxes, and free-text screening questions are
  always flagged back to you — never inferred (your stored work-authorization
  answer is shown as a reminder next to the flag).
- **No bulk cold email.** Outreach is low-volume and personalized: contact
  search is credit-free; revealing each work email is a separate explicit
  click; every draft identifies you as the sender and carries an opt-out line
  (enforced in code, not just in the prompt).

## Job sources — availability verified 2026-08-18

| Source | Status | Free tier | Key |
|---|---|---|---|
| **Arbeitnow** | live | unlimited, **no key needed** | — (works out of the box; Germany/EU + remote focus) |
| **Adzuna** | live | ≈1,000 calls/month | instant at developer.adzuna.com (app id + key) |
| **JSearch** (RapidAPI) | live | ~200 requests/month hard cap | rapidapi.com → JSearch → subscribe Basic |
| **Jooble** | live | free key by email | request form at jooble.org/api/about |
| **Careerjet** | live (v4 API) | free publisher key | careerjet.com/partners — approval takes days |
| Indeed | **no public API** | — | publisher program closed; Indeed listings still surface via JSearch (Google for Jobs) |

Searches run only against sources you've configured; the search report shows
per-source counts and why anything was skipped. Duplicates across sources are
merged (normalized title + company + city) with the source list unioned.

## LLM providers — free options work

ApplyMate needs one LLM for CV parsing, ranking rationales, and letter/email
drafts. Any ONE of these is enough; if you configure several, the extras
become automatic fallbacks when the primary rate-limits (`LLM_PROVIDER=auto`).

| Provider | Cost | Free-tier limits (verified 2026-08-20) | Get a key |
|---|---|---|---|
| **Google Gemini** | free, no card | ~10 req/min, ~250 req/day on 2.5 Flash (Flash-Lite ~1,000/day) | aistudio.google.com |
| **Groq** (Llama 3.3 70B etc.) | free, no card | 30 req/min, ~6k tokens/min, 1,000–14,400 req/day | console.groq.com |
| **OpenRouter** `:free` models | free | 20 req/min, 50 req/day (1,000/day after a one-time $10 top-up) | openrouter.ai |
| **Ollama** (local) | free forever, private | your hardware is the limit | ollama.com, then `ollama pull llama3.1:8b` and set `OLLAMA_MODEL` |
| Any OpenAI-compatible URL | varies | Cerebras / Together / LM Studio / vLLM… | set `LLM_BASE_URL` + `LLM_MODEL` |
| Anthropic | pay-per-use (no free tier) | a full session costs cents to ~½ CHF depending on model | console.anthropic.com |

Free-tier notes: limits shift often — check the provider's page if you hit
429s. On the free tiers your prompts may be used for training (Google states
this explicitly), so prefer Ollama if your CV must stay fully private. A good
zero-cost setup: `GEMINI_API_KEY` + `GROQ_API_KEY`, leave `LLM_PROVIDER=auto`
— Gemini is primary, Groq catches the overflow. Quality-wise, Gemini Flash
and Llama 3.3 70B handle every task here comfortably; very small local models
(≤8B) occasionally need a retry on the strict-JSON CV parse (a repair pass is
built in).

## Other requirements

- **Apollo.io** key only if you want the Outreach tab: Settings → API Keys.
  Note: Apollo API access requires a paid plan above Basic; people **search**
  is credit-free, revealing an email consumes credits. ApplyMate uses the
  `mixed_people/api_search` endpoint (the older `mixed_people/search` returns
  403 on most plans) and never requests personal emails — work emails only.
- Python 3.11+ and Node 20+ (or just Docker).

## Quick start (Docker)

```bash
cp .env.example .env        # add ONE LLM key — free options above work
docker compose up --build
# UI:  http://localhost:5173
# API: http://localhost:8000/docs
```

Docker is perfect for search → rank → select → letters → outreach.
**The apply co-pilot is the one exception** — see below.

## Apply co-pilot (run the backend natively for this part)

The co-pilot opens a real, headed Chromium window that you can take over —
that's the whole point (login walls, CAPTCHAs, final review, the submit click).
A Docker container has no display, so in Docker the co-pilot only works
headless (useful for nothing much). For the real flow, run the backend on your
machine:

```bash
cd backend
python -m venv .venv && source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -r requirements.txt
playwright install chromium
cd .. && cp .env.example .env                          # HEADLESS=false (default)
cd backend && uvicorn app.main:app --reload
```

and the frontend in a second terminal:

```bash
cd frontend
npm install
npm run dev        # http://localhost:5173
```

When a page shows a login or CAPTCHA, the item moves to `blocked_anti_bot`,
you handle it in the open window, then press **"I cleared it — resume
pre-fill"**. Green outline = pre-filled from your profile (verify it). Orange
outline = needs your input. The final submit is always yours; afterwards press
**"I submitted it — record as submitted"**.

## Optional: Prefect orchestration

The API enforces every checkpoint on its own. Prefect adds observability,
retries and scheduling on top, pausing exactly where a human decision is due:

```bash
prefect server start                 # terminal 1 (UI at :4200)
cd backend && python -m app.orchestration.flows    # terminal 2 — example run
```

`intake_and_rank` searches + ranks, then `pause_flow_run()` until you've made
selections in the UI; `materials_flow` drafts letters for selected jobs (where
a letter is warranted), then pauses for your review.

## Tests

```bash
cd backend && python -m pytest tests/ -q
```

23 offline tests, no keys needed: LLM provider auto-detection and fallback order, state-machine checkpoints (nothing can skip
your selection; `submitted` is terminal), cross-source dedupe, cover-letter
inference (EN/DE), per-source normalizers against fixtures, Arbeitnow's
client-side relevance/remote filtering, readable provider-failure messages,
opt-out enforcement, API boot, and a guardrail asserting **no route contains
"send" or ends in "/submit"**.

## Project layout

```
backend/
  app/
    main.py             FastAPI entrypoint
    config.py           env-var settings (nothing hardcoded)
    models.py           SQLModel entities + AppState
    state_machine.py    allowed transitions + audit trail
    schemas.py          strict profile / search / job schemas
    llm/                CV parser, ranker, cover letters, cold emails
    sources/            adzuna, jsearch, jooble, arbeitnow, careerjet adapters
    services/           dedupe, matching, Apollo client, apply co-pilot, PDF
    routers/            profile, search, jobs, applications, contacts, emails
    orchestration/      Prefect flows with human-checkpoint pauses
  tests/                offline smoke tests
frontend/               React + Vite UI (queue-inbox review model)
docker-compose.yml      backend :8000 + frontend :5173
.env.example            every key, with how-to-get-it comments
```

## Notes & limits

- Single-user MVP: one profile, local SQLite in `./data/` (swap
  `DATABASE_URL` for Postgres if you ever need it).
- Adzuna covers ~16–19 countries (UK/EU strongest); Arbeitnow is
  Germany/EU-heavy; JSearch is the broadest. Jooble returns short snippets
  rather than full descriptions.
- Arbeitnow's API accepts `?search=` but ignores it (a nonsense query returns
  the same page as an empty one), and offers no location or remote filter, so
  ApplyMate applies role, keyword, remote and city filtering client-side for
  that source. Expect few results for roles outside its Germany/EU tech-leaning
  inventory — that is the honest answer, not a broken search.
- Secrets live in `.env` only (gitignored). `.env.example` documents each one.
