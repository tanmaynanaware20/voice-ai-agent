# Voice AI Repair Agent — FixRight Home Care

An AI agent system built for my AI/ML internship assignment that simulates confirmation calls for a home appliance repair service.

The problem: FixRight Home Care has 10 repair visits booked for tomorrow, 3 technicians, and 4 customers on a waiting list (all mock data). Without confirming ahead of time, technicians end up visiting locked or unready homes.

What this project does:
1. Calling Agent — Starts every call with: "Press 1 to confirm tomorrow's visit, 2 to cancel, 3 to reschedule." Replies to every choice and saves every response (including wrong keys and no-answer attempts).
2. Detail Agent — Follows up with customers who confirm or reschedule, accepts free text in English, Hindi (Devanagari), or Hinglish, and converts it into structured JSON.
3. Decision Agent — Updates tomorrow's technician schedule, fills freed slots from the waiting list, sends urgent or unclear cases to a human, and gives a clear one-line reason for every decision.
4. RAG Assistant — Answers customer questions from our FAQ and price list (`data/faq_and_pricelist.md`). If the exact answer isn't there (like an unknown repair cost before inspection), it says so honestly and hands the case to a human.

Everything is wired together using LangGraph, LangChain (via OpenRouter), LangSmith tracing, PostgreSQL, and MongoDB Atlas.

---

## Quick Architecture View

```text
Start -> calling_agent
           ├── confirmed / reschedule (with text) -> detail_agent
           │     ├── customer asked a question    -> rag_qa_node -> decision_agent
           │     └── safety / DND / cancel / ok   -> decision_agent
           └── cancelled / wrong_key / no_answer / DND -> decision_agent

decision_agent
  ├── needs_human = True  -> human_handoff_node -> persist_node -> End
  └── needs_human = False -> persist_node -> End
```

The Mermaid diagram exported directly from the compiled LangGraph lives in [docs/agent_flow.md](docs/agent_flow.md).

---

## Why Two Databases? (PostgreSQL vs MongoDB)

The assignment asks to explain why each piece of data belongs where it does:

| Database | What We Store | Why It Fits |
|---|---|---|
| PostgreSQL | `customers`, `technicians`, `visits`, `waiting_list`, `call_responses`, `final_schedule` | Structured, relational data that needs foreign keys, strict `CHECK` rules, `do_not_call` flags, and atomic transactions. Most importantly, it prevents double-booking at the database level. |
| MongoDB | `call_transcripts`, `extracted_json`, `agent_decision_logs` | Variable-length multilingual conversations, evolving JSON extraction outputs, RAG retrieved chunks/scores, and append-only audit logs fit naturally as flexible documents. |

### How Double-Booking Is Prevented

Checking slot availability only in Python can break if two calls finish at the same instant. In `sql/schema.sql`, PostgreSQL enforces this directly with a partial unique index:

```sql
CREATE UNIQUE INDEX IF NOT EXISTS uq_final_schedule_tech_slot_active
    ON final_schedule (technician_id, scheduled_date, time_slot)
    WHERE status = 'scheduled';
```

Cancelled bookings stay in the table for history, while any second active booking for the same technician, date, and slot is rejected immediately by PostgreSQL. Our concurrent test in `tests/test_double_booking.py` verifies that when two requests race for the same slot, exactly one wins and the other gets rejected cleanly.

---

## Project Layout

```text
├── docker-compose.yml            # Optional local Postgres 16 + MongoDB 7 setup
├── requirements.txt
├── .env.example                  # Safe placeholder template (no real keys)
├── data/
│   ├── seed_data.json            # 10 visits, 3 technicians, 4 waitlist (mock only)
│   ├── faq_and_pricelist.md      # Custom FAQ & servicing price list for RAG
│   └── finetune_samples.jsonl    # 10 English/Hindi/Hinglish -> JSON examples
├── sql/
│   ├── schema.sql                # Tables, checks & anti-double-booking unique indexes
│   └── queries.sql               # Tomorrow's schedule by technician query
├── scripts/
│   └── mongo_queries.js          # Sample doc + human-handoff query
├── src/
│   ├── config.py                 # Loads .env & configures LangSmith
│   ├── schemas/models.py         # Pydantic models for structured output
│   ├── llm/client.py             # OpenRouter LangChain LLM & embeddings setup
│   ├── prompts/                  # Prompts for Calling, Detail, and RAG
│   ├── rag/                      # Markdown chunking, cosine search & grounded QA
│   ├── db/                       # Postgres repo, Mongo repo & mock data seeder
│   ├── services/scheduler.py     # Confirm, reschedule, conflicts & waitlist fill
│   ├── agents/                   # Calling, Detail (+ safety guards), Decision
│   ├── graph/                    # LangGraph state, nodes, routing & workflow
│   └── cli/                      # simulate, run_batch, run_test_cases, inspect_db
├── tests/                        # Unit + live integration tests (13 tests)
├── results/                      # Auto-generated 8-case report (MD + JSON)
└── docs/
    ├── agent_flow.md             # Auto-generated LangGraph diagram
    ├── integration_design.md     # 1-page architecture (APIs, webhooks, DB, failures)
    ├── langsmith_traces.md       # Real successful & failed trace links
    └── demo_script.md            # 3-minute video walkthrough script
```

---

## Setup Instructions (Windows / PowerShell)

