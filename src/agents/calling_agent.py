"""Calling Agent: greeting prompt, DND pre-check, DTMF handling, and attempt logging."""

from __future__ import annotations

from typing import Any, Optional

from src.config import Settings
from src.db.postgres_repo import PostgresRepository
from src.prompts.calling_prompts import (
    CALLING_GREETING,
    REPLY_BLOCKED_DND,
    REPLY_CANCEL,
    REPLY_CONFIRM,
    REPLY_DND_CONFIRMED,
    REPLY_NO_ANSWER,
    REPLY_RESCHEDULE,
    REPLY_WRONG_KEY,
    REPLY_WRONG_KEY_FINAL,
)


def _contains_dnd_phrase(text: Optional[str]) -> bool:
    if not text:
        return False
    low = text.lower()
    return any(
        phrase in low
        for phrase in (
            "do not call",
            "don't call",
            "stop calling",
            "never call",
            "remove my number",
            "dobara call mat",
            "call mat karna",
            "दोबारा कॉल मत",
            "कॉल मत करना",
        )
    )


def run_calling_agent(
    *,
    visit: dict[str, Any],
    call_id: str,
    dtmf_sequence: list[Optional[str]],
    initial_text: Optional[str],
    pg: PostgresRepository,
    settings: Settings,
) -> dict[str, Any]:
    """Simulate the outbound confirmation call and persist EVERY attempt in PostgreSQL.

    Args:
        dtmf_sequence: Ordered list of DTMF keypresses for each attempt.
                       `None` or `""` means no answer on that attempt.
    """
    visit_id = visit["visit_id"]
    customer_id = visit["customer_id"]
    turns: list[dict[str, Any]] = []

    # Compliance guard: never place an automated call to a DND customer.
    if visit.get("do_not_call"):
        turns.append({"role": "system", "text": REPLY_BLOCKED_DND, "event": "blocked_dnd"})
        pg.log_call_response(
            call_id=call_id,
            visit_id=visit_id,
            customer_id=customer_id,
            attempt_number=1,
            prompt_text=CALLING_GREETING,
            dtmf_key=None,
            raw_text=None,
            outcome="blocked_dnd",
            agent_reply=REPLY_BLOCKED_DND,
            decision_reason="Blocked outbound call because customer is flagged do_not_call.",
        )
        return {
            "call_outcome": "blocked_dnd",
            "dtmf_key": None,
            "turns": turns,
            "attempts": 1,
            "agent_reply": REPLY_BLOCKED_DND,
        }

    # Immediate DND uttered at greeting step.
    if _contains_dnd_phrase(initial_text) and not dtmf_sequence:
        turns.append({"role": "agent", "text": CALLING_GREETING})
        turns.append({"role": "customer", "text": initial_text})
        turns.append({"role": "agent", "text": REPLY_DND_CONFIRMED})
        pg.log_call_response(
            call_id=call_id,
            visit_id=visit_id,
            customer_id=customer_id,
            attempt_number=1,
            prompt_text=CALLING_GREETING,
            dtmf_key=None,
            raw_text=initial_text,
            outcome="dnd",
            agent_reply=REPLY_DND_CONFIRMED,
            decision_reason="Customer opted out (DND) during greeting.",
        )
        return {
            "call_outcome": "dnd",
            "dtmf_key": None,
            "turns": turns,
            "attempts": 1,
            "agent_reply": REPLY_DND_CONFIRMED,
        }

    attempts_input = dtmf_sequence if dtmf_sequence else [None]
    last_outcome = "no_answer"
    last_key: Optional[str] = None
    last_reply = REPLY_NO_ANSWER
    attempt_num = 0

    for idx, raw_key in enumerate(attempts_input, start=1):
        attempt_num = idx
        key = raw_key.strip() if isinstance(raw_key, str) else None
        key = key if key else None
        last_key = key

        turns.append({"role": "agent", "text": CALLING_GREETING, "attempt": idx})

        if key is None:
            last_outcome = "no_answer"
            last_reply = REPLY_NO_ANSWER
            turns.append({"role": "customer", "text": "[NO ANSWER]", "event": "no_answer", "attempt": idx})
            turns.append({"role": "agent", "text": last_reply, "attempt": idx})
            pg.log_call_response(
                call_id=call_id,
                visit_id=visit_id,
                customer_id=customer_id,
                attempt_number=idx,
                prompt_text=CALLING_GREETING,
                dtmf_key=None,
                raw_text=None,
                outcome="no_answer",
                agent_reply=last_reply,
                decision_reason=f"No answer on attempt {idx}.",
            )
            if idx >= settings.max_no_answer_retries:
                break
            continue

        turns.append({"role": "customer", "text": f"[DTMF: {key}]", "dtmf_key": key, "attempt": idx})

        if key == "1":
            last_outcome = "confirmed"
            last_reply = REPLY_CONFIRM
            turns.append({"role": "agent", "text": last_reply, "attempt": idx})
            pg.log_call_response(
                call_id=call_id,
                visit_id=visit_id,
                customer_id=customer_id,
                attempt_number=idx,
                prompt_text=CALLING_GREETING,
                dtmf_key="1",
                raw_text=initial_text,
                outcome="confirmed",
                agent_reply=last_reply,
            )
            break

        if key == "2":
            last_outcome = "cancelled"
            last_reply = REPLY_CANCEL
            turns.append({"role": "agent", "text": last_reply, "attempt": idx})
            pg.log_call_response(
                call_id=call_id,
                visit_id=visit_id,
                customer_id=customer_id,
                attempt_number=idx,
                prompt_text=CALLING_GREETING,
                dtmf_key="2",
                raw_text=initial_text,
                outcome="cancelled",
                agent_reply=last_reply,
            )
            break

        if key == "3":
            last_outcome = "reschedule"
            last_reply = REPLY_RESCHEDULE
            turns.append({"role": "agent", "text": last_reply, "attempt": idx})
            pg.log_call_response(
                call_id=call_id,
                visit_id=visit_id,
                customer_id=customer_id,
                attempt_number=idx,
                prompt_text=CALLING_GREETING,
                dtmf_key="3",
                raw_text=initial_text,
                outcome="reschedule",
                agent_reply=last_reply,
            )
            break

        # Invalid DTMF key (e.g., Case 1: presses 7)
        last_outcome = "wrong_key"
        is_final_attempt = (idx == len(attempts_input)) or (idx >= settings.max_invalid_key_retries)
        last_reply = REPLY_WRONG_KEY_FINAL if is_final_attempt else REPLY_WRONG_KEY
        turns.append({"role": "agent", "text": last_reply, "attempt": idx})
        pg.log_call_response(
            call_id=call_id,
            visit_id=visit_id,
            customer_id=customer_id,
            attempt_number=idx,
            prompt_text=CALLING_GREETING,
            dtmf_key=key,
            raw_text=None,
            outcome="wrong_key",
            agent_reply=last_reply,
            decision_reason=f"Invalid DTMF key '{key}' received on attempt {idx}.",
        )
        if idx >= settings.max_invalid_key_retries:
            break

    return {
        "call_outcome": last_outcome,
        "dtmf_key": last_key,
        "turns": turns,
        "attempts": attempt_num,
        "agent_reply": last_reply,
    }
