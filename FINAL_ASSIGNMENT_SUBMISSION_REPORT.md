# Final Assignment Submission Report — Voice AI Repair Agent

> **Prepared from verified repository inspection on:** `2026-12-27`  
> **Repository:** https://github.com/tanmaynanaware20/voice-ai-agent (`main` @ `cb848e5`)  
> **Security note:** No API keys, passwords, connection strings, or `.env` contents are included in this report.

---

## 1. Project Overview

- **Project Title:** Voice AI Repair Agent — FixRight Home Care
- **Assignment:** AI/ML Intern Assignment — Voice AI Agent
- **Main Objective:** Build an end-to-end, testable AI agent system that simulates outbound confirmation calls for tomorrow's home appliance repair visits, captures customer responses (including wrong keys and no answers), extracts structured JSON details from English, Hindi (Devanagari), or Hinglish replies, answers FAQ questions with grounded RAG without hallucinating unknown prices, builds a conflict-free technician schedule with waiting-list backfill, and escalates urgent or ambiguous cases to a human with a one-line decision reason.
- **Mock Scenario Size:** `10` visits booked for tomorrow (`2026-12-28`), `3` technicians (`Rajesh Kumar`, `Sunita Sharma`, `Vikram Patel`), `4` waiting-list customers (`W01`–`W04`), `14` synthetic customer records total, and `4` daily 2-hour appointment slots (`09:00-11:00`, `11:00-13:00`, `14:00-16:00`, `16:00-18:00`). Mock data only; text simulation only (no telephony/audio dialing).

---

## 2. Problem Statement

A home appliance repair service has 10 visits booked for tomorrow and wants to confirm each visit by phone beforehand so technicians do not travel to locked or unready homes. When customers cancel, contradict their confirmation, request full slots, give vague time windows, ask unquotable repair-price questions, report safety hazards, or ask not to be called again, the system must persist every interaction, prevent double-booking of technicians, fill freed slots from the waiting list, and escalate unclear or urgent cases to a human support agent with a clear one-line reason.

---

## 3. Technology Stack

Source: `requirements.txt` and verified runtime configuration (non-secret values only).

| Layer | Technology / Package | Role |
|---|---|---|
| Agent Orchestration | `langgraph>=0.2.60` | `StateGraph` connecting 6 nodes with typed state and conditional routing |
| LLM & Chains | `langchain>=0.3.15`, `langchain-core>=0.3.30`, `langchain-openai>=0.3.0` | Prompt templates, OpenRouter chat/embeddings clients, structured Pydantic output |
| LLM Provider & Model | OpenRouter (`openai/gpt-4o-mini`) | Live structured detail extraction and RAG groundedness synthesis |
| Embeddings & RAG | OpenRouter (`openai/text-embedding-3-small`), `numpy>=2.0.0`, `scikit-learn>=1.5.0` | Cosine-similarity vector retrieval over FAQ markdown (with optional `local_tfidf` fallback) |
| Schema Validation | `pydantic>=2.9.0` | `ExtractedVisitDetails`, `RagGroundedAnswer`, `DecisionSummary` |
| Observability | `langsmith>=0.2.10` | Tracing to AWS US LangSmith workspace (`voice-ai-agent`) |
| Relational Database | PostgreSQL 18 via `psycopg[binary]>=3.2.0` | Transactional scheduling state, FK/CHECK rules, partial `UNIQUE` anti-double-booking indexes |
| Document Database | MongoDB Atlas via `pymongo>=4.10.0` | Multilingual call transcripts, extracted JSON, RAG metadata, decision/escalation logs |
| Config, CLI & Testing | `python-dotenv>=1.0.1`, `rich>=13.9.0`, `pytest>=8.3.0` | `.env` loading, formatted CLI output, unit & integration tests |
| Optional Local Infra | `docker-compose.yml` | Local PostgreSQL 16 + MongoDB 7 option (native PG 18 + Atlas used in live verification) |

---

## 4. Architecture and Workflow

The compiled LangGraph workflow lives in `src/graph/workflow.py`, with its auto-exported Mermaid diagram in `docs/agent_flow.md` (`compiled.get_graph().draw_mermaid()`).

