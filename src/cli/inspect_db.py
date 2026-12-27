"""Inspect live PostgreSQL and MongoDB demo queries.

Usage:
    python -m src.cli.inspect_db
"""

from __future__ import annotations

import json

from rich.console import Console
from rich.table import Table

from src.config import load_settings
from src.db.mongo_repo import MongoRepository
from src.db.postgres_repo import PostgresRepository

console = Console()


def main() -> None:
    settings = load_settings()
    pg = PostgresRepository(settings.postgres_dsn)
    mongo = MongoRepository(settings.mongo_uri, settings.mongo_db_name)

    try:
        # 1. Required PostgreSQL Query: tomorrow's schedule by technician
        schedule = pg.get_schedule_by_technician(settings.simulation_date)
        sched_table = Table(
            title=f"PostgreSQL Query — Tomorrow's Schedule by Technician ({settings.simulation_date})"
        )
        sched_table.add_column("Technician", style="cyan")
        sched_table.add_column("Slot")
        sched_table.add_column("Status")
        sched_table.add_column("Source")
        sched_table.add_column("Ref")
        sched_table.add_column("Customer")
        sched_table.add_column("Appliance")
        sched_table.add_column("Reason")
        for row in schedule:
            sched_table.add_row(
                f"{row['technician_id']} {row['technician_name']}",
                row["time_slot"],
                row["schedule_status"],
                row["assignment_source"],
                str(row["ref_id"]),
                row["customer_name"],
                row["appliance"],
                row["decision_reason"],
            )
        console.print(sched_table)

        # 2. Required MongoDB Sample Document
        sample = mongo.get_sample_document()
        console.print("\n[bold cyan]MongoDB — One Saved Call Transcript Document:[/bold cyan]")
        console.print(json.dumps(sample, indent=2, default=str, ensure_ascii=False))

        # 3. Required MongoDB Query: all cases sent to a human
        human_cases = mongo.get_human_handoff_cases()
        human_table = Table(title="MongoDB Query — Cases Sent to a Human (needs_human=true)")
        human_table.add_column("Visit", style="yellow")
        human_table.add_column("Test Case")
        human_table.add_column("Priority")
        human_table.add_column("Action")
        human_table.add_column("Escalation Reason")
        for doc in human_cases:
            human_table.add_row(
                str(doc.get("visit_id")),
                str(doc.get("test_case") or "-"),
                str(doc.get("escalation_priority") or "-"),
                str(doc.get("final_action")),
                str(doc.get("escalation_reason") or doc.get("decision_reason")),
            )
        console.print(human_table)
    finally:
        mongo.close()


if __name__ == "__main__":
    main()
