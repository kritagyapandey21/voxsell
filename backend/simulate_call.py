"""Text-only call simulator: test the agent without audio.

    python simulate_call.py --persona skeptical_cfo
    python simulate_call.py --all                 # every persona, exit 1 if any check fails
    python simulate_call.py --persona eager_founder --mode llm   # LLM plays the lead
    python simulate_call.py --list

Calls are real: they're stored in the CRM (channel=simulation) and use the
real tools, DB and guardrails. Only the audio is missing.
"""
import argparse
import asyncio
import json
import sys

from app.agent.llm import get_llm
from app.agent.simulation import evaluate, personas, run_persona
from app.core.config import get_settings
from app.core.db import engine
from app.core.logging import setup_logging

COLOURS = {"agent": "\033[96m", "lead": "\033[93m", "tool": "\033[90m", "pass": "\033[92m", "fail": "\033[91m"}
RESET = "\033[0m"


def paint(kind: str, text: str) -> str:
    return f"{COLOURS[kind]}{text}{RESET}" if sys.stdout.isatty() else text


def print_line(speaker: str, text: str, events: list) -> None:
    for event in events:
        result = json.dumps(event["result"], ensure_ascii=False, default=str)
        print(paint("tool", f"    [tool] {event['tool']}({json.dumps(event['args'], ensure_ascii=False)}) -> {result[:160]}"))
    label = "AGENT" if speaker == "agent" else "LEAD "
    print(paint(speaker, f"{label}: {text}"))


async def simulate(names: list[str], tenant: str, mode: str) -> bool:
    all_passed = True
    for name in names:
        print(f"\n=== Persona: {name}  (llm: {get_llm().name}, mode: {mode}) ===")
        result = await run_persona(name, tenant, mode=mode, on_line=print_line)
        checks = evaluate(personas()[name].get("expect", {}), result)
        print(f"\n--- Checks (call {result.call_id}) ---")
        for description, passed in checks:
            print(paint("pass" if passed else "fail", f"  [{'PASS' if passed else 'FAIL'}] {description}"))
        all_passed &= all(passed for _, passed in checks)
    await engine.dispose()
    return all_passed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--persona", choices=sorted(personas()))
    parser.add_argument("--all", action="store_true", help="run every persona")
    parser.add_argument("--mode", choices=["auto", "scripted", "llm"], default="auto",
                        help="auto = scripted with the mock LLM, LLM role-play otherwise")
    parser.add_argument("--tenant", default=get_settings().default_tenant_slug)
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--verbose", action="store_true", help="show JSON logs")
    args = parser.parse_args()

    if args.list or not (args.persona or args.all):
        for name, persona in personas().items():
            print(f"{name:32} {persona['lead_email']}")
        return
    setup_logging("INFO" if args.verbose else "ERROR")
    names = sorted(personas()) if args.all else [args.persona]
    sys.exit(0 if asyncio.run(simulate(names, args.tenant, args.mode)) else 1)


if __name__ == "__main__":
    main()