```text
START
  -> calling_agent
       ├── route_after_calling: confirmed / reschedule (with reply text) -> detail_agent
       └── route_after_calling: cancelled / wrong_key / no_answer / dnd / blocked_dnd -> decision_agent

detail_agent
  ├── route_after_detail: safety_hazard / do_not_call / intent_override in {dnd, cancel} -> decision_agent
  ├── route_after_detail: customer_question present -> rag_qa_node -> decision_agent
  └── route_after_detail: default -> decision_agent

decision_agent
  ├── route_after_decision: needs_human = True  -> human_handoff_node -> persist_node -> END
  └── route_after_decision: needs_human = False -> persist_node -> END
```

**End-to-end execution flow:**
1. A CLI runner (`src/cli/simulate.py`, `src/cli/run_batch.py`, or `src/cli/run_test_cases.py`) invokes the compiled LangGraph with `call_id`, `visit_id`, `dtmf_sequence`, and optional `customer_reply_text`.
2. `calling_agent` loads the visit and customer record from PostgreSQL, enforces the Do-Not-Call pre-check, plays the exact greeting prompt, processes DTMF attempts/retries, and saves every attempt to `call_responses`.
3. For confirmed/rescheduled visits with follow-up text, `detail_agent` extracts validated JSON via OpenRouter + deterministic safety/policy guardrails and writes the extraction to MongoDB `extracted_json`.
4. If the customer asked a question (and no safety/DND/cancel override triggered), `rag_qa_node` searches `data/faq_and_pricelist.md` and returns a grounded answer or an explicit "I don't know" escalation.
5. `decision_agent` applies scheduling, cancellation + waitlist backfill, conflict detection, DND persistence, emergency escalation, or human-handoff rules and produces a single-line `decision_reason`.
6. Escalated cases pass through `human_handoff_node` (recording the escalation event in PostgreSQL `call_responses` and transcript turns).
7. `persist_node` writes the full transcript to MongoDB `call_transcripts` and the structured audit record to MongoDB `agent_decision_logs`.

A one-page no-code integration architecture for plugging into an existing booking platform (REST APIs, HMAC-signed webhooks, DB table ownership, and failure handling) is documented in `docs/integration_design.md` (68 lines).

---

## 5. Agent Implementation

All statements below are verified directly against source files in `src/`.

### Calling Agent (`src/agents/calling_agent.py`, `src/prompts/calling_prompts.py`)
- Exact greeting prompt (`EXACT_CALL_PROMPT` in `src/config.py`): `"Press 1 to confirm tomorrow's visit, 2 to cancel, 3 to reschedule."`
- Pre-call compliance guard: if `visit["do_not_call"]` is `True`, immediately returns `call_outcome="blocked_dnd"` and logs `outcome="blocked_dnd"` in PostgreSQL without dialing.
- Handles immediate DND phrases uttered at the greeting when no DTMF key is provided.
- Processes `dtmf_sequence` across attempts: `1` (`confirmed`), `2` (`cancelled`), `3` (`reschedule`), invalid key (`wrong_key`, retried up to `MAX_INVALID_KEY_RETRIES=2`), and blank/`None` (`no_answer`, retried up to `MAX_NO_ANSWER_RETRIES=2`).
- Logs **every** attempt in PostgreSQL `call_responses`.

### Detail Agent (`src/agents/detail_agent.py`, `src/prompts/detail_prompts.py`)
- Primary extractor: `DETAIL_EXTRACTION_PROMPT | llm.with_structured_output(ExtractedVisitDetails)` using OpenRouter (`openai/gpt-4o-mini`).
- Accepts English, Devanagari Hindi, and Hinglish free text; extracts `appliance_type`, `problem_summary`, `address_landmark`, `preferred_date`, `preferred_time_slot`, `slot_ambiguity_flag`, `intent_override`, `contradicts_initial_dtmf`, `urgency_level`, `safety_hazard`, `do_not_call`, `language`, `confidence`, `needs_human_review`, `customer_question`, and `raw_utterance`.
- Deterministic guardrail layer (`apply_safety_and_policy_guardrails`) guarantees safety hazards (burning smell/smoke/sparks/shock), DND opt-outs, verbal cancel contradictions after DTMF `1`, explicit slot changes, vague time phrases (`"after lunch, maybe"` etc.), and customer questions are never silently missed.
- An explicit `--offline-fallback` path (`offline_guardrail_extract`) exists solely for offline testing when no API key is configured; MongoDB records `extraction_source` (`openrouter_llm+guardrails` vs `offline_guardrail`) for full transparency.

