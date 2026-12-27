"""PostgreSQL repository for transactional repair scheduling data.

Uses psycopg 3 with explicit transactions and row-level locking where needed.
Double-booking is prevented both transactionally and by the partial UNIQUE index
`uq_final_schedule_tech_slot_active` in `sql/schema.sql`.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Optional

import psycopg
from psycopg.rows import dict_row

from src.config import PROJECT_ROOT, VALID_SLOTS


class SlotAlreadyBookedError(RuntimeError):
    """Raised when PostgreSQL rejects a duplicate (technician, date, slot) booking."""


class PostgresRepository:
    def __init__(self, dsn: str) -> None:
        self.dsn = dsn

    @contextmanager
    def connect(self) -> Iterator[psycopg.Connection]:
        with psycopg.connect(self.dsn, row_factory=dict_row) as conn:
            yield conn

    def ping(self) -> bool:
        with self.connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1 AS ok;")
                row = cur.fetchone()
                return bool(row and row["ok"] == 1)

    def apply_schema(self, schema_path: Optional[Path] = None) -> None:
        path = schema_path or (PROJECT_ROOT / "sql" / "schema.sql")
        sql = path.read_text(encoding="utf-8")
        with self.connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql)
            conn.commit()

    def reset_tables(self) -> None:
        """Truncate all mock-demo tables safely in dependency order."""
        with self.connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    TRUNCATE TABLE
                        final_schedule,
                        call_responses,
                        waiting_list,
                        visits,
                        technicians,
                        customers
                    RESTART IDENTITY CASCADE;
                    """
                )
            conn.commit()

    # ------------------------------------------------------------------
    # Reads
    # ------------------------------------------------------------------

    def get_visit_context(self, visit_id: str) -> dict[str, Any]:
        with self.connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        v.*,
                        c.full_name          AS customer_name,
                        c.phone              AS customer_phone,
                        c.preferred_language AS preferred_language,
                        c.address_line       AS address_line,
                        c.do_not_call        AS do_not_call,
                        c.dnd_reason         AS dnd_reason,
                        t.full_name          AS technician_name,
                        t.specialty          AS technician_specialty
                    FROM visits v
                    JOIN customers c ON c.customer_id = v.customer_id
                    LEFT JOIN technicians t ON t.technician_id = v.technician_id
                    WHERE v.visit_id = %s;
                    """,
                    (visit_id,),
                )
                row = cur.fetchone()
                if not row:
                    raise KeyError(f"Visit not found: {visit_id}")
                return dict(row)

    def list_visits_for_date(self, target_date: date) -> list[dict[str, Any]]:
        with self.connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        v.*,
                        c.full_name   AS customer_name,
                        c.phone       AS customer_phone,
                        c.do_not_call AS do_not_call,
                        t.full_name   AS technician_name
                    FROM visits v
                    JOIN customers c ON c.customer_id = v.customer_id
                    LEFT JOIN technicians t ON t.technician_id = v.technician_id
                    WHERE v.scheduled_date = %s
                    ORDER BY v.visit_id ASC;
                    """,
                    (target_date,),
                )
                return [dict(r) for r in cur.fetchall()]

    def list_technicians(self, active_only: bool = True) -> list[dict[str, Any]]:
        with self.connect() as conn:
            with conn.cursor() as cur:
                if active_only:
                    cur.execute(
                        "SELECT * FROM technicians WHERE active = TRUE ORDER BY technician_id;"
                    )
                else:
                    cur.execute("SELECT * FROM technicians ORDER BY technician_id;")
                return [dict(r) for r in cur.fetchall()]

    def get_table_counts(self) -> dict[str, int]:
        tables = [
            "customers",
            "technicians",
            "visits",
            "waiting_list",
            "call_responses",
            "final_schedule",
        ]
        counts: dict[str, int] = {}
        with self.connect() as conn:
            with conn.cursor() as cur:
                for tbl in tables:
                    cur.execute(f"SELECT COUNT(*) AS cnt FROM {tbl};")
                    counts[tbl] = int(cur.fetchone()["cnt"])
        return counts

    def get_call_responses_for_visit(self, visit_id: str) -> list[dict[str, Any]]:
        with self.connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT * FROM call_responses
                    WHERE visit_id = %s
                    ORDER BY attempt_number ASC, response_id ASC;
                    """,
                    (visit_id,),
                )
                return [dict(r) for r in cur.fetchall()]

    def get_schedule_by_technician(self, target_date: date) -> list[dict[str, Any]]:
        """Execute the required demo query: tomorrow's schedule by technician."""
        with self.connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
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
                    WHERE fs.scheduled_date = %s
                    ORDER BY t.full_name ASC, fs.time_slot ASC, fs.status ASC;
                    """,
                    (target_date,),
                )
                return [dict(r) for r in cur.fetchall()]

    # ------------------------------------------------------------------
    # Writes
    # ------------------------------------------------------------------

    def log_call_response(
        self,
        *,
        call_id: str,
        visit_id: str,
        customer_id: str,
        attempt_number: int,
        prompt_text: str,
        dtmf_key: Optional[str],
        raw_text: Optional[str],
        outcome: str,
        agent_reply: str,
        decision_reason: Optional[str] = None,
    ) -> int:
        with self.connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO call_responses (
                        call_id, visit_id, customer_id, attempt_number,
                        prompt_text, dtmf_key, raw_text, outcome,
                        agent_reply, decision_reason
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING response_id;
                    """,
                    (
                        call_id,
                        visit_id,
                        customer_id,
                        attempt_number,
                        prompt_text,
                        dtmf_key,
                        raw_text,
                        outcome,
                        agent_reply,
                        decision_reason,
                    ),
                )
                response_id = int(cur.fetchone()["response_id"])
            conn.commit()
            return response_id

    def mark_customer_dnd(self, customer_id: str, reason: str) -> None:
        with self.connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE customers
                    SET do_not_call = TRUE,
                        dnd_reason = %s,
                        dnd_updated_at = %s
                    WHERE customer_id = %s;
                    """,
                    (reason, datetime.now(timezone.utc), customer_id),
                )
            conn.commit()

    def update_visit_status(
        self,
        visit_id: str,
        *,
        status: str,
        urgency_level: Optional[str] = None,
        safety_hazard: Optional[bool] = None,
        needs_human: Optional[bool] = None,
        reported_issue: Optional[str] = None,
        address_landmark: Optional[str] = None,
        scheduled_slot: Optional[str] = None,
        technician_id: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> None:
        fields = ["status = %s", "updated_at = NOW()"]
        params: list[Any] = [status]

        optional_map = {
            "urgency_level": urgency_level,
            "safety_hazard": safety_hazard,
            "needs_human": needs_human,
            "reported_issue": reported_issue,
            "address_landmark": address_landmark,
            "scheduled_slot": scheduled_slot,
            "technician_id": technician_id,
            "notes": notes,
        }
        for col, val in optional_map.items():
            if val is not None:
                fields.append(f"{col} = %s")
                params.append(val)

        params.append(visit_id)
        sql = f"UPDATE visits SET {', '.join(fields)} WHERE visit_id = %s;"
        with self.connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, tuple(params))
            conn.commit()

    def insert_schedule_entry(
        self,
        *,
        technician_id: str,
        scheduled_date: date,
        time_slot: str,
        customer_id: str,
        source: str,
        decision_reason: str,
        visit_id: Optional[str] = None,
        waitlist_id: Optional[str] = None,
        status: str = "scheduled",
    ) -> int:
        """Insert a schedule slot; raises SlotAlreadyBookedError on double booking."""
        try:
            with self.connect() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO final_schedule (
                            technician_id, scheduled_date, time_slot,
                            visit_id, waitlist_id, customer_id,
                            source, status, decision_reason
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                        RETURNING schedule_id;
                        """,
                        (
                            technician_id,
                            scheduled_date,
                            time_slot,
                            visit_id,
                            waitlist_id,
                            customer_id,
                            source,
                            status,
                            decision_reason,
                        ),
                    )
                    schedule_id = int(cur.fetchone()["schedule_id"])
                conn.commit()
                return schedule_id
        except psycopg.errors.UniqueViolation as exc:
            raise SlotAlreadyBookedError(
                f"Double booking blocked by PostgreSQL UNIQUE constraint: "
                f"technician={technician_id}, date={scheduled_date}, slot={time_slot}"
            ) from exc

    def cancel_active_schedule_for_visit(
        self, visit_id: str, reason: str
    ) -> Optional[dict[str, Any]]:
        """Mark a visit's active schedule slot cancelled and return freed slot info."""
        with self.connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE final_schedule
                    SET status = 'cancelled',
                        decision_reason = %s,
                        updated_at = NOW()
                    WHERE visit_id = %s AND status = 'scheduled'
                    RETURNING technician_id, scheduled_date, time_slot, schedule_id;
                    """,
                    (reason, visit_id),
                )
                row = cur.fetchone()
            conn.commit()
            return dict(row) if row else None

    def find_compatible_waiting_customer(
        self,
        *,
        scheduled_date: date,
        time_slot: str,
        technician_specialty: str,
    ) -> Optional[dict[str, Any]]:
        """Find highest-priority waiting-list customer eligible for the freed slot."""
        skills = {s.strip().lower() for s in technician_specialty.split(",") if s.strip()}
        with self.connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT w.*, c.full_name AS customer_name, c.do_not_call
                    FROM waiting_list w
                    JOIN customers c ON c.customer_id = w.customer_id
                    WHERE w.preferred_date = %s
                      AND w.status = 'waiting'
                      AND c.do_not_call = FALSE
                      AND (w.preferred_slot IS NULL OR w.preferred_slot = %s)
                    ORDER BY w.priority ASC, w.waitlist_id ASC;
                    """,
                    (scheduled_date, time_slot),
                )
                candidates = [dict(r) for r in cur.fetchall()]

        # Prefer exact appliance skill match; fallback to any active candidate if none match strictly.
        for cand in candidates:
            if cand["appliance_type"].strip().lower() in skills:
                return cand
        return candidates[0] if candidates else None

    def assign_waitlist_to_slot(
        self,
        *,
        waitlist_id: str,
        technician_id: str,
        scheduled_date: date,
        time_slot: str,
        customer_id: str,
        reason: str,
    ) -> int:
        """Atomically promote a waiting-list customer into a freed technician slot."""
        try:
            with self.connect() as conn:
                with conn.cursor() as cur:
                    # Lock the waiting-list row to avoid double-promotion under concurrency.
                    cur.execute(
                        """
                        SELECT status FROM waiting_list
                        WHERE waitlist_id = %s FOR UPDATE;
                        """,
                        (waitlist_id,),
                    )
                    wrow = cur.fetchone()
                    if not wrow or wrow["status"] != "waiting":
                        raise RuntimeError(f"Waitlist entry {waitlist_id} is no longer waiting.")

                    cur.execute(
                        """
                        INSERT INTO final_schedule (
                            technician_id, scheduled_date, time_slot,
                            visit_id, waitlist_id, customer_id,
                            source, status, decision_reason
                        ) VALUES (%s, %s, %s, NULL, %s, %s, 'waitlist_backfill', 'scheduled', %s)
                        RETURNING schedule_id;
                        """,
                        (
                            technician_id,
                            scheduled_date,
                            time_slot,
                            waitlist_id,
                            customer_id,
                            reason,
                        ),
                    )
                    schedule_id = int(cur.fetchone()["schedule_id"])

                    cur.execute(
                        """
                        UPDATE waiting_list
                        SET status = 'assigned', updated_at = NOW()
                        WHERE waitlist_id = %s;
                        """,
                        (waitlist_id,),
                    )
                conn.commit()
                return schedule_id
        except psycopg.errors.UniqueViolation as exc:
            raise SlotAlreadyBookedError(
                f"Cannot backfill occupied slot: tech={technician_id}, date={scheduled_date}, slot={time_slot}"
            ) from exc

    def find_available_technicians_for_slot(
        self,
        *,
        scheduled_date: date,
        time_slot: str,
        appliance_type: str,
        exclude_visit_id: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        """Return active technicians with no active booking in the given slot."""
        with self.connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT t.*
                    FROM technicians t
                    WHERE t.active = TRUE
                      AND NOT EXISTS (
                          SELECT 1
                          FROM final_schedule fs
                          WHERE fs.technician_id = t.technician_id
                            AND fs.scheduled_date = %s
                            AND fs.time_slot = %s
                            AND fs.status = 'scheduled'
                            AND (%s::varchar IS NULL OR fs.visit_id IS DISTINCT FROM %s::varchar)
                      )
                    ORDER BY t.technician_id ASC;
                    """,
                    (scheduled_date, time_slot, exclude_visit_id, exclude_visit_id),
                )
                free_techs = [dict(r) for r in cur.fetchall()]

        # Rank skill-matched technicians first.
        appliance_lc = appliance_type.strip().lower()
        free_techs.sort(
            key=lambda t: (
                0 if appliance_lc in {s.strip().lower() for s in t["specialty"].split(",")} else 1,
                t["technician_id"],
            )
        )
        return free_techs

    def suggest_alternative_slots(
        self,
        *,
        scheduled_date: date,
        appliance_type: str,
        exclude_slot: str,
    ) -> list[str]:
        """List alternative slots tomorrow where at least one technician is free."""
        alternatives: list[str] = []
        for slot in VALID_SLOTS:
            if slot == exclude_slot:
                continue
            free = self.find_available_technicians_for_slot(
                scheduled_date=scheduled_date,
                time_slot=slot,
                appliance_type=appliance_type,
            )
            if free:
                alternatives.append(slot)
        return alternatives
