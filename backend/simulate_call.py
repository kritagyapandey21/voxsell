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


def print_line(speaker: str, text: str, events: list, latency: dict | None = None) -> None:
    for event in events:
        result = json.dumps(event["result"], ensure_ascii=False, default=str)
        print(paint("tool", f"    [tool] {event['tool']}({json.dumps(event['args'], ensure_ascii=False)}) -> {result[:160]}"))
    label = "AGENT" if speaker == "agent" else "LEAD "
    print(paint(speaker, f"{label}: {text}"))
    if latency and latency.get("first_speech_ms") is not None:
        # first word = tool rounds + time to first token of the spoken reply (incl. model "thinking")
        print(paint("tool", f"    [latency] first word after {latency['first_speech_ms']} ms | "
                            f"LLM TTFT per round {latency.get('llm_ttft_ms')} | {latency.get('llm')}"))


def _speech_stats(values: list) -> str:
    values = sorted(v for v in values if v is not None)
    if not values:
        return "n/a"
    return f"median {values[len(values) // 2]} ms, max {values[-1]} ms"


async def run_once(name: str, tenant: str, mode: str, quiet: bool) -> bool:
    """One simulated call. In quiet mode, the transcript is printed only if a check fails."""
    lines: list[tuple] = []

    def collect(speaker: str, text: str, events: list, latency: dict) -> None:
        lines.append((speaker, text, events, latency))
        if not quiet:
            print_line(speaker, text, events, latency)

    try:
        result = await run_persona(name, tenant, mode=mode, on_line=collect)
    except Exception as exc:  # e.g. every model rate-limited: report it, keep going
        for line in lines:
            print_line(*line)
        print(paint("fail", f"  [ERROR] call crashed: {type(exc).__name__}: {exc}"))
        return False
    checks = evaluate(personas()[name].get("expect", {}), result)
    passed = all(ok for _, ok in checks)
    if quiet and not passed:
        for line in lines:
            print_line(*line)
    if not quiet or not passed:
        print(f"--- Checks (call {result.call_id}) ---")
        for description, ok in checks:
            print(paint("pass" if ok else "fail", f"  [{'PASS' if ok else 'FAIL'}] {description}"))
    print(f"  => {'PASS' if passed else 'FAIL'} | first word {_speech_stats(result.first_speech_ms)} | "
          f"tokens {result.tokens} | models {sorted(result.models_used)}")
    return passed


async def simulate(names: list[str], tenant: str, mode: str, repeat: int = 1, quiet: bool = False) -> bool:
    outcomes: dict[str, list[bool]] = {name: [] for name in names}
    for name in names:
        for run in range(1, repeat + 1):
            print(f"\n=== Persona: {name}  run {run}/{repeat}  (llm: {get_llm().name}, mode: {mode}) ===")
            outcomes[name].append(await run_once(name, tenant, mode, quiet))
    await engine.dispose()
    if repeat > 1 or len(names) > 1:
        print("\n=== Pass rate ===")
        for name, results in outcomes.items():
            print(f"  {name:32} {sum(results)}/{len(results)}  {''.join('✓' if r else '✗' for r in results)}")
    return all(all(r) for r in outcomes.values())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--persona", choices=sorted(personas()))
    parser.add_argument("--all", action="store_true", help="run every persona")
    parser.add_argument("--mode", choices=["auto", "scripted", "llm"], default="auto",
                        help="auto = scripted with the mock LLM, LLM role-play otherwise")
    parser.add_argument("--tenant", default=get_settings().default_tenant_slug)
    parser.add_argument("--repeat", type=int, default=1, help="run each persona N times and print a pass-rate table")
    parser.add_argument("--quiet", action="store_true", help="print transcripts only for failing runs")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--verbose", action="store_true", help="show JSON logs")
    args = parser.parse_args()

    if args.list or not (args.persona or args.all):
        for name, persona in personas().items():
            print(f"{name:32} {persona['lead_email']}")
        return
    setup_logging("INFO" if args.verbose else "WARNING")  # WARNING: failovers and guardrail hits stay visible
    names = sorted(personas()) if args.all else [args.persona]
    sys.exit(0 if asyncio.run(simulate(names, args.tenant, args.mode, args.repeat, args.quiet)) else 1)


if __name__ == "__main__":
    main()