### RAG Node (`rag_qa_node` in `src/graph/nodes.py`, `src/rag/`)
- Retrieves top-k (`RAG_TOP_K=3`) section chunks from `data/faq_and_pricelist.md` using cosine similarity (`openrouter:openai/text-embedding-3-small`, minimum threshold `RAG_MIN_SIMILARITY=0.38`; `local_tfidf` threshold `0.15` when offline).
- Appends the RAG reply, `rag_grounded`, `rag_source`, and `rag_score` to transcript turns and state.

### Decision Agent (`src/agents/decision_agent.py`, `src/services/scheduler.py`)
- Applies deterministic priority order: `blocked_dnd` -> DND opt-out (`cancel_and_backfill` + `mark_customer_dnd`) -> `safety_hazard` (`emergency_human_handoff`, priority `critical`) -> DTMF `cancelled` -> verbal `intent_override == 'cancel'` (Case 3 contradiction override + backfill) -> `wrong_key` (`medium`) -> `no_answer` (`low`) -> ungrounded RAG (`medium`) -> `slot_ambiguity_flag` (`medium`) -> reschedule (checks capacity, handles full-slot conflict with alternatives & `high` priority handoff) -> normal confirm.
- Produces a single-line `decision_reason` (newlines stripped, capped at 240 chars) for every visit.

### Human Handoff Node (`human_handoff_node` in `src/graph/nodes.py`)
- Invoked when `needs_human == True`.
- Appends a structured `system` turn (`event: "human_handoff"`) with priority and escalation reason, and writes a `human_handoff` audit row into PostgreSQL `call_responses`.

### Persistence Node (`persist_node` in `src/graph/nodes.py`)
- Writes the complete conversation transcript to MongoDB `call_transcripts` (including language, turns, outcome, `test_case`, and extraction metadata).
- Writes the complete decision audit log to MongoDB `agent_decision_logs` (including `needs_human`, `escalation_priority`, `escalation_priority_rank`, `slot_conflict`, waitlist assignment IDs, RAG metadata, and `graph_path`).

### LangGraph State and Conditional Routing (`src/graph/state.py`, `src/graph/routing.py`)
- Shared `CallAgentState(TypedDict, total=False)` carries identifiers, simulation inputs, PostgreSQL visit context, Calling outputs, transcript turns, validated `extracted_details`, RAG results, Decision/handoff outputs, `graph_path`, and `persisted`.
- Three conditional routers: `route_after_calling`, `route_after_detail`, and `route_after_decision`.

---

## 6. Database Design

### PostgreSQL (`sql/schema.sql`)
Stores relational, transactional scheduling state requiring ACID guarantees, foreign keys, `CHECK` constraints, and uniqueness enforcement:

| Table | Purpose | Key Constraints / Relationships |
|---|---|---|
| `customers` | Customer profiles, preferred language, landmark, DND flag | PK `customer_id`; unique `phone`; `do_not_call BOOLEAN DEFAULT FALSE` |
| `technicians` | Repair technicians & comma-separated appliance specialties | PK `technician_id`; unique `phone`; `active BOOLEAN` |
| `visits` | Booked repair visits for tomorrow | PK `visit_id`; FK `customer_id -> customers`; FK `technician_id -> technicians`; `CHECK` on slots, statuses, urgency |
| `waiting_list` | Prioritized waiting-list customers (`W01`–`W04`) | PK `waitlist_id`; FK `customer_id -> customers`; optional FK `assigned_visit_id -> visits`; `priority >= 1` |
| `call_responses` | Every call attempt & outcome (`wrong_key`, `no_answer`, `dnd`, `blocked_dnd`, `override_cancel`, `human_handoff`, etc.) | PK `response_id`; FK `visit_id -> visits` (`ON DELETE CASCADE`); FK `customer_id -> customers` |
| `final_schedule` | Active and historical cancelled schedule entries | PK `schedule_id`; FK `technician_id`, `customer_id`, optional `visit_id`/`waitlist_id`; `CHECK (visit_id IS NOT NULL OR waitlist_id IS NOT NULL)` |

