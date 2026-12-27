# Voice AI Repair Agent — FixRight Home Care

An AI/ML internship technical assignment built with **LangGraph**, **LangChain**, **OpenRouter**, **RAG**, **LangSmith**, **PostgreSQL**, and **MongoDB**.

It simulates outbound confirmation calls for **10 appliance repair visits booked for tomorrow** across **3 technicians** and a **4-customer waiting list** (mock data only), handles **English, Hindi (Devanagari), and Hinglish** text replies, answers FAQ questions with grounded RAG, prevents double-booking at the PostgreSQL level, and escalates unclear/urgent cases to a human with a one-line decision reason.

---

## Project Structure

```text
├── docker-compose.yml              # Optional PostgreSQL 16 + MongoDB 7 local containers
├── requirements.txt
├── .env.example                    # Environment config template (no hardcoded secrets)
├── data/
│   ├── seed_data.json              # 10 visits, 3 technicians, 4 waitlist (mock only)
│   ├── faq_and_pricelist.md        # Custom FAQ & price list for RAG
│   └── finetune_samples.jsonl      # 10 Hindi/English/Hinglish -> JSON training samples
├── sql/
│   ├── schema.sql                  # Normalized schema + UNIQUE double-booking index
│   └── queries.sql                 # Required tomorrow's schedule-by-technician query
├── scripts/
│   └── mongo_queries.js            # Required human-handoff query + sample doc
├── src/
│   ├── config.py                   # .env loader + LangSmith toggle
│   ├── schemas/models.py           # Pydantic schemas (ExtractedVisitDetails, RagGroundedAnswer)
│   ├── llm/client.py               # OpenRouter ChatOpenAI & OpenAIEmbeddings factory
│   ├── prompts/                    # Calling, Detail, and RAG prompt templates
│   ├── rag/                        # Markdown chunker, cosine vector store, grounded QA
│   ├── db/                         # PostgreSQL repo, MongoDB repo, idempotent seeder
│   ├── services/scheduler.py       # Slot confirm, reschedule, conflict check, waitlist backfill
│   ├── agents/                     # Calling, Detail (+ guardrails), and Decision agents
│   ├── graph/                      # LangGraph state, nodes, conditional routing, workflow
│   └── cli/                        # simulate, run_batch, run_test_cases, inspect_db
├── tests/                          # Unit + integration tests (JSONL, RAG, routing, double-booking, 8 cases)
├── results/                        # Auto-generated report from run_test_cases
└── docs/
    ├── agent_flow.md               # Auto-exported Mermaid diagram from compiled LangGraph
    ├── integration_design.md       # Strictly 1-page APIs, webhooks, DB tables, failure handling
    ├── langsmith_traces.md         # Capture steps for 1 successful + 1 failed trace
    └── demo_script.md              # Timed 3-minute demo video script
```

---

## Why PostgreSQL vs. MongoDB? (Database Design Rationale)

| Database | Stored Data | Why It Belongs Here |
|---|---|---|
| **PostgreSQL** | `customers`, `technicians`, `visits`, `waiting_list`, `call_responses`, `final_schedule` | Strictly relational, transactional state requiring foreign keys, `CHECK` constraints, `do_not_call` compliance flags, and atomic row locking (`FOR UPDATE`). Most importantly, a **partial `UNIQUE` index** (`uq_final_schedule_tech_slot_active`) enforces at the database engine level that the same technician **cannot be double-booked** for the same date and slot, even under concurrent calls. |
| **MongoDB** | `call_transcripts`, `extracted_json`, `agent_decision_logs` | Variable-length conversational turns across English, Hindi (Devanagari), and Hinglish, evolving structured JSON extraction payloads, RAG retrieved chunks/scores, and append-only AI decision audit trails fit naturally as flexible documents indexed by `visit_id`, `call_id`, and `needs_human`. |

### Double-Booking Prevention

In `sql/schema.sql`:

```sql
CREATE UNIQUE INDEX IF NOT EXISTS uq_final_schedule_tech_slot_active
    ON final_schedule (technician_id, scheduled_date, time_slot)
    WHERE status = 'scheduled';
```

Historical `'cancelled'` rows remain preserved for audit, while any second active `'scheduled'` booking for the same `(technician_id, scheduled_date, time_slot)` is rejected by PostgreSQL and caught cleanly as `SlotAlreadyBookedError` in `src/services/scheduler.py`.

---

## Setup Steps

