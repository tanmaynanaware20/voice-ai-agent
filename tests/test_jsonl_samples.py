"""Validate all 10 Hindi/English fine-tuning JSONL samples against ExtractedVisitDetails."""

from __future__ import annotations

import json
from pathlib import Path

from src.schemas.models import ExtractedVisitDetails

JSONL_PATH = Path(__file__).resolve().parent.parent / "data" / "finetune_samples.jsonl"


def test_jsonl_has_exactly_10_valid_multilingual_samples() -> None:
    lines = [ln for ln in JSONL_PATH.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(lines) == 10, f"Expected 10 JSONL examples, found {len(lines)}"

    languages_seen: set[str] = set()
    for idx, line in enumerate(lines, start=1):
        record = json.loads(line)
        assert "messages" in record and len(record["messages"]) == 3, f"Bad structure on line {idx}"
        roles = [m["role"] for m in record["messages"]]
        assert roles == ["system", "user", "assistant"], f"Bad roles on line {idx}: {roles}"

        assistant_payload = json.loads(record["messages"][2]["content"])
        parsed = ExtractedVisitDetails.model_validate(assistant_payload)
        assert parsed.raw_utterance == record["messages"][1]["content"], f"raw_utterance mismatch line {idx}"
        languages_seen.add(parsed.language)

    assert "en" in languages_seen, "Missing English sample in JSONL"
    assert "hi" in languages_seen, "Missing Hindi (Devanagari) sample in JSONL"
    assert "hinglish" in languages_seen, "Missing Hinglish sample in JSONL"