**Double-Booking Prevention:**
- Database-level partial unique index in `sql/schema.sql`:
  ```sql
  CREATE UNIQUE INDEX IF NOT EXISTS uq_final_schedule_tech_slot_active
      ON final_schedule (technician_id, scheduled_date, time_slot)
      WHERE status = 'scheduled';
  ```
- Plus `uq_final_schedule_visit_active` and `uq_final_schedule_waitlist_active`.
- Cancelled entries remain for audit history while PostgreSQL atomically rejects any second active booking for the same `(technician_id, scheduled_date, time_slot)`.
- `PostgresRepository.assign_waitlist_to_slot` also locks the waiting-list row with `SELECT ... FOR UPDATE`, and `UniqueViolation` is translated into `SlotAlreadyBookedError`.

**Required SQL Query (`sql/queries.sql`):**
Lists tomorrow's schedule (`fs.scheduled_date = CURRENT_DATE + INTERVAL '1 day'`) by joining `final_schedule`, `technicians`, `customers`, `visits`, and `waiting_list`, ordered by `t.full_name ASC, fs.time_slot ASC, fs.status ASC`. Also includes bonus queries for `call_responses`, `do_not_call` customers, and `waiting_list` status.

### MongoDB Atlas (`src/db/mongo_repo.py`, `scripts/mongo_queries.js`)
Stores flexible, variable-length AI conversation documents and append-only audit logs:

| Collection | Purpose | Indexes |
|---|---|---|
| `call_transcripts` | Turn-by-turn English/Hindi/Hinglish transcripts & call metadata | `visit_id`, unique `call_id` |
| `extracted_json` | Structured JSON payloads produced by Detail Agent + model/source tags | `visit_id`, `call_id` |
| `agent_decision_logs` | Decision reasons, `needs_human`, priority rank, RAG hits/scores, `graph_path` | `visit_id`, compound `(needs_human, escalation_priority_rank)` |

**Required MongoDB Query (`scripts/mongo_queries.js` & `MongoRepository.get_human_handoff_cases()`):**
```javascript
db.agent_decision_logs
  .find(
    { needs_human: true },
    { _id: 0, visit_id: 1, customer_id: 1, test_case: 1, final_action: 1,
      escalation_priority: 1, escalation_reason: 1, decision_reason: 1,
      rag_used: 1, rag_grounded: 1, created_at: 1 }
  )
  .sort({ escalation_priority_rank: 1, created_at: 1 })
```

---

## 7. AI, LLM and RAG Integration

- **LLM Provider & Model:** OpenRouter via `langchain_openai.ChatOpenAI` (`OPENROUTER_MODEL=openai/gpt-4o-mini`, base URL `https://openrouter.ai/api/v1`, configurable via `.env`).
- **Embeddings:** OpenRouter via `langchain_openai.OpenAIEmbeddings` (`OPENROUTER_EMBEDDING_MODEL=openai/text-embedding-3-small`, 1536 dimensions; automatic `local_tfidf` fallback only if embedding API fails or `EMBEDDING_PROVIDER=local_tfidf`).
- **Prompt Engineering:** Separate `ChatPromptTemplate` modules for Calling messages (`src/prompts/calling_prompts.py`), multilingual Detail extraction with strict ambiguity/contradiction/safety/DND rules (`src/prompts/detail_prompts.py`), and strict anti-hallucination RAG QA (`src/prompts/rag_prompts.py`).
- **Structured JSON Extraction:** `llm.with_structured_output(ExtractedVisitDetails)` for visit details and `llm.with_structured_output(RagGroundedAnswer)` for RAG verdicts.
- **RAG Knowledge Base (`data/faq_and_pricelist.md` — 8 sections):**
  1. `Working Hours and Appointment Slots`
  2. `Visiting and Inspection Charge` (INR 199)
  3. `Standard Routine Servicing Prices` (fixed preventive servicing only)
  4. `Service Warranty` (30-day workmanship warranty)
  5. `Accepted Payment Methods`
  6. `Cancellation and Rescheduling Policy`
  7. `Safety Emergency Guidelines`
  8. `Important Note on Fault Repair Pricing` (explicitly states exact fault repair costs cannot be quoted before inspection)
