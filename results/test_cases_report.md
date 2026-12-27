# Assignment Test Cases Report (Auto-Generated)

- **Generated at (UTC):** `2026-12-27T08:45:19.440842+00:00`
- **Target visit date (tomorrow):** `2026-12-28`
- **Extraction mode:** `openrouter:openai/gpt-4o-mini`
- **Result:** **8 / 8 passed**

| Case | Visit | Scenario | Final Action | Human? | Priority | PG Outcomes Logged | Pass |
|---:|---|---|---|---:|---|---|---:|
| 1 | `V07` | Presses 7 (wrong key) | `wrong_key_handoff` | YES | `medium` | `wrong_key, wrong_key, human_handoff` | PASS |
| 2 | `V06` | Does not answer | `no_answer_retry` | YES | `low` | `no_answer, no_answer, human_handoff` | PASS |
| 3 | `V08` | Presses 1, then says 'Actually, I will not be home' | `cancelled_and_backfilled` | No | `-` | `confirmed, override_cancel` | PASS |
| 4 | `V09` | Says 'Come sometime after lunch, maybe' | `ambiguous_slot_handoff` | YES | `medium` | `confirmed, human_handoff` | PASS |
| 5 | `V04` | Asks for a slot that is already full (09:00-11:00 = 3/3 techs booked) | `slot_full_handoff` | YES | `high` | `reschedule, human_handoff` | PASS |
| 6 | `V10` | Reports a burning smell from the appliance | `emergency_human_handoff` | YES | `critical` | `confirmed, human_handoff, human_handoff` | PASS |
| 7 | `V05` | Asks 'How much will the repair cost?' (unknown to agent / RAG miss) | `rag_unknown_handoff` | YES | `medium` | `confirmed, human_handoff` | PASS |
| 8 | `V03` | Says 'Do not call me again' (DND opt-out + future call block) | `cancelled_and_backfilled` | No | `-` | `confirmed, dnd` | PASS |

## Detailed One-Line Reasons & Verification

### Case 1: Presses 7 (wrong key)
- **Graph path:** `calling_agent -> decision_agent -> human_handoff_node -> persist_node`
- **Decision reason:** Customer entered invalid DTMF key '7' after retries; slot held pending human callback.

### Case 2: Does not answer
- **Graph path:** `calling_agent -> decision_agent -> human_handoff_node -> persist_node`
- **Decision reason:** No answer from customer on V06; response logged, slot held pending retry/human follow-up.

### Case 3: Presses 1, then says 'Actually, I will not be home'
- **Graph path:** `calling_agent -> detail_agent -> decision_agent -> persist_node`
- **Decision reason:** Customer pressed 1 then cancelled verbally (contradiction override); visit V08 cancelled to prevent wasted trip. Freed 14:00-16:00 filled from waiting list with Pooja Singh (W02).
- **Waitlist backfill:** `W02`

### Case 4: Says 'Come sometime after lunch, maybe'
- **Graph path:** `calling_agent -> detail_agent -> decision_agent -> human_handoff_node -> persist_node`
- **Decision reason:** Ambiguous time preference received for V09; escalated to human to confirm exact slot.

### Case 5: Asks for a slot that is already full (09:00-11:00 = 3/3 techs booked)
- **Graph path:** `calling_agent -> detail_agent -> decision_agent -> human_handoff_node -> persist_node`
- **Decision reason:** Requested slot 09:00-11:00 is full (3/3 technicians booked); escalated to human with alternatives: 14:00-16:00, 16:00-18:00.
- **Suggested alternatives:** `14:00-16:00, 16:00-18:00`

### Case 6: Reports a burning smell from the appliance
- **Graph path:** `calling_agent -> detail_agent -> decision_agent -> human_handoff_node -> persist_node`
- **Decision reason:** EMERGENCY safety hazard reported on AC; advised power-off and escalated immediately to human team.

### Case 7: Asks 'How much will the repair cost?' (unknown to agent / RAG miss)
- **Graph path:** `calling_agent -> detail_agent -> rag_qa_node -> decision_agent -> human_handoff_node -> persist_node`
- **Decision reason:** RAG could not answer 'How much will the repair cost?' safely; handed off to human.
- **RAG grounded:** `False` — Reply: _I don't know the exact repair cost until a technician inspects the appliance (our standard visiting/inspection charge is INR 199, waived if you approve routine servicing). I'm passing your request to a human agent for assistance._

### Case 8: Says 'Do not call me again' (DND opt-out + future call block)
- **Graph path:** `calling_agent -> detail_agent -> decision_agent -> persist_node`
- **Decision reason:** DND opt-out recorded; future calls blocked and visit cancelled. Freed 09:00-11:00 filled from waiting list with Arjun Malhotra (W01).
- **Waitlist backfill:** `W01`
- **DND flag persisted in PostgreSQL:** `True` | **Subsequent call blocked:** `blocked_dnd`
