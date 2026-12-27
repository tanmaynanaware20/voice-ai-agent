"""Central configuration loaded from environment variables (.env).

All secrets (OpenRouter key, LangSmith key, database URIs) are read from the
environment and never hardcoded.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env", override=False)

VALID_SLOTS: tuple[str, ...] = (
    "09:00-11:00",
    "11:00-13:00",
    "14:00-16:00",
    "16:00-18:00",
)

EXACT_CALL_PROMPT = (
    "Press 1 to confirm tomorrow's visit, 2 to cancel, 3 to reschedule."
)


def _get_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    # OpenRouter / LLM
    openrouter_api_key: str
    openrouter_base_url: str
    openrouter_model: str
    openrouter_site_url: str
    openrouter_app_name: str
    llm_temperature: float
    llm_timeout_seconds: int

    # Embeddings / RAG
    embedding_provider: str
    openrouter_embedding_model: str
    rag_min_similarity: float
    rag_top_k: int
    faq_path: Path

    # Databases
    postgres_dsn: str
    mongo_uri: str
    mongo_db_name: str

    # LangSmith
    langsmith_tracing: bool
    langsmith_api_key: str
    langsmith_project: str
    langsmith_endpoint: str

    # Operational policies
    simulation_date: date
    max_invalid_key_retries: int
    max_no_answer_retries: int

    # Data paths
    seed_data_path: Path
    finetune_jsonl_path: Path

    @property
    def has_openrouter_key(self) -> bool:
        key = self.openrouter_api_key.strip()
        return bool(key) and not key.startswith("your_")

    @property
    def has_langsmith_key(self) -> bool:
        key = self.langsmith_api_key.strip()
        return bool(key) and not key.startswith("your_")


def load_settings() -> Settings:
    raw_date = os.getenv("SIMULATION_DATE", "").strip()
    if raw_date:
        sim_date = date.fromisoformat(raw_date)
    else:
        sim_date = date.today() + timedelta(days=1)

    return Settings(
        openrouter_api_key=os.getenv("OPENROUTER_API_KEY", ""),
        openrouter_base_url=os.getenv(
            "OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"
        ),
        openrouter_model=os.getenv("OPENROUTER_MODEL", "openai/gpt-4o-mini"),
        openrouter_site_url=os.getenv("OPENROUTER_SITE_URL", "http://localhost"),
        openrouter_app_name=os.getenv(
            "OPENROUTER_APP_NAME", "voice-ai-repair-agent"
        ),
        llm_temperature=float(os.getenv("LLM_TEMPERATURE", "0.0")),
        llm_timeout_seconds=int(os.getenv("LLM_TIMEOUT_SECONDS", "30")),
        embedding_provider=os.getenv("EMBEDDING_PROVIDER", "openrouter").lower(),
        openrouter_embedding_model=os.getenv(
            "OPENROUTER_EMBEDDING_MODEL", "openai/text-embedding-3-small"
        ),
        rag_min_similarity=float(os.getenv("RAG_MIN_SIMILARITY", "0.35")),
        rag_top_k=int(os.getenv("RAG_TOP_K", "3")),
        faq_path=PROJECT_ROOT / "data" / "faq_and_pricelist.md",
        postgres_dsn=os.getenv(
            "POSTGRES_DSN",
            "postgresql://postgres:postgrespassword@localhost:5432/voice_agent",
        ),
        mongo_uri=os.getenv("MONGO_URI", "mongodb://localhost:27017"),
        mongo_db_name=os.getenv("MONGO_DB_NAME", "voice_agent"),
        langsmith_tracing=_get_bool("LANGSMITH_TRACING", False),
        langsmith_api_key=os.getenv("LANGSMITH_API_KEY", ""),
        langsmith_project=os.getenv(
            "LANGSMITH_PROJECT", "voice-ai-repair-agent"
        ),
        langsmith_endpoint=os.getenv(
            "LANGSMITH_ENDPOINT", "https://api.smith.langchain.com"
        ),
        simulation_date=sim_date,
        max_invalid_key_retries=int(os.getenv("MAX_INVALID_KEY_RETRIES", "2")),
        max_no_answer_retries=int(os.getenv("MAX_NO_ANSWER_RETRIES", "2")),
        seed_data_path=PROJECT_ROOT / "data" / "seed_data.json",
        finetune_jsonl_path=PROJECT_ROOT / "data" / "finetune_samples.jsonl",
    )


def configure_langsmith(settings: Settings) -> bool:
    """Propagate LangSmith tracing flags into environment variables.

    LangChain and LangGraph automatically read LANGSMITH_* variables.
    Returns True only when tracing is enabled AND a key is present.
    """
    if settings.langsmith_tracing and settings.has_langsmith_key:
        os.environ["LANGSMITH_TRACING"] = "true"
        os.environ["LANGCHAIN_TRACING_V2"] = "true"
        os.environ["LANGSMITH_API_KEY"] = settings.langsmith_api_key
        os.environ["LANGCHAIN_API_KEY"] = settings.langsmith_api_key
        os.environ["LANGSMITH_PROJECT"] = settings.langsmith_project
        os.environ["LANGCHAIN_PROJECT"] = settings.langsmith_project
        os.environ["LANGSMITH_ENDPOINT"] = settings.langsmith_endpoint
        os.environ["LANGCHAIN_ENDPOINT"] = settings.langsmith_endpoint
        return True

    os.environ["LANGSMITH_TRACING"] = "false"
    os.environ["LANGCHAIN_TRACING_V2"] = "false"
    return False
