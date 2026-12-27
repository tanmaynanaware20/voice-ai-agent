# 3-Minute Demo Video Script

Keep the recording crisp and focused on **working proof** rather than slide reading.

- **0:00 – 0:25 | Scenario & Architecture**
  - Briefly explain FixRight Home Care: 10 tomorrow visits, 3 technicians, 4 waiting-list customers.
  - Show `docs/agent_flow.md` (auto-exported from compiled LangGraph) pointing out the 3 agents, RAG node, conditional edges, and `human_handoff_node`.
- **0:25 – 0:55 | Live 10-Visit Batch Run**
  - Run `python -m src.cli.run_batch --reset` showing English, Hindi (Devanagari), and Hinglish replies, calling prompt verbatim, and one-line decision reasons.
- **0:55 – 1:40 | 8 Assignment Test Cases**
  - Run `python -m src.cli.run_test_cases` and highlight:
    - Case 1 (presses `7`) & Case 2 (no answer) saved in PostgreSQL `call_responses`.
    - Case 3 (pressed `1`, then *"Actually, I will not be home"*) → overrides confirm, cancels visit, backfills freed slot from waiting list!
    - Case 4 (*"after lunch, maybe"*) → ambiguous flag → human handoff.
    - Case 5 (`09:00-11:00` already 3/3 full) → conflict detected, zero double-booking, alternatives suggested.
    - Case 6 (burning smell) → power-off warning + `critical` emergency handoff.
    - Case 7 (*"How much will the repair cost?"*) → RAG miss → refuses to guess + human handoff.
    - Case 8 (*"Do not call me again"*) → `do_not_call=TRUE`, future call blocked (`blocked_dnd`).
- **1:40 – 2:15 | Live Databases & Double-Booking Guard**
  - Run `python -m src.cli.inspect_db`:
    - PostgreSQL query: tomorrow's schedule ordered by technician.
    - MongoDB: 1 full transcript document + query returning all `needs_human: true` cases.
  - Mention `uq_final_schedule_tech_slot_active` partial UNIQUE index and run `pytest tests/test_double_booking.py`.
- **2:15 – 2:40 | LangSmith Traces & Fine-Tuning JSONL**
  - Open your real 1 successful + 1 failed LangSmith trace URLs.
  - Show 2–3 lines from `data/finetune_samples.jsonl` (Hindi + English) and `pytest tests/test_jsonl_samples.py`.
- **2:40 – 3:00 | 1-Page Integration Design**
  - Briefly flash `docs/integration_design.md` covering APIs, webhooks, DB tables, and failure handling.
