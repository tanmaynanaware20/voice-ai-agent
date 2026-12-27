# Integration Design — Plugging Voice AI Agent into an Existing Booking Platform

> **Scope:** One-page, no-code architecture showing APIs, webhooks, database tables, and failure handling.

```mermaid
flowchart LR
    BP["Existing Booking Platform / CRM"]
    Q["Job Queue + Scheduler"]
    VA["Voice AI Agent Service (LangGraph + LangChain)"]
    RAG["FAQ & Price-List RAG"]
    TEL["Telephony Provider (Twilio / Exotel)"]
    CUST["Customer Phone"]
    PG["PostgreSQL (Transactional)"]
    MG["MongoDB (Transcripts & Audit)"]
    HD["Human Support Queue / Dashboard"]
    LS["LangSmith (Traces & Alerts)"]

    BP -->|"REST: POST /calls/schedule"| Q
    Q --> VA
    VA <--> RAG
    VA -->|"REST: Outbound Call"| TEL
    TEL <-->|"Voice / DTMF"| CUST
    TEL -->|"Webhook: /webhooks/telephony"| VA
    VA -->|"ACID Write + UNIQUE lock"| PG
    VA -->|"Transcripts / JSON / Logs"| MG
    VA -->|"Webhook: /webhooks/handoff"| HD
    VA -->|"Webhook: /webhooks/booking-sync"| BP
    VA -.->|"Traces"| LS
```

## 1. REST APIs

| Direction | Endpoint | Purpose | Key Payload / Protection |
|---|---|---|---|
| Platform → Agent | `POST /v1/calls/schedule` | Enqueue tomorrow's visits for confirmation calls | `visit_id`, `customer_id`, `slot`, `Idempotency-Key` |
| Platform → Agent | `GET /v1/schedule?date=YYYY-MM-DD` | Fetch final technician schedule & one-line reasons | Read-only; paginated |
| Agent → Platform | `GET /v1/slots/availability` | Live check of technician capacity & skills | `date`, `time_slot`, `appliance_type` |
| Agent → Platform | `PATCH /v1/visits/{id}/status` | Sync `confirmed`, `rescheduled`, `cancelled`, `pending_human` | Optimistic lock (`version`) |
| Agent → Platform | `POST /v1/customers/{id}/dnd` | Persist permanent Do-Not-Call opt-out across CRM | `reason`, `consent_timestamp` |

## 2. Webhooks (Signed with HMAC-SHA256 + Idempotency IDs)

| Event | Direction | Trigger & Payload |
|---|---|---|
| `call.status` | Telephony → Agent | `answered`, `no_answer`, `busy`, `failed`, `duration_sec`, `attempt_number` |
| `call.input` | Telephony → Agent | DTMF key (`1`/`2`/`3`/invalid) or STT transcript (`en`/`hi`/`hinglish`) |
| `handoff.created` | Agent → Human Desk | `visit_id`, `priority` (`critical`/`high`/`medium`/`low`), reason, transcript link |
| `visit.backfilled` | Agent → Platform | Freed slot filled from waiting list (`old_visit_id`, `waitlist_id`, `tech_id`, `slot`) |

## 3. Database Tables & Ownership

| Store | Existing Platform Tables | Voice AI Service Tables / Collections | Purpose |
|---|---|---|---|
| **PostgreSQL** | `customers`, `technicians`, `visits`, `waiting_list` | `call_responses`, `final_schedule` | ACID state, foreign keys, `do_not_call` flag, **partial `UNIQUE (technician_id, scheduled_date, time_slot) WHERE status='scheduled'`** to stop double-booking |
| **MongoDB** | *(none required)* | `call_transcripts`, `extracted_json`, `agent_decision_logs` | Variable-length Hindi/English transcripts, evolving JSON extraction schema, RAG chunks/scores, human-handoff query (`needs_human: true`) |

## 4. Failure Handling & Guardrails

| Failure Mode | Mitigation Strategy |
|---|---|
| **No answer / busy / dropped call** | Log every attempt to `call_responses`; retry with backoff (up to 2 attempts), then hold slot & notify human callback queue |
| **Invalid DTMF key** | Reprompt once; save every invalid key; after max retries route to human (`needs_retry`) instead of wrongly cancelling |
| **LLM timeout / rate limit / bad JSON** | 2 retries with exponential backoff; Pydantic validation; circuit breaker routes to human handoff with raw transcript intact |
| **RAG miss / unknown repair price** | Similarity + groundedness gate; forbid guessed prices; explicit *"I don't know"* reply + immediate human handoff |
| **Double-booking race condition** | Transactional `FOR UPDATE` + PostgreSQL `UNIQUE` index rejects second writer; return nearest open slots + escalate |
| **Safety hazard (burning smell/smoke)** | Deterministic guardrail bypasses LLM latency; advise immediate power-off + `critical` SLA alert to emergency human desk |
| **Webhook delivery failure / outage** | Respond `200` after queueing; retry 3× (10s/60s/5m); move poisoned events to Dead-Letter Queue (DLQ) with alert |
| **DND compliance breach risk** | Pre-call hard check on `customers.do_not_call = TRUE` inside Calling Agent blocks dialer before Telephony API call |
