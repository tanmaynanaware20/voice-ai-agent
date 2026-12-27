-- ==============================================================================
-- Required Demo Query: Tomorrow's Schedule by Technician
-- Run against PostgreSQL after running the batch or test cases:
--   psql "$POSTGRES_DSN" -f sql/queries.sql
-- ==============================================================================

SELECT
    t.technician_id,
    t.full_name              AS technician_name,
    fs.scheduled_date,
    fs.time_slot,
    fs.status                AS schedule_status,
    fs.source                AS assignment_source,
    COALESCE(fs.visit_id, fs.waitlist_id) AS ref_id,
    c.full_name              AS customer_name,
    c.phone                  AS customer_phone,
    COALESCE(v.appliance_type, w.appliance_type) AS appliance,
    COALESCE(v.reported_issue, w.reported_issue) AS problem,
    c.address_landmark       AS landmark,
    fs.decision_reason
FROM final_schedule fs
JOIN technicians t ON t.technician_id = fs.technician_id
JOIN customers c   ON c.customer_id   = fs.customer_id
LEFT JOIN visits v ON v.visit_id      = fs.visit_id
LEFT JOIN waiting_list w ON w.waitlist_id = fs.waitlist_id
WHERE fs.scheduled_date = CURRENT_DATE + INTERVAL '1 day'
ORDER BY t.full_name ASC, fs.time_slot ASC, fs.status ASC;

-- ==============================================================================
-- Bonus Diagnostic Queries (useful during the 20-minute review)
-- ==============================================================================

-- 1. All saved call responses (including wrong keys, no answer, DND, overrides)
SELECT
    response_id,
    visit_id,
    customer_id,
    attempt_number,
    dtmf_key,
    outcome,
    decision_reason,
    created_at
FROM call_responses
ORDER BY created_at DESC
LIMIT 30;

-- 2. Customers flagged Do-Not-Call (compliance check)
SELECT customer_id, full_name, phone, do_not_call, dnd_reason, dnd_updated_at
FROM customers
WHERE do_not_call = TRUE;

-- 3. Waiting list status after backfill
SELECT waitlist_id, customer_id, appliance_type, preferred_date, preferred_slot, priority, status
FROM waiting_list
ORDER BY priority ASC;
