"""LangGraph node implementations wired to real agents, RAG, PostgreSQL, and MongoDB."""

from __future__ import annotations

from typing import Any, Callable

from src.agents.calling_agent import run_calling_agent
from src.agents.decision_agent import get_terminal_agent_reply, run_decision_agent
from src.agents.detail_agent import run_detail_agent
from src.config import Settings
from src.db.mongo_repo import MongoRepository
from src.db.postgres_repo import PostgresRepository
from src.graph.state import CallAgentState
from src.prompts.calling_prompts import CALLING_GREETING, REPLY_DND_CONFIRMED, REPLY_EMERGENCY
from src.rag.retriever import FAQRagService
from src.schemas.models import ExtractedVisitDetails


def _append_path(state: CallAgentState, node_name: str) -> list[str]:
    return [*state.get("graph_path", []), node_name]


def build_nodes(
    *,
    settings: Settings,
    pg: PostgresRepository,
    mongo: MongoRepository,
    rag: FAQRagService,
) -> dict[str, Callable[[CallAgentState], dict[str, Any]]]:
    """Create stateful LangGraph nodes sharing DB and RAG dependencies."""

    def calling_agent_node(state: CallAgentState) -> dict[str, Any]:
        visit = pg.get_visit_context(state["visit_id"])
        result = run_calling_agent(
            visit=visit,
            call_id=state["call_id"],
            dtmf_sequence=state.get("dtmf_sequence", []),
            initial_text=state.get("customer_reply_text") or None,
            pg=pg,
            settings=settings,
        )
        return {
            "visit": visit,
            "customer_id": visit["customer_id"],
            "call_outcome": result["call_outcome"],
            "dtmf_key": result["dtmf_key"],
            "attempts": result["attempts"],
            "last_agent_reply": result["agent_reply"],
            "turns": result["turns"],
            "graph_path": _append_path(state, "calling_agent"),
        }

    def detail_agent_node(state: CallAgentState) -> dict[str, Any]:
        raw_text = state.get("customer_reply_text", "").strip()
        visit = state["visit"]
        turns = list(state.get("turns", []))
        turns.append({"role": "customer", "text": raw_text})

        extracted, source, model_name = run_detail_agent(
            raw_text=raw_text,
            visit=visit,
            dtmf_key=state.get("dtmf_key"),
            settings=settings,
            allow_offline_fallback=bool(state.get("allow_offline_fallback", False)),
        )
        extracted_dict = extracted.model_dump()

        # Persist extracted JSON to MongoDB immediately.
        mongo.save_extracted_json(
            call_id=state["call_id"],
            visit_id=state["visit_id"],
            customer_id=visit["customer_id"],
            extracted=extracted_dict,
            extraction_source=source,
            model_name=model_name,
            test_case=state.get("test_case"),
        )

        # Log verbal override / emergency / DND response in PostgreSQL call_responses too!
        if extracted.do_not_call:
            turns.append({"role": "agent", "text": REPLY_DND_CONFIRMED})
            pg.log_call_response(
                call_id=state["call_id"],
                visit_id=state["visit_id"],
                customer_id=visit["customer_id"],
                attempt_number=state.get("attempts", 1) + 1,
                prompt_text="Follow-up details request",
                dtmf_key=state.get("dtmf_key"),
                raw_text=raw_text,
                outcome="dnd",
                agent_reply=REPLY_DND_CONFIRMED,
                decision_reason="Customer requested Do-Not-Call during follow-up.",
            )
        elif extracted.safety_hazard:
            turns.append({"role": "agent", "text": REPLY_EMERGENCY})
            pg.log_call_response(
                call_id=state["call_id"],
                visit_id=state["visit_id"],
                customer_id=visit["customer_id"],
                attempt_number=state.get("attempts", 1) + 1,
                prompt_text="Follow-up details request",
                dtmf_key=state.get("dtmf_key"),
                raw_text=raw_text,
                outcome="human_handoff",
                agent_reply=REPLY_EMERGENCY,
                decision_reason="Safety hazard detected; escalated immediately.",
            )
        elif extracted.intent_override == "cancel" and extracted.contradicts_initial_dtmf:
            pg.log_call_response(
                call_id=state["call_id"],
                visit_id=state["visit_id"],
                customer_id=visit["customer_id"],
                attempt_number=state.get("attempts", 1) + 1,
                prompt_text="Follow-up details request",
                dtmf_key=state.get("dtmf_key"),
                raw_text=raw_text,
                outcome="override_cancel",
                agent_reply="Understood — cancelling tomorrow's visit based on your update.",
                decision_reason="Customer contradicted initial DTMF '1' and cancelled verbally.",
            )

        return {
            "turns": turns,
            "extracted_details": extracted_dict,
            "extraction_source": source,
            "model_name": model_name,
            "graph_path": _append_path(state, "detail_agent"),
        }

    def rag_qa_node(state: CallAgentState) -> dict[str, Any]:
        details = state.get("extracted_details") or {}
        question = str(details.get("customer_question") or "").strip()
        use_llm = not bool(state.get("allow_offline_fallback")) or settings.has_openrouter_key
        rag_res = rag.answer_question(question, use_llm=use_llm)

        turns = list(state.get("turns", []))
        turns.append(
            {
                "role": "agent",
                "text": rag_res.answer,
                "rag_used": True,
                "rag_grounded": rag_res.is_grounded,
                "rag_source": rag_res.source_section,
                "rag_score": rag_res.top_score,
            }
        )
        return {
            "turns": turns,
            "rag_used": True,
            "rag_result": {
                "question": rag_res.question,
                "is_grounded": rag_res.is_grounded,
                "answer": rag_res.answer,
                "source_section": rag_res.source_section,
                "top_score": rag_res.top_score,
                "backend": rag_res.backend,
                "reason": rag_res.reason,
                "needs_human": rag_res.needs_human,
                "retrieved_chunks": rag_res.retrieved_chunks,
            },
            "graph_path": _append_path(state, "rag_qa_node"),
        }

    def decision_agent_node(state: CallAgentState) -> dict[str, Any]:
        raw_details = state.get("extracted_details")
        extracted = ExtractedVisitDetails.model_validate(raw_details) if raw_details else None
        outcome = run_decision_agent(
            visit=state["visit"],
            call_outcome=state.get("call_outcome", "no_answer"),
            dtmf_key=state.get("dtmf_key"),
            extracted=extracted,
            rag_result=state.get("rag_result"),
            pg=pg,
        )

        turns = list(state.get("turns", []))
        closing_reply = get_terminal_agent_reply(
            action=outcome.action,
            extracted=extracted,
            rag_result=None,  # RAG answer already appended by rag_qa_node
        )
        if closing_reply and not any(t.get("text") == closing_reply for t in turns):
            turns.append({"role": "agent", "text": closing_reply})

        return {
            "turns": turns,
            "final_action": outcome.action,
            "visit_status": outcome.visit_status,
            "decision_reason": outcome.decision_reason,
            "needs_human": outcome.needs_human,
            "escalation_priority": outcome.escalation_priority,
            "escalation_reason": outcome.escalation_reason,
            "slot_conflict": outcome.slot_conflict,
            "suggested_slots": outcome.suggested_slots or [],
            "assigned_technician_id": outcome.assigned_technician_id,
            "assigned_slot": outcome.assigned_slot,
            "waitlist_id_assigned": outcome.waitlist_id_assigned,
            "waitlist_customer_id": outcome.waitlist_customer_id,
            "graph_path": _append_path(state, "decision_agent"),
        }

    def human_handoff_node(state: CallAgentState) -> dict[str, Any]:
        """Dedicated handoff node creating a structured escalation audit record."""
        visit = state["visit"]
        handoff_msg = (
            f"Escalated to human queue (priority={state.get('escalation_priority') or 'medium'}): "
            f"{state.get('escalation_reason') or state.get('decision_reason')}"
        )
        turns = list(state.get("turns", []))
        turns.append({"role": "system", "event": "human_handoff", "text": handoff_msg})

        # Ensure call_responses records handoff visibility in PostgreSQL as well.
        pg.log_call_response(
            call_id=state["call_id"],
            visit_id=state["visit_id"],
            customer_id=visit["customer_id"],
            attempt_number=state.get("attempts", 1) + 2,
            prompt_text=CALLING_GREETING,
            dtmf_key=state.get("dtmf_key"),
            raw_text=state.get("customer_reply_text") or None,
            outcome="human_handoff",
            agent_reply=handoff_msg,
            decision_reason=state.get("decision_reason"),
        )
        return {
            "turns": turns,
            "graph_path": _append_path(state, "human_handoff_node"),
        }

    def persist_node(state: CallAgentState) -> dict[str, Any]:
        """Save final call transcript and agent decision log into MongoDB."""
        extracted = state.get("extracted_details") or {}
        language = extracted.get("language") or state["visit"].get("preferred_language", "en")
        rag_res = state.get("rag_result") or {}
        final_path = _append_path(state, "persist_node")

        mongo.save_transcript(
            call_id=state["call_id"],
            visit_id=state["visit_id"],
            customer_id=state["visit"]["customer_id"],
            language=language,
            turns=state.get("turns", []),
            outcome=state.get("final_action", state.get("call_outcome", "unknown")),
            test_case=state.get("test_case"),
            metadata={
                "dtmf_key": state.get("dtmf_key"),
                "attempts": state.get("attempts", 1),
                "extraction_source": state.get("extraction_source"),
                "model_name": state.get("model_name"),
            },
        )
        mongo.save_decision_log(
            call_id=state["call_id"],
            visit_id=state["visit_id"],
            customer_id=state["visit"]["customer_id"],
            final_action=state.get("final_action", "unknown"),
            decision_reason=state.get("decision_reason", "Completed."),
            needs_human=bool(state.get("needs_human", False)),
            escalation_priority=state.get("escalation_priority"),
            escalation_reason=state.get("escalation_reason"),
            slot_conflict=bool(state.get("slot_conflict", False)),
            waitlist_backfill_customer_id=state.get("waitlist_customer_id"),
            waitlist_id_assigned=state.get("waitlist_id_assigned"),
            rag_used=bool(state.get("rag_used", False)),
            rag_grounded=rag_res.get("is_grounded") if state.get("rag_used") else None,
            rag_score=rag_res.get("top_score") if state.get("rag_used") else None,
            rag_chunks=rag_res.get("retrieved_chunks") if state.get("rag_used") else None,
            graph_path=final_path,
            test_case=state.get("test_case"),
            extra={
                "suggested_slots": state.get("suggested_slots", []),
                "assigned_technician_id": state.get("assigned_technician_id"),
                "assigned_slot": state.get("assigned_slot"),
                "extraction_source": state.get("extraction_source"),
            },
        )
        return {
            "graph_path": final_path,
            "persisted": True,
        }

    return {
        "calling_agent": calling_agent_node,
        "detail_agent": detail_agent_node,
        "rag_qa_node": rag_qa_node,
        "decision_agent": decision_agent_node,
        "human_handoff_node": human_handoff_node,
        "persist_node": persist_node,
    }
