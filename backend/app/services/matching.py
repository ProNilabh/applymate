"""Component C (spec §6): embed the CV and each job description, compute
similarity for a first-pass score, then LLM-score each job 0–100 with a
one-line reason. Ranking STOPS at `ranked` — the user selects what advances.

The vector first pass uses TF-IDF cosine similarity: dependency-light, fully
local, and good enough as a prefilter. It is isolated behind prefilter_scores()
so a dense-embedding backend (e.g. sentence-transformers or Voyage) can be
swapped in without touching anything else.
"""
import logging

from sqlmodel import Session, select

from ..llm.client import LLMNotConfigured
from ..llm.ranker import llm_rank
from ..models import Application, AppState, Job, UserProfile, utcnow
from ..schemas import UserProfileData
from ..state_machine import transition

log = logging.getLogger(__name__)


def prefilter_scores(cv_text: str, job_texts: list[str]) -> list[float]:
    """Cosine similarity CV↔job in [0,1]."""
    if not job_texts:
        return []
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.metrics.pairwise import cosine_similarity

    corpus = [cv_text or ""] + [(t or "")[:20000] for t in job_texts]
    matrix = TfidfVectorizer(stop_words="english", max_features=30000).fit_transform(corpus)
    sims = cosine_similarity(matrix[0:1], matrix[1:]).flatten()
    return [float(s) for s in sims]


def rank_all(session: Session) -> dict:
    """Create/refresh an Application (state=ranked) for every Job.
    Returns a summary; the ranked list itself is read from /applications."""
    profile = session.exec(select(UserProfile)).first()
    if not profile or not profile.data:
        raise ValueError("Upload and parse a CV first — ranking needs your profile.")
    profile_data = UserProfileData.model_validate(profile.data)

    jobs = session.exec(select(Job)).all()
    if not jobs:
        return {"ranked": 0, "llm_used": False, "detail": "No jobs in the database yet."}

    # Only (re)rank jobs that don't yet have an application row.
    existing = {
        a.job_id: a for a in session.exec(select(Application)).all()
    }
    todo = [j for j in jobs if j.id not in existing]
    if not todo:
        return {"ranked": 0, "llm_used": False, "detail": "All jobs already ranked."}

    sims = prefilter_scores(
        profile.raw_text, [f"{j.title}\n{j.company}\n{j.description}" for j in todo]
    )

    llm_used = True
    try:
        scored = llm_rank(
            profile_data,
            [
                {
                    "id": j.id,
                    "title": j.title,
                    "company": j.company,
                    "location": j.location,
                    "description": j.description,
                }
                for j in todo
            ],
        )
    except LLMNotConfigured:
        llm_used = False
        scored = {}
    except Exception as exc:  # LLM hiccup: keep pipeline alive on similarity only
        log.warning("LLM ranking failed, falling back to similarity: %s", exc)
        llm_used = False
        scored = {}

    for j, sim in zip(todo, sims):
        if j.id in scored:
            score, reason = scored[j.id]
        else:
            score = round(sim * 100)
            reason = "Similarity-only score (LLM ranking unavailable)."
        app = Application(
            job_id=j.id,
            profile_id=profile.id,
            state=AppState.found,
            prefilter_score=round(sim, 4),
            fit_score=score,
            fit_reason=reason,
            updated_at=utcnow(),
        )
        session.add(app)
        session.commit()
        session.refresh(app)
        transition(session, app, AppState.ranked, note="Ranked by matcher")
        # HUMAN CHECKPOINT (spec §6): the pipeline stops at `ranked`.
        # Nothing drafts or applies until the user explicitly selects.

    return {"ranked": len(todo), "llm_used": llm_used}
