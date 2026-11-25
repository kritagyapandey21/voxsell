"""Loads versioned prompt files from backend/prompts/*.yaml (nothing is hardcoded)."""
from functools import lru_cache
from pathlib import Path

import yaml

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "prompts"


@lru_cache
def load_prompt(name: str) -> dict:
    """`load_prompt("agent")` -> parsed prompts/agent.yaml (cached per process)."""
    with open(PROMPTS_DIR / f"{name}.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def pick_language(variants: dict[str, str], language: str) -> str:
    """Choose the variant for a language, falling back to English."""
    return variants.get(language) or variants["en"]
