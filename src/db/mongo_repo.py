"""MongoDB repository for semi-structured AI artifacts and audit logs.

Collections:
  - call_transcripts:    full turn-by-turn conversation (Hindi/English/Hinglish)
  - extracted_json:      structured Pydantic JSON extracted by Detail Agent
  - agent_decision_logs: append-only routing, RAG, escalation, and decision logs
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from pymongo import ASCENDING, MongoClient

from src.schemas.models import PRIORITY_RANK


class MongoRepository:
    def __init__(self, uri: str, db_name: str) -> None:
        self.uri = uri
        self.db_name = db_name
        self.client = MongoClient(uri, serverSelectionTimeoutMS=5000)
        self.db = self.client[db_name]
        self.call_transcripts = self.db["call_transcripts"]
        self.extracted_json = self.db["extracted_json"]
        self.agent_decision_logs = self.db["agent_decision_logs"]

    def ping(self) -> bool:
        result = self.client.admin.command("ping")
        return result.get("ok") == 1.0

    def ensure_indexes(self) -> None:
        self.call_transcripts.create_index([("visit_id", ASCENDING)])
        self.call_transcripts.create_index([("call_id", ASCENDING)], unique=True)
        self.extracted_json.create_index([("visit_id", ASCENDING)])
        self.extracted_json.create_index([("call_id", ASCENDING)])
        self.agent_decision_logs.create_index([("visit_id", ASCENDING)])
        self.agent_decision_logs.create_index(
            [("needs_human", ASCENDING), ("escalation_priority_rank", ASCENDING)]
        )

    def reset_collections(self) -> None:
        self.call_transcripts.delete_many({})
        self.extracted_json.delete_many({})
        self.agent_decision_logs.delete_many({})

    def close(self) -> None:
        self.client.close()

    # ------------------------------------------------------------------
    # Writes
    # ------------------------------------------------------------------

    def save_transcript(
        self,
        *,
        call_id: str,
        visit_id: str,
        customer_id: str,
        language: str,
        turns: list[dict[str, Any]],
        outcome: str,
        test_case: Optional[str] = None,
        metadata: Optional[dict[str, Any]] = None,
    ) -> str:
        doc = {
            "call_id": call_id,
            "visit_id": visit_id,
            "customer_id": customer_id,
            "language": language,
            "outcome": outcome,
            "turns": turns,
            "test_case": test_case,
            "metadata": metadata or {},
            "created_at": datetime.now(timezone.utc),
        }
        result = self.call_transcripts.insert_one(doc)
        return str(result.inserted_id)

    def save_extracted_json(
        self,
        *,
        call_id: str,
        visit_id: str,
        customer_id: str,
        extracted: dict[str, Any],
        extraction_source: str,
        model_name: str,
        test_case: Optional[str] = None,
    ) -> str:
        doc = {
            "call_id": call_id,
            "visit_id": visit_id,
            "customer_id": customer_id,
            "extraction_source": extraction_source,
            "model_name": model_name,
            "extracted": extracted,
            "needs_human_review": bool(extracted.get("needs_human_review", False)),
            "test_case": test_case,
            "created_at": datetime.now(timezone.utc),
        }
        result = self.extracted_json.insert_one(doc)
        return str(result.inserted_id)

    def save_decision_log(
        self,
        *,
        call_id: str,
        visit_id: str,
        customer_id: str,
        final_action: str,
        decision_reason: str,
        needs_human: bool,
        escalation_priority: Optional[str] = None,
        escalation_reason: Optional[str] = None,
        slot_conflict: bool = False,
        waitlist_backfill_customer_id: Optional[str] = None,
        waitlist_id_assigned: Optional[str] = None,
        rag_used: bool = False,
        rag_grounded: Optional[bool] = None,
        rag_score: Optional[float] = None,
        rag_chunks: Optional[list[dict[str, Any]]] = None,
        graph_path: Optional[list[str]] = None,
        test_case: Optional[str] = None,
        extra: Optional[dict[str, Any]] = None,
    ) -> str:
        rank = PRIORITY_RANK.get(escalation_priority or "", 99) if needs_human else 99
        doc = {
            "call_id": call_id,
            "visit_id": visit_id,
            "customer_id": customer_id,
            "final_action": final_action,
            "decision_reason": decision_reason,
            "needs_human": needs_human,
            "escalation_priority": escalation_priority,
            "escalation_priority_rank": rank,
            "escalation_reason": escalation_reason,
            "slot_conflict": slot_conflict,
            "waitlist_backfill_customer_id": waitlist_backfill_customer_id,
            "waitlist_id_assigned": waitlist_id_assigned,
            "rag_used": rag_used,
            "rag_grounded": rag_grounded,
            "rag_score": rag_score,
            "rag_chunks": rag_chunks or [],
            "graph_path": graph_path or [],
            "test_case": test_case,
            "extra": extra or {},
            "created_at": datetime.now(timezone.utc),
        }
        result = self.agent_decision_logs.insert_one(doc)
        return str(result.inserted_id)

    # ------------------------------------------------------------------
    # Reads (used in demo and verification)
    # ------------------------------------------------------------------

    def get_sample_document(self) -> Optional[dict[str, Any]]:
        return self.call_transcripts.find_one({}, {"_id": 0})

    def get_human_handoff_cases(self) -> list[dict[str, Any]]:
        """Required demo query: find all cases sent to a human."""
        cursor = (
            self.agent_decision_logs.find(
                {"needs_human": True},
                {
                    "_id": 0,
                    "visit_id": 1,
                    "customer_id": 1,
                    "test_case": 1,
                    "final_action": 1,
                    "escalation_priority": 1,
                    "escalation_reason": 1,
                    "decision_reason": 1,
                    "rag_used": 1,
                    "rag_grounded": 1,
                    "rag_score": 1,
                    "created_at": 1,
                },
            )
            .sort([("escalation_priority_rank", ASCENDING), ("created_at", ASCENDING)])
        )
        return list(cursor)

    def get_collection_counts(self) -> dict[str, int]:
        return {
            "call_transcripts": self.call_transcripts.count_documents({}),
            "extracted_json": self.extracted_json.count_documents({}),
            "agent_decision_logs": self.agent_decision_logs.count_documents({}),
        }
