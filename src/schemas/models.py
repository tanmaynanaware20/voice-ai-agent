"""Pydantic schemas shared across LangChain structured output, RAG, DBs, and JSONL."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

SlotLiteral = Literal["09:00-11:00", "11:00-13:00", "14:00-16:00", "16:00-18:00"]
LanguageLiteral = Literal["en", "hi", "hinglish"]
UrgencyLiteral = Literal["normal", "high", "emergency"]
IntentOverrideLiteral = Literal["none", "cancel", "reschedule", "dnd"]
PriorityLiteral = Literal["critical", "high", "medium", "low"]


class ExtractedVisitDetails(BaseModel):
    """Structured JSON produced by the Detail Agent from Hindi/English/Hinglish text.

    Every entry in `data/finetune_samples.jsonl` is validated directly against
    this model so training data and runtime extraction never drift apart.
    """

    appliance_type: Optional[str] = Field(
        default=None,
        description="Appliance mentioned, e.g., AC, Washing Machine, Refrigerator, Microwave, RO Purifier, Geyser.",
    )
    problem_summary: Optional[str] = Field(
        default=None,
        description="Concise English summary of the appliance problem reported by the customer.",
    )
    address_landmark: Optional[str] = Field(
        default=None,
        description="Address landmark in the customer's words (Hindi or English allowed).",
    )
    preferred_date: Optional[str] = Field(
        default=None,
        description="Normalized date reference such as 'tomorrow' or ISO YYYY-MM-DD, or null if unstated.",
    )
    preferred_time_slot: Optional[SlotLiteral] = Field(
        default=None,
        description=(
            "Exact 2-hour slot ONLY if unambiguously specified or clearly mappable: "
            "'09:00-11:00', '11:00-13:00', '14:00-16:00', or '16:00-18:00'. "
            "Must be null for vague phrases like 'sometime after lunch, maybe'."
        ),
    )
    slot_ambiguity_flag: bool = Field(
        default=False,
        description="True when the customer gave a vague, uncertain, or unmappable time preference.",
    )
    intent_override: IntentOverrideLiteral = Field(
        default="none",
        description=(
            "Use 'cancel' if the customer contradicts a confirm (e.g., will not be home), "
            "'reschedule' if requesting another slot, 'dnd' if opting out of calls, else 'none'."
        ),
    )
    contradicts_initial_dtmf: bool = Field(
        default=False,
        description="True if free text reverses the customer's earlier DTMF choice (e.g., pressed 1 then cancels).",
    )
    urgency_level: UrgencyLiteral = Field(
        default="normal",
        description="'emergency' for burning smell, smoke, sparks, shock; 'high' for major active leak/spoilage; else 'normal'.",
    )
    safety_hazard: bool = Field(
        default=False,
        description="True if customer reports burning smell, smoke, sparks, exposed wires, or electric shock.",
    )
    do_not_call: bool = Field(
        default=False,
        description="True if customer explicitly asks not to be called again (DND / opt-out).",
    )
    language: LanguageLiteral = Field(
        default="en",
        description="'hi' for Devanagari Hindi, 'hinglish' for Romanized Hindi mixed with English, 'en' for English.",
    )
    confidence: float = Field(
        default=0.9,
        ge=0.0,
        le=1.0,
        description="Model confidence in the extraction from 0.0 to 1.0.",
    )
    needs_human_review: bool = Field(
        default=False,
        description="True if details are ambiguous, incomplete, safety-critical, or contain an unanswered question.",
    )
    customer_question: Optional[str] = Field(
        default=None,
        description="Verbatim question if the customer asked about price, warranty, hours, or policy; else null.",
    )
    raw_utterance: str = Field(
        default="",
        description="Original unmodified customer message.",
    )


class RagGroundedAnswer(BaseModel):
    """Structured output returned by the RAG QA chain."""

    is_grounded: bool = Field(
        description=(
            "True ONLY if the retrieved FAQ/price-list context directly and completely answers "
            "the customer's question without guessing or extrapolating prices."
        )
    )
    answer: str = Field(
        description=(
            "Concise customer-facing reply grounded strictly in the retrieved context. "
            "If ungrounded, clearly state that exact information is not available and a human agent will follow up."
        )
    )
    source_section: Optional[str] = Field(
        default=None,
        description="Title of the retrieved FAQ section supporting the answer, or null if ungrounded.",
    )
    reason: str = Field(
        description="One-line justification for whether the answer is grounded or requires human handoff."
    )


class DecisionSummary(BaseModel):
    """Structured decision rationale produced by the Decision Agent."""

    decision_reason: str = Field(
        description="Single concise line (no newlines) explaining the action taken and why."
    )
    escalation_priority: Optional[PriorityLiteral] = Field(
        default=None,
        description="Priority when handing off to a human: 'critical', 'high', 'medium', or 'low'.",
    )

    @field_validator("decision_reason")
    @classmethod
    def ensure_single_line(cls, value: str) -> str:
        cleaned = " ".join(value.replace("\r", " ").replace("\n", " ").split())
        return cleaned[:240] if cleaned else "Processed by decision agent."


PRIORITY_RANK: dict[str, int] = {
    "critical": 1,
    "high": 2,
    "medium": 3,
    "low": 4,
}
