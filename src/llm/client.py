"""LangChain LLM and Embeddings factory configured for OpenRouter.

Uses `langchain-openai`'s OpenAI-compatible clients pointed at OpenRouter's base URL,
so any model listed on OpenRouter works simply by changing `OPENROUTER_MODEL`.
"""

from __future__ import annotations

from typing import Optional

from langchain_openai import ChatOpenAI, OpenAIEmbeddings

from src.config import Settings, load_settings


class MissingAPIKeyError(RuntimeError):
    """Raised when a live OpenRouter call is attempted without OPENROUTER_API_KEY."""


def get_chat_model(
    settings: Optional[Settings] = None,
    *,
    temperature: Optional[float] = None,
    model_override: Optional[str] = None,
) -> ChatOpenAI:
    """Return a LangChain ChatOpenAI instance wired to OpenRouter."""
    cfg = settings or load_settings()
    if not cfg.has_openrouter_key:
        raise MissingAPIKeyError(
            "OPENROUTER_API_KEY is not configured. Copy .env.example to .env and "
            "set your OpenRouter API key before running live LLM calls."
        )

    return ChatOpenAI(
        model=model_override or cfg.openrouter_model,
        api_key=cfg.openrouter_api_key,
        base_url=cfg.openrouter_base_url,
        temperature=cfg.llm_temperature if temperature is None else temperature,
        timeout=cfg.llm_timeout_seconds,
        max_retries=2,
        default_headers={
            "HTTP-Referer": cfg.openrouter_site_url,
            "X-Title": cfg.openrouter_app_name,
        },
    )


def get_embeddings_model(settings: Optional[Settings] = None) -> OpenAIEmbeddings:
    """Return an OpenRouter-compatible OpenAIEmbeddings instance."""
    cfg = settings or load_settings()
    if not cfg.has_openrouter_key:
        raise MissingAPIKeyError(
            "OPENROUTER_API_KEY is required when EMBEDDING_PROVIDER=openrouter."
        )

    return OpenAIEmbeddings(
        model=cfg.openrouter_embedding_model,
        api_key=cfg.openrouter_api_key,
        base_url=cfg.openrouter_base_url,
        default_headers={
            "HTTP-Referer": cfg.openrouter_site_url,
            "X-Title": cfg.openrouter_app_name,
        },
    )
