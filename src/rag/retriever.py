"""Grounded RAG retriever with strict anti-hallucination human handoff."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from src.config import Settings, load_settings
from src.llm.client import MissingAPIKeyError, get_chat_model
from src.prompts.rag_prompts import RAG_QA_PROMPT
from src.rag.knowledge_base import FAQVectorStore, RetrievalHit
from src.schemas.models import RagGroundedAnswer

UNKNOWN_REPAIR_COST_PATTERNS = (
    r"\bhow much\b.*\brepair\b",
    r"\brepair\b.*\bcost\b",
    r"\brepair\b.*\bprice\b",
    r"\bexact\b.*\bcost\b",
    r"\bkitna\b.*\bkharcha\b",
    r"\bkitna\b.*\blagega\b",
    r"कितना\s*खर्चा",
    r"कितना\s*लगेगा",
)

FALLBACK_MESSAGE = (
    "I don't have the exact information for that in my records, "
    "so I'm passing your question to a human agent who will follow up with you."
)

REPAIR_COST_FALLBACK_MESSAGE = (
    "I don't know the exact repair cost until a technician inspects the appliance "
    "(our standard visiting/inspection charge is INR 199, waived if you approve routine servicing). "
    "I'm passing your request to a human agent for assistance."
)


@dataclass
class RagResult:
    question: str
    is_grounded: bool
    answer: str
    source_section: Optional[str]
    top_score: float
    backend: str
    reason: str
    needs_human: bool
    retrieved_chunks: list[dict] = field(default_factory=list)


def _asks_unknown_repair_cost(question: str) -> bool:
    q = question.lower()
    return any(re.search(pat, q) for pat in UNKNOWN_REPAIR_COST_PATTERNS)


class FAQRagService:
    """Answers customer questions strictly from `data/faq_and_pricelist.md`."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        store: Optional[FAQVectorStore] = None,
    ) -> None:
        self.settings = settings or load_settings()
        self.store = store or FAQVectorStore(self.settings)

    def answer_question(
        self,
        question: str,
        *,
        use_llm: bool = True,
    ) -> RagResult:
        hits: list[RetrievalHit] = self.store.search(question)
        serialized_hits = [
            {
                "chunk_id": h.chunk.chunk_id,
                "section_title": h.chunk.section_title,
                "score": h.score,
                "backend": h.backend,
                "excerpt": h.chunk.content[:220],
            }
            for h in hits
        ]
        top_hit = hits[0] if hits else None
        top_score = top_hit.score if top_hit else 0.0
        backend = top_hit.backend if top_hit else self.store.backend

        # Deterministic policy check for unquotable fault-repair cost questions
        # (protects Case 7 even if an LLM tries to speculate a price).
        if _asks_unknown_repair_cost(question):
            return RagResult(
                question=question,
                is_grounded=False,
                answer=REPAIR_COST_FALLBACK_MESSAGE,
                source_section="Important Note on Fault Repair Pricing",
                top_score=top_score,
                backend=backend,
                reason="Exact repair cost is unavailable before inspection; escalated to human.",
                needs_human=True,
                retrieved_chunks=serialized_hits,
            )

        # Low similarity score check -> refuse to guess and escalate to human.
        min_threshold = (
            0.15 if backend == "local_tfidf" else self.settings.rag_min_similarity
        )
        if not top_hit or top_score < min_threshold:
            return RagResult(
                question=question,
                is_grounded=False,
                answer=FALLBACK_MESSAGE,
                source_section=None,
                top_score=top_score,
                backend=backend,
                reason=(
                    f"RAG miss (top score {top_score:.3f} < threshold {min_threshold:.2f}); "
                    "escalated to human."
                ),
                needs_human=True,
                retrieved_chunks=serialized_hits,
            )

        context = "\n\n".join(h.chunk.content for h in hits if h.score >= min_threshold)

        # Grounded LLM synthesis using LangChain structured output.
        if use_llm and self.settings.has_openrouter_key:
            try:
                llm = get_chat_model(self.settings)
                chain = RAG_QA_PROMPT | llm.with_structured_output(RagGroundedAnswer)
                verdict: RagGroundedAnswer = chain.invoke(
                    {"context": context, "question": question}
                )
                return RagResult(
                    question=question,
                    is_grounded=verdict.is_grounded,
                    answer=verdict.answer if verdict.is_grounded else FALLBACK_MESSAGE,
                    source_section=verdict.source_section if verdict.is_grounded else None,
                    top_score=top_score,
                    backend=backend,
                    reason=verdict.reason,
                    needs_human=not verdict.is_grounded,
                    retrieved_chunks=serialized_hits,
                )
            except MissingAPIKeyError:
                pass

        # Deterministic extractive fallback when running offline tests without API key.
        lines = [
            ln.strip()
            for ln in top_hit.chunk.content.splitlines()
            if ln.strip() and not ln.strip().startswith("#")
        ]
        summary = " ".join(lines[:2]) if lines else top_hit.chunk.content
        return RagResult(
            question=question,
            is_grounded=True,
            answer=summary,
            source_section=top_hit.chunk.section_title,
            top_score=top_score,
            backend=backend,
            reason=f"Matched FAQ section '{top_hit.chunk.section_title}' (score {top_score:.3f}).",
            needs_human=False,
            retrieved_chunks=serialized_hits,
        )
