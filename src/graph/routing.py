"""Conditional routing functions for the LangGraph StateGraph."""

from __future__ import annotations

from src.graph.state import CallAgentState


def route_after_calling(state: CallAgentState) -> str:
    outcome = state.get("call_outcome", "no_answer")
    if outcome == "blocked_dnd":
        return "decision_agent"
    if outcome in {"confirmed", "reschedule"} and state.get("customer_reply_text", "").strip():
        return "detail_agent"
    if outcome in {"confirmed", "reschedule"}:
        # Customer confirmed/rescheduled with no extra text yet.
        return "decision_agent"
    # cancelled, wrong_key, no_answer, dnd all proceed directly to decision_agent.
    return "decision_agent"


def route_after_detail(state: CallAgentState) -> str:
    details = state.get("extracted_details") or {}
    if details.get("safety_hazard"):
        return "decision_agent"
    if details.get("do_not_call") or details.get("intent_override") in {"dnd", "cancel"}:
        return "decision_agent"
    if details.get("customer_question"):
        return "rag_qa_node"
    return "decision_agent"


def route_after_decision(state: CallAgentState) -> str:
    if state.get("needs_human"):
        return "human_handoff_node"
    return "persist_node"
