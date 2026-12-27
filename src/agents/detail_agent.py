"""Detail Agent: extracts structured JSON from Hindi/English/Hinglish text.

Uses LangChain `with_structured_output(ExtractedVisitDetails)` via OpenRouter
as the primary extractor, PLUS a deterministic safety/compliance guardrail
layer so emergencies (burning smell), DND opt-outs, contradictions, and vague
slots are never silently missed.
"""

from __future__ import annotations

import re
from typing import Any, Optional

from src.config import Settings, VALID_SLOTS
from src.llm.client import MissingAPIKeyError, get_chat_model
from src.prompts.detail_prompts import DETAIL_EXTRACTION_PROMPT
from src.schemas.models import ExtractedVisitDetails

# Safety hazard keywords (English + Hinglish + Devanagari Hindi)
SAFETY_PATTERNS = (
    r"burning smell",
    r"\bburning\b",
    r"\bsmoke\b",
    r"\bspark(?:s|ing)?\b",
    r"\belectric shock\b",
    r"\bshort circuit\b",
    r"\bfire\b",
    r"jalne ki badboo",
    r"jal raha",
    r"dhuaan",
    r"chingari",
    r"जलने की बदबू",
    r"धुआं",
    r"चिंगारी",
    r"करंट",
)

DND_PATTERNS = (
    r"do not call",
    r"don't call",
    r"stop calling",
    r"never call",
    r"remove my number",
    r"unsubscribe",
    r"dobara call mat",
    r"call mat karna",
    r"दोबारा कॉल मत",
    r"कॉल मत करना",
)

CANCEL_CONTRADICTION_PATTERNS = (
    r"will not be home",
    r"won't be home",
    r"not be available",
    r"not at home",
    r"cancel (?:my |the )?visit",
    r"please cancel",
    r"nahi rahunga",
    r"nahi rahungi",
    r"ghar par nahi",
    r"घर पर नहीं",
    r"नहीं रहूंगा",
    r"नहीं रहूंगी",
    r"रद्द कर दो",
)

VAGUE_TIME_PATTERNS = (
    r"\bsometime\b",
    r"\bmaybe\b",
    r"\bafter lunch\b",
    r"\banytime\b",
    r"\bwhenever\b",
    r"\baround evening\b",
    r"\baround morning\b",
    r"\bshayad\b",
    r"\bkabhi bhi\b",
    r"\bdopahar ke baad\b",
    r"दोपहर के बाद",
    r"कभी भी",
    r"शायद",
)

QUESTION_PATTERNS = (
    r"\?",
    r"\bhow much\b",
    r"\bwhat is the\b",
    r"\bcost\b",
    r"\bprice\b",
    r"\bcharge\b",
    r"\bwarranty\b",
    r"\bpayment\b",
    r"\bkitna\b",
    r"कितना",
)

APPLIANCE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "AC": ("split ac", "window ac", " ac ", "ac ", " ac", "air conditioner", "एसी"),
    "Washing Machine": ("washing machine", "वॉशिंग मशीन", "spin cycle"),
    "Refrigerator": ("refrigerator", "fridge", "freezer", "फ्रिज"),
    "Microwave": ("microwave", "माइक्रोवेव"),
    "RO Purifier": ("ro purifier", " ro ", "water purifier", "ro ", "आरओ"),
    "Geyser": ("geyser", "water heater", "गीजर"),
}


def detect_language(text: str) -> str:
    has_devanagari = any("\u0900" <= ch <= "\u097f" for ch in text)
    has_latin = any("a" <= ch.lower() <= "z" for ch in text)
    if has_devanagari and has_latin:
        return "hinglish"
    if has_devanagari:
        return "hi"
    hinglish_markers = (" hai", " me ", " ke ", " ka ", " ki ", " nahi", " mat ", " kar ", " paas", " barf")
    low = f" {text.lower()} "
    if any(m in low for m in hinglish_markers):
        return "hinglish"
    return "en"


def _matches_any(text: str, patterns: tuple[str, ...]) -> bool:
    low = text.lower()
    return any(re.search(pat, low) for pat in patterns)


def _extract_explicit_slot(text: str) -> Optional[str]:
    for slot in VALID_SLOTS:
        if slot in text:
            return slot
    return None


def _extract_question(text: str) -> Optional[str]:
    if not _matches_any(text, QUESTION_PATTERNS):
        return None
    # Pick the sentence containing a question mark or pricing/policy keyword.
    sentences = re.split(r"(?<=[.!?।])\s+", text.strip())
    for sent in sentences:
        if _matches_any(sent, QUESTION_PATTERNS):
            return sent.strip()
    return text.strip()


def _detect_appliance(text: str, default: Optional[str]) -> Optional[str]:
    padded = f" {text.lower()} "
    for name, kws in APPLIANCE_KEYWORDS.items():
        if any(kw in padded for kw in kws):
            return name
    return default


