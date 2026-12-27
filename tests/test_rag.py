"""Tests for the FAQ & Price-List RAG pipeline (hit + Case 7 miss/handoff)."""

from __future__ import annotations

from src.config import load_settings
from src.rag.knowledge_base import FAQVectorStore
from src.rag.retriever import FAQRagService


def test_rag_answers_visiting_charge_from_faq() -> None:
    settings = load_settings()
    store = FAQVectorStore(settings)
    rag = FAQRagService(settings=settings, store=store)

    res = rag.answer_question("What is the visiting and inspection charge?", use_llm=False)
    assert res.is_grounded is True
    assert res.needs_human is False
    assert "199" in res.answer


def test_rag_case_7_unknown_repair_cost_escalates_to_human() -> None:
    settings = load_settings()
    store = FAQVectorStore(settings)
    rag = FAQRagService(settings=settings, store=store)

    res = rag.answer_question("How much will the repair cost?", use_llm=False)
    assert res.is_grounded is False
    assert res.needs_human is True
    assert "human" in res.answer.lower()
    assert "don't know" in res.answer.lower()


def test_rag_out_of_scope_question_escalates_to_human() -> None:
    settings = load_settings()
    store = FAQVectorStore(settings)
    rag = FAQRagService(settings=settings, store=store)

    res = rag.answer_question("Do you sell solar inverter batteries for factories?", use_llm=False)
    assert res.is_grounded is False
    assert res.needs_human is True
