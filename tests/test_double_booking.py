"""Verify PostgreSQL UNIQUE constraint prevents sequential AND concurrent double-booking."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest

from src.config import load_settings
from src.db.postgres_repo import PostgresRepository, SlotAlreadyBookedError


def _pg_available() -> bool:
    try:
        return PostgresRepository(load_settings().postgres_dsn).ping()
    except Exception:
        return False


def _seed_postgres_only(settings) -> PostgresRepository:
    pg = PostgresRepository(settings.postgres_dsn)
    pg.apply_schema()
    pg.reset_tables()
    import json
    data = json.loads(settings.seed_data_path.read_text(encoding="utf-8"))
    target_date = settings.simulation_date
    with pg.connect() as conn:
        with conn.cursor() as cur:
            for tech in data["technicians"]:
                cur.execute(
                    "INSERT INTO technicians (technician_id, full_name, phone, specialty, active) VALUES (%s,%s,%s,%s,%s)",
                    (tech["technician_id"], tech["full_name"], tech["phone"], tech["specialty"], tech["active"]),
                )
            for cust in data["customers"]:
                cur.execute(
                    "INSERT INTO customers (customer_id, full_name, phone, preferred_language, address_line, address_landmark) VALUES (%s,%s,%s,%s,%s,%s)",
                    (cust["customer_id"], cust["full_name"], cust["phone"], cust["preferred_language"], cust["address_line"], cust["address_landmark"]),
                )
            for visit in data["visits"]:
                cur.execute(
                    "INSERT INTO visits (visit_id, customer_id, technician_id, appliance_type, reported_issue, scheduled_date, scheduled_slot, address_landmark, status) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'booked')",
                    (visit["visit_id"], visit["customer_id"], visit["technician_id"], visit["appliance_type"], visit["reported_issue"], target_date, visit["scheduled_slot"], visit["address_landmark"]),
                )
                cur.execute(
                    "INSERT INTO final_schedule (technician_id, scheduled_date, time_slot, visit_id, waitlist_id, customer_id, source, status, decision_reason) VALUES (%s,%s,%s,%s,NULL,%s,'booked','scheduled','seed')",
                    (visit["technician_id"], target_date, visit["scheduled_slot"], visit["visit_id"], visit["customer_id"]),
                )
            for wl in data["waiting_list"]:
                cur.execute(
                    "INSERT INTO waiting_list (waitlist_id, customer_id, appliance_type, reported_issue, preferred_date, preferred_slot, priority, status) VALUES (%s,%s,%s,%s,%s,%s,%s,'waiting')",
                    (wl["waitlist_id"], wl["customer_id"], wl["appliance_type"], wl["reported_issue"], target_date, wl["preferred_slot"], wl["priority"]),
                )
        conn.commit()
    return pg


@pytest.mark.skipif(not _pg_available(), reason="PostgreSQL is not reachable with current POSTGRES_DSN")
def test_sequential_double_booking_rejected() -> None:
    settings = load_settings()
    pg = _seed_postgres_only(settings)

    # T1 is already booked on 09:00-11:00 tomorrow by seeded visit V01.
    with pytest.raises(SlotAlreadyBookedError):
        pg.insert_schedule_entry(
            technician_id="T1",
            scheduled_date=settings.simulation_date,
            time_slot="09:00-11:00",
            customer_id="C11",
            source="waitlist_backfill",
            decision_reason="Duplicate attempt should fail at DB layer.",
            waitlist_id="W01",
        )


@pytest.mark.skipif(not _pg_available(), reason="PostgreSQL is not reachable with current POSTGRES_DSN")
def test_concurrent_double_booking_allows_exactly_one_winner() -> None:
    settings = load_settings()
    pg = _seed_postgres_only(settings)

    def _try_book(waitlist_id: str, customer_id: str) -> str:
        try:
            pg.insert_schedule_entry(
                technician_id="T2",
                scheduled_date=settings.simulation_date,
                time_slot="16:00-18:00",  # Open slot for T2 after seed
                customer_id=customer_id,
                source="waitlist_backfill",
                decision_reason=f"Concurrent test {waitlist_id}",
                waitlist_id=waitlist_id,
            )
            return "booked"
        except SlotAlreadyBookedError:
            return "rejected"

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_try_book, "W01", "C11")
        f2 = pool.submit(_try_book, "W02", "C12")
        outcomes = sorted([f1.result(), f2.result()])

    assert outcomes == ["booked", "rejected"], f"Expected exactly 1 winner, got {outcomes}"
