"""LLM layer (spec §2): LangChain, provider-agnostic.

Anthropic is one option; the free-tier providers (Gemini, Groq, OpenRouter's
:free models, any OpenAI-compatible server, or a fully local Ollama) are
first-class citizens. With LLM_PROVIDER=auto the first configured provider is
primary and every other configured one becomes an automatic fallback — handy
when a free tier rate-limits mid-run.

Only this module knows about providers; the parser/ranker/drafters just call
complete_text() / complete_json().
"""
import json
import re
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from ..config import settings


class LLMNotConfigured(RuntimeError):
    pass


class LLMCallFailed(RuntimeError):
    """A provider IS configured but the call to it failed — bad key, rate
    limit, provider outage. Distinct from LLMNotConfigured because the fix is
    different, and because the raw provider exception otherwise escapes the
    routers as an opaque 500."""


# Provider order for "auto" (first configured wins; the rest are fallbacks).
PROVIDER_ORDER = ["anthropic", "gemini", "groq", "openrouter", "openai_compatible", "ollama"]

# Which setting to point the user at when a provider rejects the credentials.
PROVIDER_ENV_VAR = {
    "anthropic": "ANTHROPIC_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "groq": "GROQ_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "openai_compatible": "LLM_BASE_URL / LLM_API_KEY",
    "ollama": "OLLAMA_BASE_URL / OLLAMA_MODEL",
}


def _is_configured(name: str) -> bool:
    return {
        "anthropic": bool(settings.anthropic_api_key),
        "gemini": bool(settings.gemini_api_key),
        "groq": bool(settings.groq_api_key),
        "openrouter": bool(settings.openrouter_api_key),
        "openai_compatible": bool(settings.llm_base_url and settings.llm_model),
        "ollama": bool(settings.ollama_model),
    }.get(name, False)


def resolve_chain() -> list[str]:
    """Primary provider first, then fallbacks. Pure logic, no SDK imports —
    safe to call anywhere (health endpoint, tests)."""
    explicit = settings.llm_provider.strip().lower()
    if explicit and explicit != "auto":
        if not _is_configured(explicit):
            return []
        chain = [explicit]
    else:
        chain = [p for p in PROVIDER_ORDER if _is_configured(p)][:1]
    if not chain:
        return []

    if settings.llm_fallbacks.strip():
        wanted = [p.strip().lower() for p in settings.llm_fallbacks.split(",")]
        extras = [p for p in wanted if _is_configured(p) and p not in chain]
    else:  # auto-fallback to every other configured provider, in order
        extras = [p for p in PROVIDER_ORDER if _is_configured(p) and p not in chain]
    return chain + extras


def _build(name: str, max_tokens: int, temperature: float):
    """Instantiate one provider's chat model. Imports live inside so a missing
    optional package only matters if that provider is actually selected."""
    if name == "anthropic":
        from langchain_anthropic import ChatAnthropic
        return ChatAnthropic(
            model=settings.anthropic_model, api_key=settings.anthropic_api_key,
            max_tokens=max_tokens, temperature=temperature, timeout=120, max_retries=2,
        )
    if name == "gemini":
        from langchain_google_genai import ChatGoogleGenerativeAI
        return ChatGoogleGenerativeAI(
            model=settings.gemini_model, google_api_key=settings.gemini_api_key,
            max_output_tokens=max_tokens, temperature=temperature, timeout=120, max_retries=2,
        )
    if name == "groq":
        from langchain_groq import ChatGroq
        return ChatGroq(
            model=settings.groq_model, api_key=settings.groq_api_key,
            max_tokens=max_tokens, temperature=temperature, timeout=120, max_retries=2,
        )
    if name == "openrouter":
        from langchain_openai import ChatOpenAI
        return ChatOpenAI(
            model=settings.openrouter_model, api_key=settings.openrouter_api_key,
            base_url="https://openrouter.ai/api/v1",
            max_tokens=max_tokens, temperature=temperature, timeout=120, max_retries=2,
        )
    if name == "openai_compatible":
        from langchain_openai import ChatOpenAI
        return ChatOpenAI(
            model=settings.llm_model, api_key=settings.llm_api_key or "not-needed",
            base_url=settings.llm_base_url,
            max_tokens=max_tokens, temperature=temperature, timeout=120, max_retries=2,
        )
    if name == "ollama":
        from langchain_ollama import ChatOllama
        return ChatOllama(
            model=settings.ollama_model, base_url=settings.ollama_base_url,
            num_predict=max_tokens, temperature=temperature,
        )
    raise LLMNotConfigured(f"Unknown LLM provider '{name}'.")


