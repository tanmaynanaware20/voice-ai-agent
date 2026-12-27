"""Compiled LangGraph StateGraph wiring Calling, Detail, RAG, Decision, and Handoff."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from langgraph.graph import END, START, StateGraph

from src.config import PROJECT_ROOT, Settings, configure_langsmith, load_settings
from src.db.mongo_repo import MongoRepository
from src.db.postgres_repo import PostgresRepository
from src.graph.nodes import build_nodes
from src.graph.routing import route_after_calling, route_after_decision, route_after_detail
from src.graph.state import CallAgentState
from src.rag.retriever import FAQRagService


def build_voice_agent_graph(
    *,
    settings: Optional[Settings] = None,
    pg: Optional[PostgresRepository] = None,
    mongo: Optional[MongoRepository] = None,
    rag: Optional[FAQRagService] = None,
):
    """Build and compile the end-to-end LangGraph workflow."""
    cfg = settings or load_settings()
    configure_langsmith(cfg)

    pg_repo = pg or PostgresRepository(cfg.postgres_dsn)
    mongo_repo = mongo or MongoRepository(cfg.mongo_uri, cfg.mongo_db_name)
    rag_service = rag or FAQRagService(cfg)

    nodes = build_nodes(settings=cfg, pg=pg_repo, mongo=mongo_repo, rag=rag_service)
    workflow = StateGraph(CallAgentState)

    workflow.add_node("calling_agent", nodes["calling_agent"])
    workflow.add_node("detail_agent", nodes["detail_agent"])
    workflow.add_node("rag_qa_node", nodes["rag_qa_node"])
    workflow.add_node("decision_agent", nodes["decision_agent"])
    workflow.add_node("human_handoff_node", nodes["human_handoff_node"])
    workflow.add_node("persist_node", nodes["persist_node"])

    workflow.add_edge(START, "calling_agent")

    workflow.add_conditional_edges(
        "calling_agent",
        route_after_calling,
        {
            "detail_agent": "detail_agent",
            "decision_agent": "decision_agent",
        },
    )
    workflow.add_conditional_edges(
        "detail_agent",
        route_after_detail,
        {
            "rag_qa_node": "rag_qa_node",
            "decision_agent": "decision_agent",
        },
    )
    workflow.add_edge("rag_qa_node", "decision_agent")
    workflow.add_conditional_edges(
        "decision_agent",
        route_after_decision,
        {
            "human_handoff_node": "human_handoff_node",
            "persist_node": "persist_node",
        },
    )
    workflow.add_edge("human_handoff_node", "persist_node")
    workflow.add_edge("persist_node", END)

    return workflow.compile()


def export_mermaid_diagram(output_path: Optional[Path] = None) -> str:
    """Export Mermaid flow diagram directly from the compiled LangGraph."""
    cfg = load_settings()

    # Build a structural graph with lightweight no-op nodes (no DB connections needed).
    class _Dummy:
        pass

    dummy_nodes = build_nodes(
        settings=cfg,
        pg=_Dummy(),  # type: ignore[arg-type]
        mongo=_Dummy(),  # type: ignore[arg-type]
        rag=_Dummy(),  # type: ignore[arg-type]
    )
    wf = StateGraph(CallAgentState)
    for name, fn in dummy_nodes.items():
        wf.add_node(name, fn)
    wf.add_edge(START, "calling_agent")
    wf.add_conditional_edges(
        "calling_agent",
        route_after_calling,
        {"detail_agent": "detail_agent", "decision_agent": "decision_agent"},
    )
    wf.add_conditional_edges(
        "detail_agent",
        route_after_detail,
        {"rag_qa_node": "rag_qa_node", "decision_agent": "decision_agent"},
    )
    wf.add_edge("rag_qa_node", "decision_agent")
    wf.add_conditional_edges(
        "decision_agent",
        route_after_decision,
        {"human_handoff_node": "human_handoff_node", "persist_node": "persist_node"},
    )
    wf.add_edge("human_handoff_node", "persist_node")
    wf.add_edge("persist_node", END)
    compiled = wf.compile()
    mermaid = compiled.get_graph().draw_mermaid()

    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        content = (
            "# Voice AI Agent — LangGraph Flow Diagram\n\n"
            "> Auto-generated directly from `src/graph/workflow.py` (`compiled.get_graph().draw_mermaid()`).\n\n"
            "```mermaid\n"
            f"{mermaid.strip()}\n"
            "```\n"
        )
        output_path.write_text(content, encoding="utf-8")
    return mermaid


if __name__ == "__main__":
    out = PROJECT_ROOT / "docs" / "agent_flow.md"
    print(export_mermaid_diagram(out))
    print(f"Saved diagram to {out}")
