"""Interactive single-call text simulator (English / Hindi Devanagari / Hinglish).

Usage:
    python -m src.cli.simulate --visit V01
    python -m src.cli.simulate --visit V01 --dtmf 1 --text "My AC is not cooling..." --offline-fallback
    python -m src.cli.simulate --visit V01 --trigger-failed-trace
"""

from __future__ import annotations

import argparse
import json
import uuid

from rich.console import Console
from rich.panel import Panel
from langchain_core.tracers.langchain import wait_for_all_tracers

from src.config import configure_langsmith, load_settings
from src.db.mongo_repo import MongoRepository
from src.db.postgres_repo import PostgresRepository
from src.graph.workflow import build_voice_agent_graph
from src.prompts.calling_prompts import CALLING_GREETING

console = Console()


def main() -> None:
    parser = argparse.ArgumentParser(description="Simulate a single Voice AI Agent confirmation call.")
    parser.add_argument("--visit", required=True, help="Visit ID (e.g., V01..V10).")
    parser.add_argument("--dtmf", default=None, help="Comma-separated DTMF keys (e.g., '1', '7,7', 'empty').")
    parser.add_argument("--text", default=None, help="Customer follow-up reply (English/Hindi/Hinglish).")
    parser.add_argument(
        "--offline-fallback",
        action="store_true",
        help="Use deterministic guardrail fallback if OPENROUTER_API_KEY is not set.",
    )
    parser.add_argument(
        "--trigger-failed-trace",
        action="store_true",
        help="Run a traced LangGraph invocation with an invalid visit_id to capture a genuine failed LangSmith trace.",
    )
    args = parser.parse_args()

    settings = load_settings()
    tracing_on = configure_langsmith(settings)
    console.print(f"[dim]LangSmith tracing active: {tracing_on} | Project: {settings.langsmith_project}[/dim]")

    pg = PostgresRepository(settings.postgres_dsn)
    mongo = MongoRepository(settings.mongo_uri, settings.mongo_db_name)
    try:
        graph = build_voice_agent_graph(settings=settings, pg=pg, mongo=mongo)

        if args.trigger_failed_trace:
            console.print("[yellow]Running intentional invalid visit_id ('V999_INVALID') to capture a real failed trace...[/yellow]")
            graph.invoke(
                {
                    "call_id": f"call_fail_{uuid.uuid4().hex[:8]}",
                    "visit_id": "V999_INVALID",
                    "dtmf_sequence": ["1"],
                    "customer_reply_text": "Test failure trace",
                    "allow_offline_fallback": args.offline_fallback,
                    "graph_path": [],
                },
                config={
                    "run_name": "voice_agent_failed_trace_demo",
                    "tags": ["assignment", "failed_trace_demo"],
                    "metadata": {"visit_id": "V999_INVALID", "purpose": "langsmith_failed_trace"},
                },
            )
            return

        if args.dtmf is not None:
            if args.dtmf.lower() in {"none", "empty", ""}:
                dtmf_seq = [None]
            else:
                dtmf_seq = [p.strip() or None for p in args.dtmf.split(",")]
        else:
            console.print(Panel(CALLING_GREETING, title=f"Outbound Call -> {args.visit}", border_style="cyan"))
            raw_key = input("Enter DTMF key (1=Confirm, 2=Cancel, 3=Reschedule, 7=Wrong, blank=No answer): ").strip()
            dtmf_seq = [raw_key or None]

        reply_text = args.text
        if reply_text is None and dtmf_seq[-1] in {"1", "3"}:
            reply_text = input(
                "Enter customer reply (problem, landmark, preferred slot — English/Hindi/Hinglish): "
            ).strip()

        call_id = f"call_{args.visit}_{uuid.uuid4().hex[:8]}"
        result = graph.invoke(
            {
                "call_id": call_id,
                "visit_id": args.visit,
                "dtmf_sequence": dtmf_seq,
                "customer_reply_text": reply_text or "",
                "allow_offline_fallback": args.offline_fallback,
                "graph_path": [],
            },
            config={
                "run_name": f"voice_agent_call_{args.visit}",
                "tags": ["assignment", "interactive_sim"],
                "metadata": {"visit_id": args.visit, "call_id": call_id},
            },
        )

        console.print(
            Panel(
                f"Call Outcome:   [bold]{result.get('call_outcome')}[/bold]\n"
                f"Final Action:   [bold]{result.get('final_action')}[/bold]\n"
                f"Visit Status:   {result.get('visit_status')}\n"
                f"Needs Human:    {result.get('needs_human')} (priority={result.get('escalation_priority')})\n"
                f"Decision Reason:{result.get('decision_reason')}\n"
                f"Graph Path:     {' -> '.join(result.get('graph_path', []))}",
                title=f"Result: {args.visit}",
                border_style="green" if not result.get("needs_human") else "yellow",
            )
        )
        if result.get("extracted_details"):
            console.print("[bold]Extracted JSON:[/bold]")
            console.print(json.dumps(result["extracted_details"], ensure_ascii=False, indent=2))
        if result.get("rag_result"):
            console.print("[bold]RAG Result:[/bold]")
            console.print(json.dumps(result["rag_result"], ensure_ascii=False, indent=2))
    finally:
        if tracing_on:
            wait_for_all_tracers()
        mongo.close()


if __name__ == "__main__":
    main()