- **Unknown-Question Handling:** Combines (1) deterministic unquotable repair-cost policy check (`_asks_unknown_repair_cost`), (2) cosine-similarity threshold gate (`0.38` for OpenRouter embeddings), and (3) LLM `RagGroundedAnswer.is_grounded` check. When ungrounded, responds explicitly that exact information is unavailable and escalates (`needs_human=True`).
- **Fine-Tuning JSONL Samples (`data/finetune_samples.jsonl`):** `10` valid chat-completion JSONL examples (`en`: 6, `hi`: 2, `hinglish`: 2); every assistant JSON validates strictly against `ExtractedVisitDetails`.

---

## 8. Human Handoff

Cases escalated to a human (`needs_human=True`) are assigned a priority rank (`critical=1`, `high=2`, `medium=3`, `low=4`), routed through `human_handoff_node`, logged in PostgreSQL `call_responses`, and stored in MongoDB `agent_decision_logs` for retrieval via the required `needs_human: true` query:

| Trigger | Priority | Example |
|---|---|---|
| Safety hazard (burning smell, smoke, sparks, shock) | `critical` | Case 6 (`V10`) |
| Full slot / booking conflict | `high` | Case 5 (`V04`, `09:00-11:00` 3/3 booked) |
| Repeated invalid DTMF key | `medium` | Case 1 (`V07`, pressed `7`) |
| Ambiguous / vague time preference | `medium` | Case 4 (`V09`, `"Come sometime after lunch, maybe"`) |
| Unknown RAG / unquotable repair cost | `medium` | Case 7 (`V05`, `"How much will the repair cost?"`) |
| No answer after retries | `low` | Case 2 (`V06`) |

---

## 9. Testing and Validation

### Automated Test Suite (`pytest -v`)
- **Latest verified run (live PostgreSQL 18 + MongoDB Atlas + OpenRouter):** **`13 passed, 0 failed, 0 skipped`** (`63.93s`).
- Test files (`tests/`):
  - `test_double_booking.py` (2 tests): sequential duplicate rejection & concurrent race (exactly one winner).
  - `test_end_to_end_cases.py` (1 test): runs all 8 assignment scenarios end-to-end with live OpenRouter LLM (`offline_fallback=False` when `OPENROUTER_API_KEY` is configured).
  - `test_guardrails_and_routing.py` (6 tests): EN/HI/Hinglish detection, Case 3 contradiction, Case 4 vague slot, Case 6 burning smell (EN & HI), Case 8 DND (EN & HI), LangGraph conditional routing.
  - `test_jsonl_samples.py` (1 test): validates all 10 JSONL lines against `ExtractedVisitDetails` and confirms EN/HI/Hinglish coverage.
  - `test_rag.py` (3 tests): visiting charge hit, Case 7 unknown repair cost escalation, out-of-scope escalation.

### All 8 Assignment Test Cases (`results/test_cases_results.json`)
- **Generated at (UTC):** `2026-12-27T10:56:00.259588+00:00`
- **Target visit date:** `2026-12-28`
- **Extraction mode:** `openrouter:openai/gpt-4o-mini`
- **Result:** **`8 / 8 passed`**

| Case | Visit | Scenario | Expected Action | Actual Action | Human? | Priority | PG Outcomes Logged | Status |
|---:|---|---|---|---|---:|---|---|---|
| 1 | `V07` | Presses `7` (wrong key) | `wrong_key_handoff` | `wrong_key_handoff` | Yes | `medium` | `wrong_key, wrong_key, human_handoff` | **PASS** |
| 2 | `V06` | Does not answer | `no_answer_retry` | `no_answer_retry` | Yes | `low` | `no_answer, no_answer, human_handoff` | **PASS** |
| 3 | `V08` | Presses `1`, then `"Actually, I will not be home"` | `cancelled_and_backfilled` | `cancelled_and_backfilled` (`W02` assigned) | No | `-` | `confirmed, override_cancel` | **PASS** |
| 4 | `V09` | `"Come sometime after lunch, maybe"` | `ambiguous_slot_handoff` | `ambiguous_slot_handoff` | Yes | `medium` | `confirmed, human_handoff` | **PASS** |
| 5 | `V04` | Requests full slot `09:00-11:00` (3/3 booked) | `slot_full_handoff` | `slot_full_handoff` (open: `14:00-16:00, 16:00-18:00`) | Yes | `high` | `reschedule, human_handoff` | **PASS** |
| 6 | `V10` | Reports a burning smell | `emergency_human_handoff` | `emergency_human_handoff` | Yes | `critical` | `confirmed, human_handoff, human_handoff` | **PASS** |
| 7 | `V05` | `"How much will the repair cost?"` | `rag_unknown_handoff` | `rag_unknown_handoff` (`rag_grounded=false`) | Yes | `medium` | `confirmed, human_handoff` | **PASS** |
| 8 | `V03` | `"Do not call me again"` | `cancelled_and_backfilled` + future block | `cancelled_and_backfilled` (`W01` assigned) + `do_not_call=true` + re-call `blocked_dnd` | No | `-` | `confirmed, dnd` (+ re-call `blocked_dnd`) | **PASS** |

