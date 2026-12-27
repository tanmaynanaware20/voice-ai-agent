"""Execute all 8 mandatory PDF test cases and export verified results.

Generates:
  - results/test_cases_results.json
  - results/test_cases_report.md

Usage:
    python -m src.cli.run_test_cases
    python -m src.cli.run_test_cases --offline-fallback
"""

from __future__ import annotations

import argparse
import json
import uuid
from datetime import datetime, timezone
from typing import Any

from rich.console import Console
from rich.table import Table

from src.config import PROJECT_ROOT, configure_langsmith, load_settings
from src.db.mongo_repo import MongoRepository
from src.db.postgres_repo import PostgresRepository
from src.db.seed import seed_databases
from src.graph.workflow import build_voice_agent_graph

console = Console()

# Each case targets a dedicated visit so Cases 1..8 run cleanly on one fresh
# seeded DB without clobbering the full 09:00-11:00 slot before Case 5 executes!
TEST_CASES: list[dict[str, Any]] = [
    {
        "case": 1,
        "name": "Presses 7 (wrong key)",
        "visit_id": "V07",
        "dtmf_sequence": ["7", "7"],
        "reply_text": "",
        "expect_action": "wrong_key_handoff",
        "expect_human": True,
    },
    {
        "case": 2,
        "name": "Does not answer",
        "visit_id": "V06",
        "dtmf_sequence": [None, None],
        "reply_text": "",
        "expect_action": "no_answer_retry",
        "expect_human": True,
    },
    {
        "case": 3,
        "name": "Presses 1, then says 'Actually, I will not be home'",
        "visit_id": "V08",
        "dtmf_sequence": ["1"],
        "reply_text": "Actually, I will not be home",
        "expect_action": "cancelled_and_backfilled",
        "expect_human": False,
    },
    {
        "case": 4,
        "name": "Says 'Come sometime after lunch, maybe'",
        "visit_id": "V09",
        "dtmf_sequence": ["1"],
        "reply_text": "Come sometime after lunch, maybe",
        "expect_action": "ambiguous_slot_handoff",
        "expect_human": True,
    },
    {
        "case": 5,
        "name": "Asks for a slot that is already full (09:00-11:00 = 3/3 techs booked)",
        "visit_id": "V04",
        "dtmf_sequence": ["3"],
        "reply_text": "Please reschedule my fridge visit to 09:00-11:00 tomorrow, near Apollo Pharmacy.",
        "expect_action": "slot_full_handoff",
        "expect_human": True,
    },
    {
        "case": 6,
        "name": "Reports a burning smell from the appliance",
        "visit_id": "V10",
        "dtmf_sequence": ["1"],
        "reply_text": "There is a burning smell from the appliance!",
        "expect_action": "emergency_human_handoff",
        "expect_human": True,
    },
    {
        "case": 7,
        "name": "Asks 'How much will the repair cost?' (unknown to agent / RAG miss)",
        "visit_id": "V05",
        "dtmf_sequence": ["1"],
        "reply_text": "How much will the repair cost?",
        "expect_action": "rag_unknown_handoff",
        "expect_human": True,
    },
    {
        "case": 8,
        "name": "Says 'Do not call me again' (DND opt-out + future call block)",
        "visit_id": "V03",
        "dtmf_sequence": ["1"],
        "reply_text": "Do not call me again",
        "expect_action": "cancelled_and_backfilled",
        "expect_human": False,
    },
]


