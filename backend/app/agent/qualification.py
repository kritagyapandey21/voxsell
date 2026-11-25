"""BANT schema (filled by LLM function calling) and the hybrid lead score.

The LLM extracts facts: it calls `update_qualification` with fields of this
Pydantic model, and field descriptions become the JSON schema it sees.
Code computes the score: rules are deterministic, explainable and easy to
change live. Phase 3 blends in an LLM "fit" judgement via `hybrid_score`.
"""
import re
from typing import Literal

from pydantic import BaseModel, Field

STARTER_PLAN_INR = 999  # cheapest plan: a budget below this can't buy anything

_TIMELINE = re.compile(r"(\d+|a|an|one|two|three|four|six) (day|week|month)s?|next quarter|this quarter|this month|next month|asap", re.I)
_NUMBERS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "six": 6}
_UNIT_DAYS = {"day": 1, "week": 7, "month": 30}
_PHRASE_DAYS = {"next quarter": 90, "this quarter": 60, "this month": 30, "next month": 45, "asap": 7}


def infer_timeline_days(text: str) -> int | None:
    """'within two weeks' -> 14, 'next quarter' -> 90. Server-side recovery for when the LLM
    records a timeline but skips the numeric field the score depends on."""
    match = _TIMELINE.search(text)
    if not match:
        return None
    if match.group(2):
        count = _NUMBERS.get(match.group(1).lower()) or int(match.group(1))
        return count * _UNIT_DAYS[match.group(2).lower()]
    return _PHRASE_DAYS[match.group(0).lower()]

# Points per BANT dimension (max 25 each = 100). Edit these to change the formula.
WEIGHTS = {"budget": 25, "authority": 25, "need": 25, "timeline": 25}
RULES_SHARE = 0.7  # hybrid = 70% rules + 30% LLM fit score


class BANT(BaseModel):
    budget: str | None = Field(None, description="What the lead said about budget, in their words")
    budget_inr_per_month: int | None = Field(None, description="Monthly budget in INR if a number was given")
    authority: Literal["decision_maker", "influencer", "no_authority"] | None = Field(
        None, description="decision_maker if they decide alone; influencer if someone else signs off"
    )
    decision_maker: str | None = Field(None, description="Name or role of whoever signs off, if not the lead")
    need: str | None = Field(None, description="Their main accounting problem or goal")
    pain_points: list[str] | None = Field(None, description="Specific pains, e.g. 'manual GST filing'")
    timeline: str | None = Field(None, description="When they want a solution, in their words")
    timeline_days: int | None = Field(
        None, description="ALWAYS set this whenever timeline is set: the timeline in days, e.g. 'two weeks' = 14, 'next quarter' = 90"
    )

    def unknown_fields(self) -> list[str]:
        known = {
            "budget": self.budget or self.budget_inr_per_month,
            "authority": self.authority,
            "need": self.need or self.pain_points,
            "timeline": self.timeline or self.timeline_days,
        }
        return [name for name, value in known.items() if not value]


def _fraction(bant: BANT) -> dict[str, float]:
    """How complete/strong each dimension is, from 0.0 to 1.0."""
    if bant.budget_inr_per_month is not None:
        budget = 1.0 if bant.budget_inr_per_month >= STARTER_PLAN_INR else 0.2
    else:
        budget = 0.8 if bant.budget else 0.0

    authority = {"decision_maker": 1.0, "influencer": 0.6, "no_authority": 0.2}.get(bant.authority or "", 0.0)

    need = 0.0
    if bant.need or bant.pain_points:
        need = 1.0 if bant.pain_points else 0.8

    if bant.timeline_days is not None:
        timeline = 1.0 if bant.timeline_days <= 30 else 0.6 if bant.timeline_days <= 90 else 0.2
    else:
        timeline = 0.4 if bant.timeline else 0.0

    return {"budget": budget, "authority": authority, "need": need, "timeline": timeline}


def rule_score(bant: BANT) -> int:
    return round(sum(WEIGHTS[dim] * frac for dim, frac in _fraction(bant).items()))


def hybrid_score(bant: BANT, llm_fit_score: int | None = None) -> int:
    """Rules alone during the call; rules + LLM judgement after it (Phase 3)."""
    rules = rule_score(bant)
    if llm_fit_score is None:
        return rules
    return round(RULES_SHARE * rules + (1 - RULES_SHARE) * llm_fit_score)