def get_llm(max_tokens: int = 2048, temperature: float = 0.2):
    chain = resolve_chain()
    if not chain:
        raise LLMNotConfigured(
            "No LLM is configured. Set one of these in .env — free options first: "
            "GEMINI_API_KEY (aistudio.google.com, free), GROQ_API_KEY "
            "(console.groq.com, free), OPENROUTER_API_KEY (openrouter.ai :free "
            "models), OLLAMA_MODEL (fully local via ollama.com), any "
            "OpenAI-compatible LLM_BASE_URL + LLM_MODEL, or ANTHROPIC_API_KEY "
            "(paid). See README → 'LLM providers'."
        )
    primary = _build(chain[0], max_tokens, temperature)
    fallbacks = [_build(name, max_tokens, temperature) for name in chain[1:]]
    return primary.with_fallbacks(fallbacks) if fallbacks else primary


def _content_to_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(block.get("text", ""))
            elif isinstance(block, str):
                parts.append(block)
        return "".join(parts)
    return str(content)


def _call_failed_message(exc: Exception, chain: list[str]) -> str:
    """Turn a provider SDK exception into something a user can act on. With
    fallbacks configured LangChain re-raises the LAST failure, so name the
    whole chain — otherwise the message blames a provider that was only the
    final attempt."""
    detail = str(exc).strip() or exc.__class__.__name__
    lowered = detail.lower()
    tried = ", ".join(chain) or "none"

    if "401" in lowered or "authentication" in lowered or "api key" in lowered:
        keys = " / ".join(PROVIDER_ENV_VAR.get(p, p.upper()) for p in chain)
        hint = (
            f" The credentials were rejected — check {keys}. Note that an OS "
            "environment variable of the same name overrides the value in "
            ".env, so blanking it in .env alone will not take effect."
        )
    elif "429" in lowered or "rate limit" in lowered or "quota" in lowered:
        hint = (
            " That provider is rate-limited or out of quota. Configuring a "
            "second provider makes it an automatic fallback (see README → "
            "'LLM providers')."
        )
    else:
        hint = ""
    return f"LLM call failed (tried: {tried}). {detail[:400]}{hint}"


def complete_text(
    system: str, user: str, max_tokens: int = 2048, temperature: float = 0.2
) -> str:
    llm = get_llm(max_tokens=max_tokens, temperature=temperature)
    try:
        msg = llm.invoke([SystemMessage(content=system), HumanMessage(content=user)])
    except Exception as exc:
        raise LLMCallFailed(_call_failed_message(exc, resolve_chain())) from exc
    return _content_to_text(msg.content).strip()


def _strip_fences(text: str) -> str:
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    if fence:
        return fence.group(1).strip()
    return text


def complete_json(
    system: str, user: str, max_tokens: int = 4096, temperature: float = 0.0
) -> Any:
    """Ask for strict JSON, tolerate fenced output, fail loudly otherwise.
    (Free/smaller models fence or chat around JSON more often than frontier
    ones — the cleanup below plus the callers' repair passes cover that.)"""
    raw = complete_text(system, user, max_tokens=max_tokens, temperature=temperature)
    cleaned = _strip_fences(raw)
    # Fall back to the outermost JSON value if the model added prose around it.
    if not cleaned.startswith(("{", "[")):
        m = re.search(r"[\[{].*[\]}]", cleaned, re.DOTALL)
        if m:
            cleaned = m.group(0)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise ValueError(f"LLM did not return valid JSON: {exc}\n---\n{raw[:800]}")


def active_model(provider: str | None = None) -> str:
    """The model name of a provider (default: the resolved primary)."""
    if provider is None:
        chain = resolve_chain()
        provider = chain[0] if chain else None
    return {
        "anthropic": settings.anthropic_model,
        "gemini": settings.gemini_model,
        "groq": settings.groq_model,
        "openrouter": settings.openrouter_model,
        "openai_compatible": settings.llm_model,
        "ollama": settings.ollama_model,
    }.get(provider or "", "")