### 1. Create a virtual environment and install packages

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\pip.exe install -r requirements.txt
```

### 2. Create your `.env` file

```powershell
Copy-Item .env.example .env
```

Open `.env` (not `.env.example`) and fill in your credentials:

- `OPENROUTER_API_KEY` — your OpenRouter key
- `OPENROUTER_MODEL` — default is `openai/gpt-4o-mini` (swap any structured-output model)
- `EMBEDDING_PROVIDER` — `openrouter` (uses `openai/text-embedding-3-small`) or `local_tfidf`
- `POSTGRES_DSN` — your PostgreSQL connection string for the `voice_agent` database
- `MONGO_URI` / `MONGO_DB_NAME` — your MongoDB Atlas (or local) connection string
- `LANGSMITH_TRACING=true` + `LANGSMITH_API_KEY` + `LANGSMITH_PROJECT` — optional for tracing
  - Tip: If your LangSmith dashboard URL starts with `https://aws.smith.langchain.com`, set `LANGSMITH_ENDPOINT=https://aws.api.smith.langchain.com`.

### 3. Start or connect PostgreSQL & MongoDB

- With Docker Compose: `docker compose up -d`
- Without Docker (native Windows / Atlas): Make sure your local PostgreSQL has a database named `voice_agent` and point `MONGO_URI` to MongoDB Atlas (or a local MongoDB server).

---

## Running the Project

```powershell
# 1. Apply schema and load mock data (10 visits, 3 techs, 4 waitlist)
.\.venv\Scripts\python.exe -m src.db.seed --reset

# 2. Run all 10 visits for tomorrow
.\.venv\Scripts\python.exe -m src.cli.run_batch --reset

# 3. Run all 8 required test cases and update results/test_cases_report.md
.\.venv\Scripts\python.exe -m src.cli.run_test_cases

# 4. Simulate one call interactively (English, Devanagari Hindi, or Hinglish)
.\.venv\Scripts\python.exe -m src.cli.simulate --visit V01

# 5. View tomorrow's Postgres schedule, a sample Mongo doc & human-handoff cases
.\.venv\Scripts\python.exe -m src.cli.inspect_db

# 6. Export the LangGraph flow diagram
.\.venv\Scripts\python.exe -m src.graph.workflow

# 7. Run the automated test suite (13 tests)
.\.venv\Scripts\pytest.exe -v
```

You can also run the standalone database query scripts directly:
```powershell
psql "$env:POSTGRES_DSN" -f sql/queries.sql
mongosh "$env:MONGO_URI/$env:MONGO_DB_NAME" scripts/mongo_queries.js
```

> If you ever hit a stale PostgreSQL password error in an older terminal window, run:
> `Remove-Item Env:POSTGRES_DSN, Env:PGPASSWORD -ErrorAction SilentlyContinue`
> or open a fresh terminal.

---

## Summary of the 8 Test Cases

All 8 required scenarios run end-to-end against PostgreSQL, MongoDB Atlas, and OpenRouter (`openai/gpt-4o-mini`). Full auto-generated results are in [results/test_cases_report.md](results/test_cases_report.md).

| Case | Scenario | What Our System Does |
|---:|---|---|
| 1 | Presses `7` | Logs wrong key attempts, retries, then hands off to human (`needs_retry`) |
| 2 | Does not answer | Logs no-answer attempts, holds the slot, queues retry/human follow-up |
| 3 | Presses `1`, then "Actually, I will not be home" | Catches contradiction, cancels visit so tech isn't wasted, fills slot from waiting list (`W02`) |
| 4 | "Come sometime after lunch, maybe" | Flags slot as ambiguous instead of guessing; escalates to human |
| 5 | Requests a full slot (`09:00-11:00`, 3/3 techs busy) | Prevents double-booking, suggests open alternatives, escalates to human |
| 6 | Reports a burning smell | Advises turning power off immediately and triggers `critical` human escalation |
| 7 | "How much will the repair cost?" | RAG refuses to guess fault repair cost, says it doesn't know, hands off to human |
| 8 | "Do not call me again" | Sets `do_not_call=TRUE` in Postgres, cancels & backfills (`W01`), blocks future calls (`blocked_dnd`) |

---

## Submission Links

- Flow diagram (LangGraph): [docs/agent_flow.md](docs/agent_flow.md)
- One-page integration design: [docs/integration_design.md](docs/integration_design.md)
- LangSmith traces (1 success + 1 failed): [docs/langsmith_traces.md](docs/langsmith_traces.md)
- 8 test case results: [results/test_cases_report.md](results/test_cases_report.md) | [results/test_cases_results.json](results/test_cases_results.json)
- 10 multilingual JSONL samples: [data/finetune_samples.jsonl](data/finetune_samples.jsonl)
- 3-minute demo script: [docs/demo_script.md](docs/demo_script.md)

---

## Quick Notes for the Technical Review

- How did you stop the LLM from missing emergencies or DND?
  We use LangChain structured output as the main extractor, backed by a lightweight deterministic guardrail layer for safety hazards, DND opt-outs, verbal contradictions, and vague time phrases.
- How does RAG avoid making up prices?
  The FAQ only lists our inspection fee (INR 199) and routine servicing rates — never fault-specific repair costs. Both a repair-cost policy check and a groundedness check ensure unknown prices go straight to a human.
- Why keep `offline_guardrail`?
  Only for fast offline unit testing when no API key is present (`--offline-fallback`). Every live test run and the saved report use `openrouter:openai/gpt-4o-mini` and `openrouter:openai/text-embedding-3-small`, and MongoDB records which source was used.
- What's up with the two `human_handoff` rows in Case 6?
  One logs the immediate emergency safety alert inside `detail_agent`, and the second logs the formal ticket handoff inside `human_handoff_node`. Both are kept for audit clarity.
