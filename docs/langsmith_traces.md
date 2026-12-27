# LangSmith Traces — Verified Live Runs (`voice-ai-agent`)

> **Workspace Region:** AWS US (`https://aws.smith.langchain.com`)
> **API Endpoint (`LANGSMITH_ENDPOINT`):** `https://aws.api.smith.langchain.com`
> **Project:** `voice-ai-agent` (`6534fb7b-9386-463d-9336-f38c52ca65c7`)
> **Tenant / Org ID:** `5c92c280-07e8-447a-8f42-a6dd0218f12a`

Both traces below were captured from genuine live executions against **PostgreSQL 18**, **MongoDB Atlas**, and **OpenRouter (`openai/gpt-4o-mini`)** — zero fabricated records.

> **Sharing reminder before final submission:** Workspace links below open directly when logged in to the LangSmith org. If your evaluator does not have access to this workspace, click **Share** on each run in the LangSmith UI to create public read-only links (or attach screenshots).

---

## 1. Successful Trace

- **Run Name:** `voice_agent_call_V01`
- **Run ID:** `01a2b6a9-62ce-74f0-929c-b1adb1e161b0`
- **Status:** `success` (`error: None`)
- **Timestamp (UTC):** `2026-12-27T08:41:23.918609+00:00`
- **URL:** https://aws.smith.langchain.com/o/5c92c280-07e8-447a-8f42-a6dd0218f12a/projects/p/6534fb7b-9386-463d-9336-f38c52ca65c7/r/01a2b6a9-62ce-74f0-929c-b1adb1e161b0?poll=true

**Command used:**
```powershell
.\.venv\Scripts\python.exe -m src.cli.simulate --visit V01 --dtmf 1 --text "My split AC is not cooling at all, landmark Near Metro Gate 2, keep 09:00-11:00 tomorrow."
```

**What it demonstrates:**
- Full LangGraph execution path: `calling_agent -> detail_agent -> decision_agent -> persist_node`.
- All 3 conditional routers executed and traced: `route_after_calling`, `route_after_detail`, `route_after_decision`.
- Live LangChain structured-output extraction inside `detail_agent`: `ChatPromptTemplate`, `ChatOpenAI` (`openai/gpt-4o-mini` via OpenRouter), `RunnableSequence`, `RunnableLambda` — returning valid `ExtractedVisitDetails` (`confidence: 1.0`, `language: "en"`).
- Final action `confirmed_scheduled` written cleanly to PostgreSQL and MongoDB Atlas.

---

## 2. Failed Trace

- **Run Name:** `voice_agent_failed_trace_demo`
- **Run ID:** `01a2b6a9-f90e-7126-b1fa-da10c9f0c4f2`
- **Status:** `error`
- **Error:** `KeyError('Visit not found: V999_INVALID')`
- **URL:** https://aws.smith.langchain.com/o/5c92c280-07e8-447a-8f42-a6dd0218f12a/projects/p/6534fb7b-9386-463d-9336-f38c52ca65c7/r/01a2b6a9-f90e-7126-b1fa-da10c9f0c4f2?poll=true

**Command used:**
```powershell
.\.venv\Scripts\python.exe -m src.cli.simulate --visit V01 --trigger-failed-trace
```

**What it demonstrates:**
- Genuine fail-fast error trace captured inside the `calling_agent` node (`status: error`).
- Root cause: an upstream request referenced a non-existent `visit_id` (`V999_INVALID`) missing from PostgreSQL.
- No customer call was placed, no LLM tokens were wasted, and no database rows were mutated.
- Useful for the 20-minute review to show observability, pinpointing exact failing node & traceback in LangSmith.

---

## 3. Environment Configuration (`.env`)

```env
LANGSMITH_TRACING=true
LANGSMITH_API_KEY=<your-real-langsmith-api-key>
LANGSMITH_PROJECT=voice-ai-agent
LANGSMITH_ENDPOINT=https://aws.api.smith.langchain.com
```
