"""Tests for Hindi/English/Hinglish guardrails and LangGraph conditional routing."""

from __future__ import annotations

from src.agents.detail_agent import detect_language, offline_guardrail_extract
from src.graph.routing import route_after_calling, route_after_decision, route_after_detail


def _mock_visit(slot: str = "14:00-16:00") -> dict:
    return {
        "visit_id": "V08",
        "appliance_type": "AC",
        "scheduled_slot": slot,
        "address_landmark": "Near Water Tank",
    }


def test_language_detection_en_hi_hinglish() -> None:
    assert detect_language("My AC is not cooling tomorrow.") == "en"
    assert detect_language("मेरी वॉशिंग मशीन में आवाज आ रही है।") == "hi"
    assert detect_language("Fridge me barf jam rahi hai, Apollo Pharmacy ke paas.") == "hinglish"


def test_case_3_contradiction_detected() -> None:
    ext = offline_guardrail_extract(
        raw_text="Actually, I will not be home",
        visit=_mock_visit(),
        dtmf_key="1",
    )
    assert ext.intent_override == "cancel"
    assert ext.contradicts_initial_dtmf is True


def test_case_4_vague_slot_flagged() -> None:
    ext = offline_guardrail_extract(
        raw_text="Come sometime after lunch, maybe",
        visit=_mock_visit(),
        dtmf_key="1",
    )
    assert ext.preferred_time_slot is None
    assert ext.slot_ambiguity_flag is True
    assert ext.needs_human_review is True


def test_case_6_burning_smell_emergency_english_and_hindi() -> None:
    for text in ("There is a burning smell from the AC!", "एसी से जलने की बदबू आ रही है"):
        ext = offline_guardrail_extract(raw_text=text, visit=_mock_visit(), dtmf_key="1")
        assert ext.safety_hazard is True
        assert ext.urgency_level == "emergency"
        assert ext.needs_human_review is True


def test_case_8_dnd_english_and_hindi() -> None:
    for text in ("Do not call me again", "मुझे दोबारा कॉल मत करना"):
        ext = offline_guardrail_extract(raw_text=text, visit=_mock_visit(), dtmf_key="1")
        assert ext.do_not_call is True
        assert ext.intent_override == "dnd"


def test_langgraph_conditional_routing() -> None:
    assert route_after_calling({"call_outcome": "cancelled"}) == "decision_agent"
    assert route_after_calling({"call_outcome": "wrong_key"}) == "decision_agent"
    assert route_after_calling({"call_outcome": "confirmed", "customer_reply_text": "AC issue"}) == "detail_agent"

    assert route_after_detail({"extracted_details": {"safety_hazard": True}}) == "decision_agent"
    assert route_after_detail({"extracted_details": {"customer_question": "How much?"}}) == "rag_qa_node"
    assert route_after_detail({"extracted_details": {"slot_ambiguity_flag": True}}) == "decision_agent"

    assert route_after_decision({"needs_human": True}) == "human_handoff_node"
    assert route_after_decision({"needs_human": False}) == "persist_node"