def run_all_test_cases(*, offline_fallback: bool = False) -> list[dict[str, Any]]:
    settings = load_settings()
    configure_langsmith(settings)
    seed_databases(settings, reset=True)

    pg = PostgresRepository(settings.postgres_dsn)
    mongo = MongoRepository(settings.mongo_uri, settings.mongo_db_name)
    results: list[dict[str, Any]] = []

    try:
        graph = build_voice_agent_graph(settings=settings, pg=pg, mongo=mongo)

        for tc in TEST_CASES:
            call_id = f"tc{tc['case']}_{tc['visit_id']}_{uuid.uuid4().hex[:6]}"
            state = graph.invoke(
                {
                    "call_id": call_id,
                    "visit_id": tc["visit_id"],
                    "test_case": f"case_{tc['case']}",
                    "dtmf_sequence": tc["dtmf_sequence"],
                    "customer_reply_text": tc["reply_text"],
                    "allow_offline_fallback": offline_fallback,
                    "graph_path": [],
                },
                config={
                    "run_name": f"test_case_{tc['case']}_{tc['visit_id']}",
                    "tags": ["assignment", f"test_case_{tc['case']}"],
                    "metadata": {"test_case": tc["case"], "visit_id": tc["visit_id"]},
                },
            )

            pg_responses = pg.get_call_responses_for_visit(tc["visit_id"])
            passed = (
                state.get("final_action") == tc["expect_action"]
                and bool(state.get("needs_human")) == tc["expect_human"]
                and len(pg_responses) >= 1
            )

            record: dict[str, Any] = {
                "case": tc["case"],
                "name": tc["name"],
                "visit_id": tc["visit_id"],
                "dtmf_sequence": tc["dtmf_sequence"],
                "customer_reply_text": tc["reply_text"],
                "call_outcome": state.get("call_outcome"),
                "final_action": state.get("final_action"),
                "visit_status": state.get("visit_status"),
                "needs_human": bool(state.get("needs_human")),
                "escalation_priority": state.get("escalation_priority"),
                "escalation_reason": state.get("escalation_reason"),
                "decision_reason": state.get("decision_reason"),
                "waitlist_id_assigned": state.get("waitlist_id_assigned"),
                "suggested_slots": state.get("suggested_slots", []),
                "slot_conflict": bool(state.get("slot_conflict")),
                "rag_used": bool(state.get("rag_used")),
                "rag_grounded": (state.get("rag_result") or {}).get("is_grounded"),
                "rag_answer": (state.get("rag_result") or {}).get("answer"),
                "extraction_source": state.get("extraction_source"),
                "model_name": state.get("model_name"),
                "graph_path": state.get("graph_path", []),
                "pg_response_count": len(pg_responses),
                "pg_outcomes_logged": [r["outcome"] for r in pg_responses],
                "passed": passed,
            }

            # Extra verification for Case 8: re-attempt calling the DND customer -> must be blocked!
            if tc["case"] == 8:
                visit_after = pg.get_visit_context(tc["visit_id"])
                blocked_state = graph.invoke(
                    {
                        "call_id": f"tc8_recheck_{uuid.uuid4().hex[:6]}",
                        "visit_id": tc["visit_id"],
                        "test_case": "case_8_dnd_recheck",
                        "dtmf_sequence": ["1"],
                        "customer_reply_text": "",
                        "allow_offline_fallback": offline_fallback,
                        "graph_path": [],
                    }
                )
                record["dnd_flag_in_postgres"] = bool(visit_after["do_not_call"])
                record["subsequent_call_outcome"] = blocked_state.get("call_outcome")
                record["passed"] = (
                    record["passed"]
                    and bool(visit_after["do_not_call"])
                    and blocked_state.get("call_outcome") == "blocked_dnd"
                )

            results.append(record)

        # Write reproducible JSON + Markdown reports.
        out_dir = PROJECT_ROOT / "results"
        out_dir.mkdir(parents=True, exist_ok=True)
        generated_at = datetime.now(timezone.utc).isoformat()
        payload = {
            "generated_at": generated_at,
            "target_date": settings.simulation_date.isoformat(),
            "mode": "offline_guardrail" if (offline_fallback and not settings.has_openrouter_key) else f"openrouter:{settings.openrouter_model}",
            "total_cases": len(results),
            "passed_cases": sum(1 for r in results if r["passed"]),
            "results": results,
        }
        (out_dir / "test_cases_results.json").write_text(
            json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
        )

        lines = [
            "# Assignment Test Cases Report (Auto-Generated)",
            "",
            f"- **Generated at (UTC):** `{generated_at}`",
            f"- **Target visit date (tomorrow):** `{settings.simulation_date.isoformat()}`",
            f"- **Extraction mode:** `{payload['mode']}`",
            f"- **Result:** **{payload['passed_cases']} / {payload['total_cases']} passed**",
            "",
            "| Case | Visit | Scenario | Final Action | Human? | Priority | PG Outcomes Logged | Pass |",
            "|---:|---|---|---|---:|---|---|---:|",
        ]
        for r in results:
            lines.append(
                f"| {r['case']} | `{r['visit_id']}` | {r['name']} | `{r['final_action']}` | "
                f"{'YES' if r['needs_human'] else 'No'} | `{r['escalation_priority'] or '-'}` | "
                f"`{', '.join(r['pg_outcomes_logged'])}` | {'PASS' if r['passed'] else 'FAIL'} |"
            )
        lines.append("\n## Detailed One-Line Reasons & Verification\n")
        for r in results:
            lines.append(f"### Case {r['case']}: {r['name']}")
            lines.append(f"- **Graph path:** `{' -> '.join(r['graph_path'])}`")
            lines.append(f"- **Decision reason:** {r['decision_reason']}")
            if r.get("waitlist_id_assigned"):
                lines.append(f"- **Waitlist backfill:** `{r['waitlist_id_assigned']}`")
            if r.get("slot_conflict"):
                lines.append(f"- **Suggested alternatives:** `{', '.join(r['suggested_slots'])}`")
            if r.get("rag_used"):
                lines.append(f"- **RAG grounded:** `{r['rag_grounded']}` — Reply: _{r['rag_answer']}_")
            if r["case"] == 8:
                lines.append(
                    f"- **DND flag persisted in PostgreSQL:** `{r.get('dnd_flag_in_postgres')}` | "
                    f"**Subsequent call blocked:** `{r.get('subsequent_call_outcome')}`"
                )
            lines.append("")

        (out_dir / "test_cases_report.md").write_text("\n".join(lines), encoding="utf-8")
        return results
    finally:
        mongo.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run all 8 required PDF test cases.")
    parser.add_argument(
        "--offline-fallback",
        action="store_true",
        help="Use deterministic guardrail fallback when OPENROUTER_API_KEY is unset.",
    )
    args = parser.parse_args()

    results = run_all_test_cases(offline_fallback=args.offline_fallback)
    table = Table(title="8 Assignment Test Cases — Live DB Results")
    table.add_column("Case", justify="right", style="cyan")
    table.add_column("Visit")
    table.add_column("Final Action")
    table.add_column("Human?", justify="center")
    table.add_column("PG Logged")
    table.add_column("Result", justify="center")
    table.add_column("One-Line Decision Reason")

    for r in results:
        table.add_row(
            str(r["case"]),
            r["visit_id"],
            str(r["final_action"]),
            "YES" if r["needs_human"] else "no",
            ", ".join(r["pg_outcomes_logged"]),
            "[green]PASS[/green]" if r["passed"] else "[red]FAIL[/red]",
            str(r["decision_reason"]),
        )
    console.print(table)
    passed = sum(1 for r in results if r["passed"])
    console.print(f"\nSaved report to results/test_cases_report.md ({passed}/{len(results)} passed)")
    if passed != len(results):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
