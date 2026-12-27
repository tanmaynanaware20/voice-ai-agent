-- ==============================================================================
-- Voice AI Repair Agent — PostgreSQL Schema
-- Stores structured transactional entities that require ACID guarantees,
-- foreign keys, and database-level uniqueness to prevent double booking.
-- ==============================================================================

-- Clean drops are intentionally omitted in production migrations.
-- Use src/db/seed.py --reset for mock demo resets.

CREATE TABLE IF NOT EXISTS customers (
    customer_id        VARCHAR(16) PRIMARY KEY,
    full_name          VARCHAR(120) NOT NULL,
    phone              VARCHAR(24)  NOT NULL UNIQUE,   -- Mock numbers only (+91-00000xxxxx)
    preferred_language VARCHAR(16)  NOT NULL DEFAULT 'en'
                       CHECK (preferred_language IN ('en', 'hi', 'hinglish')),
    address_line       VARCHAR(255) NOT NULL,
    address_landmark   VARCHAR(255) NOT NULL,
    do_not_call        BOOLEAN      NOT NULL DEFAULT FALSE,
    dnd_reason         TEXT,
    dnd_updated_at     TIMESTAMPTZ,
    created_at         TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS technicians (
    technician_id      VARCHAR(16) PRIMARY KEY,
    full_name          VARCHAR(120) NOT NULL,
    phone              VARCHAR(24)  NOT NULL UNIQUE,   -- Mock numbers only
    specialty          VARCHAR(64)  NOT NULL,          -- Comma-separated appliance skills
    active             BOOLEAN      NOT NULL DEFAULT TRUE,
    created_at         TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS visits (
    visit_id           VARCHAR(16) PRIMARY KEY,
    customer_id        VARCHAR(16)  NOT NULL REFERENCES customers(customer_id) ON DELETE RESTRICT,
    technician_id      VARCHAR(16)  REFERENCES technicians(technician_id) ON DELETE SET NULL,
    appliance_type     VARCHAR(64)  NOT NULL,
    reported_issue     TEXT         NOT NULL,
    scheduled_date     DATE         NOT NULL,
    scheduled_slot     VARCHAR(16)  NOT NULL
                       CHECK (scheduled_slot IN ('09:00-11:00', '11:00-13:00', '14:00-16:00', '16:00-18:00')),
    address_landmark   VARCHAR(255) NOT NULL,
    status             VARCHAR(32)  NOT NULL DEFAULT 'booked'
                       CHECK (status IN (
                           'booked',
                           'confirmed',
                           'rescheduled',
                           'cancelled',
                           'cancelled_dnd',
                           'no_answer',
                           'needs_retry',
                           'pending_human',
                           'escalated_emergency'
                       )),
    urgency_level      VARCHAR(16)  NOT NULL DEFAULT 'normal'
                       CHECK (urgency_level IN ('normal', 'high', 'emergency')),
    safety_hazard      BOOLEAN      NOT NULL DEFAULT FALSE,
    needs_human        BOOLEAN      NOT NULL DEFAULT FALSE,
    notes              TEXT,
    created_at         TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at         TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS waiting_list (
    waitlist_id        VARCHAR(16) PRIMARY KEY,
    customer_id        VARCHAR(16)  NOT NULL REFERENCES customers(customer_id) ON DELETE RESTRICT,
    appliance_type     VARCHAR(64)  NOT NULL,
    reported_issue     TEXT         NOT NULL,
    preferred_date     DATE         NOT NULL,
    preferred_slot     VARCHAR(16)
                       CHECK (preferred_slot IS NULL OR preferred_slot IN ('09:00-11:00', '11:00-13:00', '14:00-16:00', '16:00-18:00')),
    priority           INTEGER      NOT NULL CHECK (priority >= 1),
    status             VARCHAR(24)  NOT NULL DEFAULT 'waiting'
                       CHECK (status IN ('waiting', 'assigned', 'expired', 'cancelled')),
    assigned_visit_id  VARCHAR(16)  REFERENCES visits(visit_id) ON DELETE SET NULL,
    created_at         TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at         TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS call_responses (
    response_id        BIGSERIAL    PRIMARY KEY,
    call_id            VARCHAR(64)  NOT NULL,
    visit_id           VARCHAR(16)  NOT NULL REFERENCES visits(visit_id) ON DELETE CASCADE,
    customer_id        VARCHAR(16)  NOT NULL REFERENCES customers(customer_id) ON DELETE RESTRICT,
    attempt_number     INTEGER      NOT NULL DEFAULT 1 CHECK (attempt_number >= 1),
    prompt_text        TEXT         NOT NULL,
    dtmf_key           VARCHAR(8),                     -- '1', '2', '3', '7', or NULL for no answer
    raw_text           TEXT,                           -- Free-text customer reply (Hindi/English/Hinglish)
    outcome            VARCHAR(32)  NOT NULL
                       CHECK (outcome IN (
                           'confirmed',
                           'cancelled',
                           'reschedule',
                           'wrong_key',
                           'no_answer',
                           'dnd',
                           'blocked_dnd',
                           'override_cancel',
                           'override_reschedule',
                           'human_handoff'
                       )),
    agent_reply        TEXT         NOT NULL,
    decision_reason    TEXT,
    created_at         TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS final_schedule (
    schedule_id        BIGSERIAL    PRIMARY KEY,
    technician_id      VARCHAR(16)  NOT NULL REFERENCES technicians(technician_id) ON DELETE RESTRICT,
    scheduled_date     DATE         NOT NULL,
    time_slot          VARCHAR(16)  NOT NULL
                       CHECK (time_slot IN ('09:00-11:00', '11:00-13:00', '14:00-16:00', '16:00-18:00')),
    visit_id           VARCHAR(16)  REFERENCES visits(visit_id) ON DELETE SET NULL,
    waitlist_id        VARCHAR(16)  REFERENCES waiting_list(waitlist_id) ON DELETE SET NULL,
    customer_id        VARCHAR(16)  NOT NULL REFERENCES customers(customer_id) ON DELETE RESTRICT,
    source             VARCHAR(24)  NOT NULL
                       CHECK (source IN ('booked', 'rescheduled', 'waitlist_backfill')),
    status             VARCHAR(24)  NOT NULL DEFAULT 'scheduled'
                       CHECK (status IN ('scheduled', 'cancelled', 'pending_human')),
    decision_reason    TEXT         NOT NULL,
    created_at         TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at         TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    CHECK (visit_id IS NOT NULL OR waitlist_id IS NOT NULL)
);

-- ==============================================================================
-- CRITICAL INTEGRITY CONSTRAINTS: Prevent double-booking at the DB level!
-- Even under concurrent requests, PostgreSQL rejects a second active 'scheduled'
-- booking for the same technician, date, and time slot.
-- ==============================================================================
CREATE UNIQUE INDEX IF NOT EXISTS uq_final_schedule_tech_slot_active
    ON final_schedule (technician_id, scheduled_date, time_slot)
    WHERE status = 'scheduled';

CREATE UNIQUE INDEX IF NOT EXISTS uq_final_schedule_visit_active
    ON final_schedule (visit_id)
    WHERE status = 'scheduled' AND visit_id IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS uq_final_schedule_waitlist_active
    ON final_schedule (waitlist_id)
    WHERE status = 'scheduled' AND waitlist_id IS NOT NULL;

-- Helpful lookup indexes
CREATE INDEX IF NOT EXISTS idx_visits_date_status
    ON visits (scheduled_date, status);

CREATE INDEX IF NOT EXISTS idx_waiting_list_status_priority
    ON waiting_list (preferred_date, status, priority);

CREATE INDEX IF NOT EXISTS idx_call_responses_visit
    ON call_responses (visit_id, attempt_number);

CREATE INDEX IF NOT EXISTS idx_customers_dnd
    ON customers (do_not_call)
    WHERE do_not_call = TRUE;
