"""Decision Agent: turns call/detail/RAG state into DB schedule actions & 1-line reasons."""

from __future__ import annotations

from typing import Any, Optional

from src.db.postgres_repo import PostgresRepository
from src.prompts.calling_prompts import REPLY_DND_CONFIRMED, REPLY_EMERGENCY
from src.schemas.models import ExtractedVisitDetails
from src.services.scheduler import ScheduleOutcome, SchedulerService


def _one_line(text: str) -> str:
    return " ".join(text.replace("\r", " ").replace("\n", " ").split())[:240]


def run_decision_agent(
    *,
    visit: dict[str, Any],
    call_outcome: str,
    dtmf_key: Optional[str],
    extracted: Optional[ExtractedVisitDetails],
    rag_result: Optional[dict[str, Any]],
    pg: PostgresRepository,
) -> ScheduleOutcome:
    """Decide tomorrow's scheduling action, waitlist backfill, and human handoff."""
    scheduler = SchedulerService(pg)
    visit_id = visit["visit_id"]
    customer_id = visit["customer_id"]

    # 0. Blocked outbound call (already on DND list)
    if call_outcome == "blocked_dnd":
        return ScheduleOutcome(
            action="blocked_dnd",
            visit_status=visit["status"],
            decision_reason="Outbound call blocked automatically because customer is already flagged DND.",
        )

    # 1. DND opt-out (from greeting or follow-up text -> Case 8)
    if call_outcome == "dnd" or (extracted and extracted.do_not_call):
        reason_text = "Customer explicitly asked not to be called again (DND opt-out)."
        pg.mark_customer_dnd(customer_id, reason_text)
        return scheduler.cancel_and_backfill(
            visit=visit,
            visit_status="cancelled_dnd",
            cancel_reason_prefix="DND opt-out recorded; future calls blocked and visit cancelled.",
            needs_human=False,
        )

    # 2. Safety emergency (burning smell / smoke / sparks -> Case 6)
    if extracted and extracted.safety_hazard:
        reason = _one_line(
            f"EMERGENCY safety hazard reported on {visit['appliance_type']}; "
            "advised power-off and escalated immediately to human team."
        )
        pg.update_visit_status(
            visit_id,
            status="escalated_emergency",
            urgency_level="emergency",
            safety_hazard=True,
            needs_human=True,
            reported_issue=extracted.problem_summary or visit["reported_issue"],
            address_landmark=extracted.address_landmark or visit["address_landmark"],
            notes=reason,
        )
        return ScheduleOutcome(
            action="emergency_human_handoff",
            visit_status="escalated_emergency",
            decision_reason=reason,
            needs_human=True,
            escalation_priority="critical",
            escalation_reason="Safety hazard (burning smell/smoke/sparks/shock) reported by customer.",
        )

    # 3. Direct DTMF cancel (pressed 2)
    if call_outcome == "cancelled":
        return scheduler.cancel_and_backfill(
            visit=visit,
            visit_status="cancelled",
            cancel_reason_prefix=f"Customer cancelled {visit_id} by pressing 2.",
        )

    # 4. Contradiction / mid-call cancel (Case 3: pressed 1 then "Actually, I will not be home")
    if extracted and extracted.intent_override == "cancel":
        prefix = (
            f"Customer pressed {dtmf_key or '1'} then cancelled verbally (contradiction override); "
            f"visit {visit_id} cancelled to prevent wasted trip."
        )
        return scheduler.cancel_and_backfill(
            visit=visit,
            visit_status="cancelled",
            cancel_reason_prefix=prefix,
            needs_human=False,
        )

    # 5. Wrong DTMF key after retries (Case 1)
    if call_outcome == "wrong_key":
        reason = _one_line(
            f"Customer entered invalid DTMF key '{dtmf_key}' after retries; slot held pending human callback."
        )
        pg.update_visit_status(visit_id, status="needs_retry", needs_human=True, notes=reason)
        return ScheduleOutcome(
            action="wrong_key_handoff",
            visit_status="needs_retry",
            decision_reason=reason,
            needs_human=True,
            escalation_priority="medium",
            escalation_reason=f"Repeated invalid DTMF input ('{dtmf_key}').",
        )

    # 6. No answer (Case 2)
    if call_outcome == "no_answer":
        reason = _one_line(
            f"No answer from customer on {visit_id}; response logged, slot held pending retry/human follow-up."
        )
        pg.update_visit_status(visit_id, status="no_answer", needs_human=True, notes=reason)
        return ScheduleOutcome(
            action="no_answer_retry",
            visit_status="no_answer",
            decision_reason=reason,
            needs_human=True,
            escalation_priority="low",
            escalation_reason="Customer did not answer confirmation call.",
        )

    # 7. Unanswered RAG question (Case 7: unknown repair cost)
    if rag_result and not rag_result.get("is_grounded", True):
        reason = _one_line(
            f"RAG could not answer '{rag_result.get('question', '')[:80]}' safely; handed off to human."
        )
        pg.update_visit_status(visit_id, status="pending_human", needs_human=True, notes=reason)
        return ScheduleOutcome(
            action="rag_unknown_handoff",
            visit_status="pending_human",
            decision_reason=reason,
            needs_human=True,
            escalation_priority="medium",
            escalation_reason=rag_result.get("reason") or "Question not covered by FAQ/price list.",
        )

    # 8. Ambiguous / vague time slot (Case 4: "Come sometime after lunch, maybe")
    if extracted and extracted.slot_ambiguity_flag:
        reason = _one_line(
            f"Ambiguous time preference received for {visit_id}; escalated to human to confirm exact slot."
        )
        pg.update_visit_status(
            visit_id,
            status="pending_human",
            needs_human=True,
            reported_issue=extracted.problem_summary or visit["reported_issue"],
            address_landmark=extracted.address_landmark or visit["address_landmark"],
            notes=reason,
        )
        return ScheduleOutcome(
            action="ambiguous_slot_handoff",
            visit_status="pending_human",
            decision_reason=reason,
            needs_human=True,
            escalation_priority="medium",
            escalation_reason="Customer gave vague/uncertain time slot requiring confirmation.",
        )

    # 9. Reschedule to a requested exact slot (handles Case 5 when slot is full!)
    requested_slot = extracted.preferred_time_slot if extracted else None
    wants_reschedule = (call_outcome == "reschedule") or (
        extracted is not None and extracted.intent_override == "reschedule"
    )
    if wants_reschedule:
        if not requested_slot:
            reason = _one_line(
                f"Customer requested reschedule for {visit_id} without specifying a valid slot; sent to human."
            )
            pg.update_visit_status(visit_id, status="pending_human", needs_human=True, notes=reason)
            return ScheduleOutcome(
                action="missing_reschedule_slot_handoff",
                visit_status="pending_human",
                decision_reason=reason,
                needs_human=True,
                escalation_priority="medium",
                escalation_reason="Reschedule requested without a clear 2-hour slot.",
            )
        return scheduler.reschedule_visit(
            visit=visit,
            requested_slot=requested_slot,
            problem_summary=extracted.problem_summary if extracted else None,
            address_landmark=extracted.address_landmark if extracted else None,
        )

    # 10. Normal confirm with clear slot (or confirmed keeping booked slot)
    return scheduler.confirm_existing_slot(
        visit=visit,
        problem_summary=extracted.problem_summary if extracted else None,
        address_landmark=extracted.address_landmark if extracted else None,
    )


def get_terminal_agent_reply(
    *,
    action: str,
    extracted: Optional[ExtractedVisitDetails],
    rag_result: Optional[dict[str, Any]],
) -> Optional[str]:
    """Return any extra closing message appended after decision/handoff."""
    if action == "emergency_human_handoff":
        return REPLY_EMERGENCY
    if extracted and extracted.do_not_call:
        return REPLY_DND_CONFIRMED
    if rag_result and rag_result.get("answer"):
        return str(rag_result["answer"])
    return None
