"""Run all 10 tomorrow repair visits through the compiled LangGraph workflow.

Usage:
    python -m src.cli.run_batch --reset
    python -m src.cli.run_batch --reset --offline-fallback
"""

from __future__ import annotations

import argparse
import json
import uuid

from rich.console import Console
from rich.table import Table

from src.config import configure_langsmith, load_settings
from src.db.mongo_repo import MongoRepository
from src.db.postgres_repo import PostgresRepository
from src.db.seed import seed_databases
from src.graph.workflow import build_voice_agent_graph

console = Console()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run all 10 mock visits for tomorrow.")
    parser.add_argument("--reset", action="store_true", help="Reset and re-seed DBs before running.")
    parser.add_argument(
        "--offline-fallback",
        action="store_true",
        help="Allow deterministic guardrail fallback if OPENROUTER_API_KEY is unset.",
    )
    args = parser.parse_args()

    settings = load_settings()
    tracing_on = configure_langsmith(settings)

    if args.reset:
        seed_databases(settings, reset=True)

    seed = json.loads(settings.seed_data_path.read_text(encoding="utf-8"))
    script = seed["batch_simulation_script"]

    pg = PostgresRepository(settings.postgres_dsn)
    mongo = MongoRepository(settings.mongo_uri, settings.mongo_db_name)
    try:
        graph = build_voice_agent_graph(settings=settings, pg=pg, mongo=mongo)
        table = Table(title=f"10-Visit Confirmation Batch ({settings.simulation_date})")
        table.add_column("Visit", style="cyan", no_wrap=True)
        table.add_column("DTMF")
        table.add_column("Action")
        table.add_column("Human?", justify="center")
        table.add_column("Waitlist Fill")
        table.add_column("One-Line Decision Reason")

        for item in script:
            vid = item["visit_id"]
            dtmf_raw = item["dtmf_key"]
            dtmf_seq = [None] if dtmf_raw is None else [dtmf_raw]
            call_id = f"batch_{vid}_{uuid.uuid4().hex[:6]}"
            res = graph.invoke(
                {
                    "call_id": call_id,
                    "visit_id": vid,
                    "dtmf_sequence": dtmf_seq,
                    "customer_reply_text": item.get("reply_text", ""),
                    "allow_offline_fallback": args.offline_fallback,
                    "graph_path": [],
                },
                config={
                    "run_name": f"batch_visit_{vid}",
                    "tags": ["assignment", "batch_10"],
                    "metadata": {"visit_id": vid, "call_id": call_id},
                },
            )
            table.add_row(
                vid,
                str(dtmf_raw) if dtmf_raw is not None else "NO_ANS",
                str(res.get("final_action")),
                "YES" if res.get("needs_human") else "no",
                str(res.get("waitlist_id_assigned") or "-"),
                str(res.get("decision_reason")),
            )

        console.print(table)
        console.print(f"[dim]LangSmith tracing active: {tracing_on}[/dim]")
        console.print("Final PostgreSQL counts:", pg.get_table_counts())
        console.print("Final MongoDB counts:   ", mongo.get_collection_counts())
    finally:
        mongo.close()


if __name__ == "__main__":
    main()
