"""Pure unit tests (no DB): language detection, scoring, guardrails, chunking, tool registry."""
import json

import pytest

from app.agent.guardrails import figures, ungrounded_figures
from app.agent.language import detect_language
from app.agent.prompts import load_prompt
from app.agent.qualification import BANT, hybrid_score, rule_score
from app.agent.tools import REGISTRY, execute_tool, tool_schemas
from app.rag.chunking import MAX_CHARS, chunk_document
from app.rag.search import keyword_query


# ---- language ---------------------------------------------------------------
@pytest.mark.parametrize(("text", "expected"), [
    ("What does the Growth plan cost per month?", "en"),
    ("Accha, aur Starter plan ka price kitna hai?", "hinglish"),
    ("Haan ji, boliye. Main Rohan hoon.", "hinglish"),
    ("मुझे प्राइसिंग के बारे में बताइए", "hi"),
    ("Tally से migrate कैसे होगा?", "hi"),
])
def test_detect_language(text, expected):
    assert detect_language(text) == expected


@pytest.mark.parametrize("text, expected", [
    ("मला Starter plan ची किंमत किती आहे?", "mr"),
    ("मुझे Starter plan का price बताइए", "hi"),
    ("Starter plan এর দাম কত?", "bn"),
    ("Starter plan விலை என்ன?", "ta"),
    ("Starter plan ధర ఎంత?", "te"),
    ("Starter plan ની કિંમત કેટલી છે?", "gu"),
    ("Starter plan ಬೆಲೆ ಎಷ್ಟು?", "kn"),
    ("Starter plan വില എത്രയാണ്?", "ml"),
    ("Starter plan ਦੀ ਕੀਮਤ ਕਿੰਨੀ ਹੈ।", "pa"),
])
def test_detect_indian_languages(text, expected):
    assert detect_language(text) == expected


def test_every_language_has_all_templates():
    prompt = load_prompt("agent")
    codes = set(prompt["languages"])
    for group in (prompt["greetings"], prompt["returning_greetings"], prompt["recording_notice"], *prompt["fallbacks"].values()):
        assert set(group) == codes


def test_short_utterance_keeps_previous_language():
    assert detect_language("ok sure", previous="hinglish") == "hinglish"


# ---- qualification scoring --------------------------------------------------
def test_fully_qualified_lead_scores_high():
    bant = BANT(budget_inr_per_month=3000, authority="decision_maker", need="invoicing chaos",
                pain_points=["manual GST"], timeline_days=14)
    assert rule_score(bant) == 100


def test_empty_bant_scores_zero_and_lists_unknowns():
    assert rule_score(BANT()) == 0
    assert BANT().unknown_fields() == ["budget", "authority", "need", "timeline"]


def test_budget_below_cheapest_plan_scores_low():
    assert rule_score(BANT(budget_inr_per_month=500)) < rule_score(BANT(budget_inr_per_month=1500))


def test_slow_timeline_scores_less_than_fast():
    assert rule_score(BANT(timeline_days=180)) < rule_score(BANT(timeline_days=90)) < rule_score(BANT(timeline_days=14))


def test_hybrid_blends_llm_fit():
    bant = BANT(authority="decision_maker", need="x")  # rules: 25 + 20 = 45
    assert hybrid_score(bant) == 45
    assert hybrid_score(bant, llm_fit_score=100) == round(0.7 * 45 + 30)


# ---- guardrails -------------------------------------------------------------
def test_figures_normalises_formats():
    assert figures("Growth is ₹2,999 per month or Rs. 29990 a year, 30% off") == {"₹2999", "₹29990", "30%"}


def test_invented_discount_is_ungrounded():
    kb = ["Registered startups get 30% off the first year.", "Growth plan: ₹2,999 per month"]
    assert ungrounded_figures("I can give you 40% off!", kb) == {"40%"}
    assert ungrounded_figures("Growth is ₹2,999 per month, and startups get 30% off.", kb) == set()


# ---- chunking / keyword query -------------------------------------------------
def test_chunks_split_on_headings_and_carry_context():
    text = "# Pricing\nIntro\n## Growth plan: ₹2,999 per month\n- 5 users\n## Starter plan: ₹999\n- 1 user"
    chunks = chunk_document("CloudBooks Pricing", text)
    assert [c.heading for c in chunks] == ["Pricing", "Growth plan: ₹2,999 per month", "Starter plan: ₹999"]
    assert chunks[1].content.startswith("CloudBooks Pricing > Growth plan")


def test_long_sections_are_windowed():
    chunks = chunk_document("Doc", "## Big\n" + "\n\n".join(["word " * 100] * 10))
    assert len(chunks) > 1 and all(len(c.content) <= MAX_CHARS + 50 for c in chunks)


def test_keyword_query_ors_terms():
    assert keyword_query("kitna price hai?") == "kitna | price | hai"
    assert keyword_query("???") is None


# ---- tool registry ----------------------------------------------------------
def test_all_tools_registered_with_schemas():
    expected = {"search_knowledge_base", "check_availability", "book_demo", "update_qualification",
                "log_objection", "create_follow_up_task", "end_call"}
    assert expected <= set(REGISTRY)
    for schema in tool_schemas():
        assert schema["function"]["description"] and schema["function"]["parameters"]["type"] == "object"


async def test_switch_language_changes_the_call_language():
    import uuid
    from app.agent.state import ConversationState
    from app.agent.tools import ToolContext
    state = ConversationState(tenant_id=uuid.uuid4(), lead_id=uuid.uuid4(), call_id=uuid.uuid4(), timezone="Asia/Kolkata", language="te")
    await execute_tool("switch_language", json.dumps({"language": "hi"}), ToolContext(db=None, state=state))
    assert state.language == "hi"


async def test_invalid_tool_args_return_error_instead_of_raising():
    _, result = await execute_tool("log_objection", json.dumps({"kind": "bogus"}), ctx=None)
    assert "error" in result
    _, result = await execute_tool("no_such_tool", "{}", ctx=None)
    assert "Unknown tool" in result["error"]


@pytest.mark.parametrize(("text", "days"), [
    ("within two weeks", 14), ("next quarter", 90), ("in 3 months", 90), ("asap", 7), ("someday", None),
])
def test_infer_timeline_days(text, days):
    from app.agent.qualification import infer_timeline_days
    assert infer_timeline_days(text) == days


async def test_end_call_refused_in_the_same_turn_as_a_booking():
    import uuid
    from app.agent.state import ConversationState
    from app.agent.tools import ToolContext
    state = ConversationState(tenant_id=uuid.uuid4(), lead_id=uuid.uuid4(), call_id=uuid.uuid4(), timezone="Asia/Kolkata")
    state.record_tool("book_demo", {"slot_id": "x"}, {"booked": True})
    _, result = await execute_tool("end_call", "{}", ToolContext(db=None, state=state))
    assert "error" in result and not state.ended
    state.turn_events = []  # next turn: the lead said goodbye
    _, result = await execute_tool("end_call", "{}", ToolContext(db=None, state=state))
    assert result["ended"] and state.ended