def apply_safety_and_policy_guardrails(
    details: ExtractedVisitDetails,
    *,
    raw_text: str,
    dtmf_key: Optional[str],
    booked_slot: str,
) -> ExtractedVisitDetails:
    """Enforce deterministic safety, DND, contradiction, and ambiguity invariants."""
    updates: dict[str, Any] = {"raw_utterance": raw_text}

    # 1. Safety hazard always wins (burning smell / smoke / sparks / shock).
    if _matches_any(raw_text, SAFETY_PATTERNS):
        updates["safety_hazard"] = True
        updates["urgency_level"] = "emergency"
        updates["needs_human_review"] = True

    # 2. DND opt-out always wins.
    if _matches_any(raw_text, DND_PATTERNS):
        updates["do_not_call"] = True
        updates["intent_override"] = "dnd"

    # 3. Contradiction after confirming (e.g., pressed 1 then "Actually, I will not be home").
    if not updates.get("do_not_call") and _matches_any(raw_text, CANCEL_CONTRADICTION_PATTERNS):
        updates["intent_override"] = "cancel"
        if dtmf_key == "1":
            updates["contradicts_initial_dtmf"] = True

    # 4. Explicit slot differs from booked slot -> reschedule intent.
    explicit_slot = _extract_explicit_slot(raw_text)
    if (
        explicit_slot
        and explicit_slot != booked_slot
        and not updates.get("do_not_call")
        and updates.get("intent_override", details.intent_override) != "cancel"
    ):
        updates["preferred_time_slot"] = explicit_slot
        updates["intent_override"] = "reschedule"
        updates["slot_ambiguity_flag"] = False

    # 5. Vague slot phrases must NEVER be silently forced into a rigid slot.
    if not explicit_slot and _matches_any(raw_text, VAGUE_TIME_PATTERNS):
        updates["preferred_time_slot"] = None
        updates["slot_ambiguity_flag"] = True
        updates["needs_human_review"] = True

    # 6. Preserve customer question for the RAG node.
    if not details.customer_question:
        q = _extract_question(raw_text)
        if q:
            updates["customer_question"] = q

    return details.model_copy(update=updates)


def offline_guardrail_extract(
    *,
    raw_text: str,
    visit: dict[str, Any],
    dtmf_key: Optional[str],
) -> ExtractedVisitDetails:
    """Deterministic fallback extractor used ONLY when --offline-fallback is passed."""
    slot = _extract_explicit_slot(raw_text)
    vague = (slot is None) and _matches_any(raw_text, VAGUE_TIME_PATTERNS)
    safety = _matches_any(raw_text, SAFETY_PATTERNS)
    dnd = _matches_any(raw_text, DND_PATTERNS)
    cancel = (not dnd) and _matches_any(raw_text, CANCEL_CONTRADICTION_PATTERNS)
    question = _extract_question(raw_text)

    if dnd:
        override = "dnd"
    elif cancel:
        override = "cancel"
    elif slot and slot != visit["scheduled_slot"]:
        override = "reschedule"
    elif dtmf_key == "3":
        override = "reschedule"
    else:
        override = "none"

    draft = ExtractedVisitDetails(
        appliance_type=_detect_appliance(raw_text, visit.get("appliance_type")),
        problem_summary=raw_text[:180] if not dnd and not cancel else None,
        address_landmark=visit.get("address_landmark") if len(raw_text) > 15 else None,
        preferred_date="tomorrow",
        preferred_time_slot=slot,
        slot_ambiguity_flag=vague,
        intent_override=override,
        contradicts_initial_dtmf=(cancel and dtmf_key == "1"),
        urgency_level="emergency" if safety else "normal",
        safety_hazard=safety,
        do_not_call=dnd,
        language=detect_language(raw_text),  # type: ignore[arg-type]
        confidence=0.80,
        needs_human_review=(vague or safety or bool(question and "cost" in question.lower())),
        customer_question=question,
        raw_utterance=raw_text,
    )
    return apply_safety_and_policy_guardrails(
        draft,
        raw_text=raw_text,
        dtmf_key=dtmf_key,
        booked_slot=visit["scheduled_slot"],
    )


def run_detail_agent(
    *,
    raw_text: str,
    visit: dict[str, Any],
    dtmf_key: Optional[str],
    settings: Settings,
    allow_offline_fallback: bool = False,
) -> tuple[ExtractedVisitDetails, str, str]:
    """Extract structured JSON from customer text.

    Returns:
        (ExtractedVisitDetails, extraction_source, model_name)
    """
    if settings.has_openrouter_key:
        llm = get_chat_model(settings)
        chain = DETAIL_EXTRACTION_PROMPT | llm.with_structured_output(ExtractedVisitDetails)
        result: ExtractedVisitDetails = chain.invoke(
            {
                "dtmf_key": dtmf_key or "none",
                "appliance_type": visit["appliance_type"],
                "booked_slot": visit["scheduled_slot"],
                "landmark_on_file": visit["address_landmark"],
                "scheduled_date": str(visit["scheduled_date"]),
                "customer_text": raw_text,
            }
        )
        guarded = apply_safety_and_policy_guardrails(
            result,
            raw_text=raw_text,
            dtmf_key=dtmf_key,
            booked_slot=visit["scheduled_slot"],
        )
        return guarded, "openrouter_llm+guardrails", settings.openrouter_model

    if not allow_offline_fallback:
        raise MissingAPIKeyError(
            "OPENROUTER_API_KEY is not set. Add it to .env for live LLM extraction, "
            "or pass --offline-fallback to run deterministic guardrail tests only."
        )

    extracted = offline_guardrail_extract(
        raw_text=raw_text,
        visit=visit,
        dtmf_key=dtmf_key,
    )
    return extracted, "offline_guardrail", "offline-deterministic"
