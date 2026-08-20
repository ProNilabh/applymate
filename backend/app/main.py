"""ApplyMate backend — FastAPI entrypoint.

Human-in-the-loop by design: the machine finds, ranks, drafts, and pre-fills;
the human selects, edits, approves, and submits. No endpoint in this app can
submit an application or send an email.
"""
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import settings
from .db import init_db
from .routers import applications, contacts, emails, jobs, profile, search


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="ApplyMate",
    version="1.0.0",
    description="Human-in-the-loop job & internship application assistant.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_origin, "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(profile.router)
app.include_router(search.router)
app.include_router(jobs.router)
app.include_router(applications.router)
app.include_router(contacts.router)
app.include_router(emails.router)


@app.get("/health")
def health():
    from .llm.client import active_model, resolve_chain

    chain = resolve_chain()
    return {
        "ok": True,
        "llm_configured": bool(chain),
        "llm_provider": chain[0] if chain else None,
        "llm_fallbacks": chain[1:],
        "model": active_model() if chain else None,
    }
