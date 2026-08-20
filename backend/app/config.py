"""Central configuration. Every secret comes from the environment (.env) —
nothing is hardcoded anywhere in this codebase (non-negotiable #6)."""
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # .env is searched in the project root (../.env, matching the README and
    # docker-compose) AND next to the backend (./env) — whichever exists.
    # A backend-local .env wins if both are present.
    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"), env_file_encoding="utf-8", extra="ignore"
    )

    # --- LLM providers (pick any; several have genuinely free tiers) ---
    # "auto" uses the first configured provider in this order:
    #   anthropic → gemini → groq → openrouter → openai_compatible → ollama
    # and automatically uses the OTHER configured ones as fallbacks when the
    # primary errors (e.g. free-tier rate limits). Or set one explicitly.
    llm_provider: str = "auto"
    llm_fallbacks: str = ""  # optional explicit order, e.g. "groq,ollama"

    # Anthropic (paid, pay-per-use)
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-4-6"  # config variable, change freely

    # Google Gemini — free tier at aistudio.google.com (no card needed)
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"

    # Groq — free tier at console.groq.com (no card needed)
    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"

    # OpenRouter — :free models at openrouter.ai (50/day on a fresh account)
    openrouter_api_key: str = ""
    openrouter_model: str = "meta-llama/llama-3.3-70b-instruct:free"

    # Any OpenAI-compatible endpoint (Cerebras, Together, LM Studio, vLLM…)
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = ""

    # Ollama — fully local and free, no key at all (ollama.com)
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = ""  # e.g. "llama3.1:8b" — setting this enables it

    # --- Contact finding ---
    apollo_api_key: str = ""

    # --- Job sources (each optional; adapters self-report availability) ---
    adzuna_app_id: str = ""
    adzuna_app_key: str = ""
    rapidapi_key: str = ""        # JSearch on RapidAPI
    jooble_api_key: str = ""
    careerjet_api_key: str = ""   # Careerjet publisher API key (v4 API)

    # --- App behaviour ---
    database_url: str = "sqlite:///./data/applymate.db"
    data_dir: str = "./data"
    frontend_origin: str = "http://localhost:5173"

    # Apply co-pilot: headed browser is the point (the human finishes the form).
    # headless=true exists only for automated testing of the mapping logic.
    headless: bool = False
    # Optional LLM-assisted mapping of ambiguous form fields (conservative; off by default).
    use_llm_field_mapping: bool = False

    # Ranked jobs below this fit score are flagged as weak matches in the UI.
    fit_weak_threshold: int = 55

    @property
    def uploads_dir(self) -> Path:
        p = Path(self.data_dir) / "uploads"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def generated_dir(self) -> Path:
        p = Path(self.data_dir) / "generated"
        p.mkdir(parents=True, exist_ok=True)
        return p


settings = Settings()
