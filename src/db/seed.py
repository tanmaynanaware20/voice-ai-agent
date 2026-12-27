"""Idempotent database schema setup and mock-data seeder.

Usage:
    python -m src.db.seed --reset
"""

from __future__ import annotations

import argparse
import json
from typing import Optional

from src.config import Settings, load_settings
from src.db.mongo_repo import MongoRepository
from src.db.postgres_repo import PostgresRepository


def seed_databases(
    settings: Optional[Settings] = None,
    *,
    reset: bool = True,
    seed_initial_schedule: bool = True,
) -> dict[str, dict[str, int]]:
    """Apply schemas and seed PostgreSQL + MongoDB with mock data for tomorrow."""
    cfg = settings or load_settings()
    data = json.loads(cfg.seed_data_path.read_text(encoding="utf-8"))
    target_date = cfg.simulation_date

    pg = PostgresRepository(cfg.postgres_dsn)
    mongo = MongoRepository(cfg.mongo_uri, cfg.mongo_db_name)

    try:
        pg.apply_schema()
        mongo.ensure_indexes()

        if reset:
            pg.reset_tables()
            mongo.reset_collections()

        with pg.connect() as conn:
            with conn.cursor() as cur:
                for tech in data["technicians"]:
                    cur.execute(
                        """
                        INSERT INTO technicians (technician_id, full_name, phone, specialty, active)
                        VALUES (%s, %s, %s, %s, %s)
                        ON CONFLICT (technician_id) DO NOTHING;
                        """,
                        (
                            tech["technician_id"],
                            tech["full_name"],
                            tech["phone"],
                            tech["specialty"],
                            tech["active"],
                        ),
                    )

                for cust in data["customers"]:
                    cur.execute(
                        """
                        INSERT INTO customers (
                            customer_id, full_name, phone, preferred_language,
                            address_line, address_landmark
                        ) VALUES (%s, %s, %s, %s, %s, %s)
                        ON CONFLICT (customer_id) DO NOTHING;
                        """,
                        (
                            cust["customer_id"],
                            cust["full_name"],
                            cust["phone"],
                            cust["preferred_language"],
                            cust["address_line"],
                            cust["address_landmark"],
                        ),
                    )

                for visit in data["visits"]:
                    cur.execute(
                        """
                        INSERT INTO visits (
                            visit_id, customer_id, technician_id, appliance_type,
                            reported_issue, scheduled_date, scheduled_slot,
                            address_landmark, status
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'booked')
                        ON CONFLICT (visit_id) DO NOTHING;
                        """,
                        (
                            visit["visit_id"],
                            visit["customer_id"],
                            visit["technician_id"],
                            visit["appliance_type"],
                            visit["reported_issue"],
                            target_date,
                            visit["scheduled_slot"],
                            visit["address_landmark"],
                        ),
                    )

                    # Pre-populate tomorrow's initial booked slots in final_schedule so
                    # slot capacity checks (e.g. 09:00-11:00 = 3/3 full) work against REAL DB rows.
                    if seed_initial_schedule:
                        cur.execute(
                            """
                            INSERT INTO final_schedule (
                                technician_id, scheduled_date, time_slot,
                                visit_id, waitlist_id, customer_id,
                                source, status, decision_reason
                            ) VALUES (%s, %s, %s, %s, NULL, %s, 'booked', 'scheduled', %s)
                            ON CONFLICT DO NOTHING;
                            """,
                            (
                                visit["technician_id"],
                                target_date,
                                visit["scheduled_slot"],
                                visit["visit_id"],
                                visit["customer_id"],
                                "Initial booking awaiting confirmation call.",
                            ),
                        )

                for wl in data["waiting_list"]:
                    cur.execute(
                        """
                        INSERT INTO waiting_list (
                            waitlist_id, customer_id, appliance_type,
                            reported_issue, preferred_date, preferred_slot,
                            priority, status
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, 'waiting')
                        ON CONFLICT (waitlist_id) DO NOTHING;
                        """,
                        (
                            wl["waitlist_id"],
                            wl["customer_id"],
                            wl["appliance_type"],
                            wl["reported_issue"],
                            target_date,
                            wl["preferred_slot"],
                            wl["priority"],
                        ),
                    )
            conn.commit()

        return {
            "postgres": pg.get_table_counts(),
            "mongodb": mongo.get_collection_counts(),
        }
    finally:
        mongo.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed PostgreSQL and MongoDB with mock data.")
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Truncate existing tables/collections before seeding.",
    )
    args = parser.parse_args()
    settings = load_settings()
    counts = seed_databases(settings, reset=args.reset)
    print(f"Seeded mock data for target date: {settings.simulation_date.isoformat()}")
    print("PostgreSQL counts:", json.dumps(counts["postgres"]))
    print("MongoDB counts:   ", json.dumps(counts["mongodb"]))


if __name__ == "__main__":
    main()