### 1. Python Environment

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\pip.exe install -r requirements.txt
```

### 2. Configure `.env`

```powershell
Copy-Item .env.example .env
```

Edit `.env` with:
- `OPENROUTER_API_KEY` — your OpenRouter API key (never committed).
- `OPENROUTER_MODEL` — any structured-output capable OpenRouter model (default `openai/gpt-4o-mini`).
- `EMBEDDING_PROVIDER` — `openrouter` (uses `OPENROUTER_EMBEDDING_MODEL`) or `local_tfidf` (local TF-IDF cosine similarity fallback if no embedding model is enabled).
- `POSTGRES_DSN` — your PostgreSQL connection URI.
- `MONGO_URI` / `MONGO_DB_NAME` — your MongoDB connection URI.
- `LANGSMITH_TRACING=true` + `LANGSMITH_API_KEY` — optional; enable when capturing traces.

### 3. Start PostgreSQL & MongoDB

**Option A — Docker Compose (recommended if Docker Desktop is installed):**
```powershell
docker compose up -d
```

**Option B — Native Windows / Cloud Services (no Docker required):**
- **PostgreSQL 18 (local):** Create database `voice_agent` using `psql` or pgAdmin:
  ```powershell
  psql -U postgres -c "CREATE DATABASE voice_agent;"
  ```
  Update `POSTGRES_DSN` in `.env` with your local `postgres` password.
- **MongoDB:** Install MongoDB Community Server locally (`mongodb://localhost:27017`), or create a free MongoDB Atlas cluster and paste its URI into `MONGO_URI`.

---

## How to Run & Verify

```powershell
# 1. Apply schemas and seed mock data (10 visits, 3 techs, 4 waitlist)
.\.venv\Scripts\python.exe -m src.db.seed --reset

# 2. Run all 10 tomorrow visits end-to-end
.\.venv\Scripts\python.exe -m src.cli.run_batch --reset

# 3. Run all 8 required assignment test cases & generate results/test_cases_report.md
.\.venv\Scripts\python.exe -m src.cli.run_test_cases

# 4. Run interactive single-call simulation (supports English, Devanagari Hindi, Hinglish)
.\.venv\Scripts\python.exe -m src.cli.simulate --visit V01

# 5. Inspect required PostgreSQL & MongoDB demo queries
.\.venv\Scripts\python.exe -m src.cli.inspect_db

# Or run raw SQL / mongosh scripts directly:
psql "$env:POSTGRES_DSN" -f sql/queries.sql
mongosh "$env:MONGO_URI/$env:MONGO_DB_NAME" scripts/mongo_queries.js

# 6. Export LangGraph flow diagram directly from code
.\.venv\Scripts\python.exe -m src.graph.workflow

# 7. Run automated test suite
.\.venv\Scripts\pytest.exe -v
```

> **Offline CI / Unit testing note:** If you want to test routing, guardrails, RAG retrieval, and DB operations before pasting an `OPENROUTER_API_KEY`, pass `--offline-fallback` to CLI scripts. Such runs are explicitly labeled `extraction_source="offline_guardrail"` in MongoDB — they are never misrepresented as LLM calls.

---

## Submission Artifacts Checklist

- **Code repository & setup steps:** This repo + `README.md`
- **LangGraph flow diagram:** [docs/agent_flow.md](docs/agent_flow.md)
- **1-page integration design:** [docs/integration_design.md](docs/integration_design.md)
- **LangSmith trace instructions (1 success + 1 failed):** [docs/langsmith_traces.md](docs/langsmith_traces.md)
- **10 Hindi/English/Hinglish JSONL samples:** [data/finetune_samples.jsonl](data/finetune_samples.jsonl)
- **8 test case results:** Generated by `python -m src.cli.run_test_cases` into `results/test_cases_report.md` and `results/test_cases_results.json`
- **3-minute demo video script:** [docs/demo_script.md](docs/demo_script.md)

---

## 20-Minute Technical Review Cheat Sheet

- **How does the graph prevent a technician visiting a locked home (Case 3)?**
  The Calling Agent saves DTMF `1`, then routes to the Detail Agent. The Detail Agent detects verbal contradiction (`intent_override='cancel', contradicts_initial_dtmf=True`), logs `override_cancel` alongside the initial `1` in PostgreSQL `call_responses`, cancels the visit, and backfills the freed slot from the waiting list.
- **How do you prevent hallucinated repair prices (Case 7)?**
  `data/faq_and_pricelist.md` intentionally contains only inspection charges (₹199) and routine servicing rates — not fault-specific repair prices. `FAQRagService` combines cosine-similarity retrieval, a deterministic unquotable-repair-cost guard, and a LangChain `RagGroundedAnswer` check. On a miss, it says it does not know and hands off to a human.
- **How do you stop double-booking under concurrency?**
  `SchedulerService` checks open technicians, frees old slots on reschedule, and relies on PostgreSQL's partial `UNIQUE` index `uq_final_schedule_tech_slot_active` as the atomic lock. Proven by `tests/test_double_booking.py` using `ThreadPoolExecutor`.
- **How does DND compliance work (Case 8)?**
  Saying *"Do not call me again"* (English/Hindi/Hinglish) sets `customers.do_not_call = TRUE` in PostgreSQL, cancels the visit, and backfills the slot. On every future run, the Calling Agent checks `do_not_call` first and blocks the call (`outcome='blocked_dnd'`) before dialing.
