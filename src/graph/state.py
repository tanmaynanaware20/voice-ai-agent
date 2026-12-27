"""Typed LangGraph state shared across Calling, Detail, RAG, Decision, and Handoff nodes."""

from __future__ import annotations

from typing import Any, Optional, TypedDict


class CallAgentState(TypedDict, total=False):
    # Identifiers & simulation inputs
    call_id: str
    visit_id: str
    customer_id: str
    test_case: Optional[str]
    dtmf_sequence: list[Optional[str]]
    customer_reply_text: str
    allow_offline_fallback: bool

    # Visit context loaded from PostgreSQL
    visit: dict[str, Any]

    # Calling Agent outputs
    call_outcome: str
    dtmf_key: Optional[str]
    attempts: int
    last_agent_reply: str

    # Conversation transcript turns (saved to MongoDB call_transcripts)
    turns: list[dict[str, Any]]

    # Detail Agent outputs (validated Pydantic JSON dict)
    extracted_details: Optional[dict[str, Any]]
    extraction_source: Optional[str]
    model_name: Optional[str]

    # RAG QA outputs
    rag_used: bool
    rag_result: Optional[dict[str, Any]]

    # Decision Agent & Human Handoff outputs
    final_action: str
    visit_status: str
    decision_reason: str
    needs_human: bool
    escalation_priority: Optional[str]
    escalation_reason: Optional[str]
    slot_conflict: bool
    suggested_slots: list[str]
    assigned_technician_id: Optional[str]
    assigned_slot: Optional[str]
    waitlist_id_assigned: Optional[str]
    waitlist_customer_id: Optional[str]

    # Trace metadata
    graph_path: list[str]
    persisted: bool