### Live RAG Verification Results (OpenRouter Embeddings + LLM)
Verified previously in this session against `openrouter:openai/text-embedding-3-small`:
- Visiting/inspection charge: `score=0.7013`, `grounded=True`, answered `INR 199` (**PASS**).
- Regular AC jet cleaning: `score=0.5853`, `grounded=True`, answered `INR 599` (**PASS**).
- Service warranty: `score=0.6368`, `grounded=True`, answered `30-day warranty` (**PASS**).
- Case 7 unknown repair cost: `score=0.5715`, `grounded=False`, `needs_human=True` (**PASS**).
- Unknown AC compressor PCB replacement cost: `score=0.5021`, `grounded=False`, `needs_human=True` (**PASS**).
- Out-of-scope solar inverter batteries query: `score=0.1994 < 0.38`, `grounded=False`, `needs_human=True` (**PASS**).

---

## 10. LangSmith Traces

- **Workspace Region:** AWS US (`https://aws.smith.langchain.com`)
- **API Endpoint (`LANGSMITH_ENDPOINT`):** `https://aws.api.smith.langchain.com`
- **Project Name:** `voice-ai-agent` (`6534fb7b-9386-463d-9336-f38c52ca65c7`)
- **Integration:** `configure_langsmith()` in `src/config.py` propagates `LANGSMITH_TRACING`, `LANGSMITH_API_KEY`, `LANGSMITH_PROJECT`, `LANGSMITH_ENDPOINT`, and matching `LANGCHAIN_*` variables. `src/cli/simulate.py` calls `wait_for_all_tracers()` before exiting so uploads complete cleanly.

1. **Successful Trace — `voice_agent_call_V01`**
   - Run ID: `01a2b6a9-62ce-74f0-929c-b1adb1e161b0` | Status: `success` (`error: None`)
   - URL: https://aws.smith.langchain.com/o/5c92c280-07e8-447a-8f42-a6dd0218f12a/projects/p/6534fb7b-9386-463d-9336-f38c52ca65c7/r/01a2b6a9-62ce-74f0-929c-b1adb1e161b0?poll=true
   - Demonstrates: Full `calling_agent -> detail_agent -> decision_agent -> persist_node` flow, all 3 conditional routers, and live `ChatPromptTemplate` + `ChatOpenAI` (`openai/gpt-4o-mini`) structured extraction returning `confirmed_scheduled`.

2. **Failed Trace — `voice_agent_failed_trace_demo`**
   - Run ID: `01a2b6a9-f90e-7126-b1fa-da10c9f0c4f2` | Status: `error` (`KeyError('Visit not found: V999_INVALID')`)
   - URL: https://aws.smith.langchain.com/o/5c92c280-07e8-447a-8f42-a6dd0218f12a/projects/p/6534fb7b-9386-463d-9336-f38c52ca65c7/r/01a2b6a9-f90e-7126-b1fa-da10c9f0c4f2?poll=true
   - Demonstrates: Fail-fast error trace inside `calling_agent` for an invalid `visit_id` before any call is placed or database state is mutated.

> **Verification caveat:** External evaluators without access to the LangSmith org workspace will need public **Share** links (or screenshots) enabled from the LangSmith UI.

---

## 11. GitHub Repository

