"""Output guardrail: never speak a price or percentage we can't ground.

Before a reply is spoken, every ₹ amount and % figure in it must appear in
text retrieved from the knowledge base during this call (or something the
lead said). Otherwise the reply is replaced with a safe "we'll email exact
pricing" line. Prompt rules make hallucinated prices unlikely; this check
makes a hallucinated price impossible to say out loud.

Known limit: amounts spelled out in words ("two thousand rupees") aren't
parsed. The prompt instructs the model to always write digits.
"""
import re
from collections.abc import Iterable

MONEY = re.compile(r"(?:₹|\brs\.?|\binr)\s*(\d[\d,]*(?:\.\d+)?)|(\d[\d,]*(?:\.\d+)?)\s*(?:rupees|rs\b|inr\b)", re.I)
PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|percent\b)", re.I)


def _normalise(number: str) -> str:
    return number.replace(",", "").removesuffix(".00")


def figures(text: str) -> set[str]:
    """{"₹2999", "30%"}: every money amount and percentage in the text."""
    found = {f"₹{_normalise(a or b)}" for a, b in MONEY.findall(text)}
    found |= {f"{_normalise(p)}%" for p in PERCENT.findall(text)}
    return found


def ungrounded_figures(reply: str, sources: Iterable[str]) -> set[str]:
    return figures(reply) - figures(" ".join(sources))