- **Repository URL:** https://github.com/tanmaynanaware20/voice-ai-agent
- **Current Branch:** `main`
- **Latest Commit ID:** `cb848e5a7a892747db4358368345ba6020560232` (`cb848e5`)
- **Latest Commit Message:** `Update humanized README and refresh verified 8-case live test results`
- **Commit Timestamp:** `2026-12-27 16:26:15 +0530`
- **Push Status:** All committed changes are pushed (`origin/main...HEAD` = `0` behind, `0` ahead).
- **Tracked Files:** `47` files; working tree was clean prior to creating this report.
- **Security Hygiene:** `.env`, `.venv/`, `.vscode/`, `__pycache__/`, and `.pytest_cache/` are ignored via `.gitignore` and excluded from Git; secret scan returned `0` hits.

---

## 12. Demo Video

- **Demo Script in Repo:** `docs/demo_script.md` (timed 0:00–3:00 walkthrough covering scenario/architecture, 10-visit batch, 8 test cases, live PostgreSQL & MongoDB inspection, double-booking test, LangSmith traces, JSONL samples, and 1-page integration design).
- **Video File / Link Verification:** **Cannot be verified from the repository** — no `.mp4`/`.mov`/`.mkv`/`.webm`/`.avi` file is stored in the project (intentionally excluded from Git), and no public video URL is recorded inside repo docs. Attach your hosted 3-minute demo video link (e.g., Google Drive/YouTube unlisted/Loom) when submitting the assignment form.

---

## 13. Submission Checklist

| Deliverable | Repo Path | Status |
|---|---|---|
| `README.md` (setup, DB rationale, review notes) | `README.md` | **Verified Present & Pushed** |
| Source code (agents, graph, RAG, DB repos, CLI) | `src/` | **Verified Present & Pushed** |
| Dependencies | `requirements.txt` | **Verified Present & Pushed** |
| Environment template (placeholders only) | `.env.example` | **Verified Present & Pushed** |
| PostgreSQL schema & schedule SQL query | `sql/schema.sql`, `sql/queries.sql` | **Verified Present & Pushed** |
| MongoDB sample & human-handoff query | `scripts/mongo_queries.js` | **Verified Present & Pushed** |
| LangGraph flow diagram | `docs/agent_flow.md` | **Verified Present & Pushed** |
| One-page integration design | `docs/integration_design.md` | **Verified Present & Pushed** |
| 8 test cases & live results report | `results/test_cases_report.md`, `results/test_cases_results.json` | **Verified Present & Pushed (`8/8 PASS`)** |
| 10 multilingual JSONL fine-tuning samples | `data/finetune_samples.jsonl` | **Verified Present & Pushed (`10` valid)** |
| LangSmith trace documentation (both real URLs) | `docs/langsmith_traces.md` | **Verified Present & Pushed** (confirm public sharing!) |
| Demo video instructions / script | `docs/demo_script.md` | **Verified Present & Pushed** |
| 3-minute demo video URL / file | *(external)* | **Not in repo — attach at submission** |
| This final submission report | `FINAL_ASSIGNMENT_SUBMISSION_REPORT.md` | **Generated locally** (untracked unless committed) |

---

## 14. Known Limitations

1. **Text simulation only:** Telephony (Twilio/Exotel) and live microphone/STT audio are intentionally out of scope per the assignment's 2-day note.
2. **Duplicate `human_handoff` audit row in Case 6 (`V10`):** PostgreSQL `call_responses` records two `human_handoff` rows — one from the immediate emergency safety alert inside `detail_agent` and one from `human_handoff_node`. Harmless for audit visibility, worth noting in the review.
3. **LangSmith workspace URL visibility:** Recorded URLs point to the org workspace (`aws.smith.langchain.com`); confirm **Share** links (or screenshots) are provided if the evaluator cannot log in.
4. **Demo video not stored in repository:** No video link is recorded in the repo, so attach it directly in the submission form/portal.
5. **Local `override=False` in `src/config.py`:** If a shell session holds stale `POSTGRES_DSN` or `PGPASSWORD` env vars, they take precedence over `.env` until cleared or a fresh terminal is opened.
6. **Non-blocking SDK deprecation warning:** `langsmith` emits a deprecation notice for `list_runs()`/`get_run_url()` (used only in ad-hoc verification commands, not in app runtime).
7. **Single-date mock seed (`CURRENT_DATE + 1`):** `data/seed_data.json` is seeded for one target day (tomorrow) with mock phone numbers and fictional addresses.
