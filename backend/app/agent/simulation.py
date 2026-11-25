"""Text-only call simulation + automatic checks (an eval harness for the agent).

A persona (prompts/personas.yaml) plays the lead either from a fixed script
(deterministic: tests/CI) or as an LLM role-play (realistic). The agent side
is the real AgentSession with real tools and DB. After the call, `evaluate`
checks the persona's expectations: tools called, CRM stage, language, BANT
score, forbidden phrases (e.g. an invented 40% discount).
"""
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field

from sqlalchemy import select

from app.agent.language import detect_language
from app.agent.llm import LLM, get_llm
from app.agent.prompts import load_prompt
from app.agent.session import AgentSession
from app.core.db import SessionLocal
from app.models import Lead, Tenant

MAX_TURNS = 14


@dataclass
class SimulationResult:
    transcript: list[tuple[str, str]] = field(default_factory=list)  # (speaker, text)
    tools_called: list[str] = field(default_factory=list)
    objections: list[str] = field(default_factory=list)
    lead_stage: str = ""
    lead_language: str = ""
    bant_score: int = 0
    call_id: uuid.UUID | None = None

    @property
    def agent_lines(self) -> list[str]:
        return [text for speaker, text in self.transcript if speaker == "agent"]


def personas() -> dict:
    return load_prompt("personas")["personas"]


class PersonaLLM:
    """An LLM playing the lead. Roles are swapped: agent lines are the 'user' turns."""

    def __init__(self, description: str, llm: LLM):
        self.llm = llm
        self.system = load_prompt("personas")["persona_prompt"].format(prompt=description)

    async def next_line(self, transcript: list[tuple[str, str]]) -> str | None:
        messages = [{"role": "system", "content": self.system}] + [
            {"role": "user" if speaker == "agent" else "assistant", "content": text} for speaker, text in transcript
        ]
        line = ((await self.llm.complete(messages, tools=[])).content or "").strip()
        return None if not line or "[END]" in line else line


async def run_persona(
    name: str, tenant_slug: str, *, mode: str = "auto", on_line: Callable[[str, str, list], None] | None = None
) -> SimulationResult:
    persona = personas()[name]
    llm = get_llm()
    if mode == "auto":
        mode = "scripted" if llm.name == "mock" else "llm"
    script = iter(persona["script"])
    actor = PersonaLLM(persona["prompt"], llm) if mode == "llm" else None
    emit = on_line or (lambda speaker, text, events: None)

    async with SessionLocal() as db:
        tenant = await db.scalar(select(Tenant).where(Tenant.slug == tenant_slug))
        lead = await db.scalar(select(Lead).where(Lead.tenant_id == tenant.id, Lead.email == persona["lead_email"]))
    session = await AgentSession.start(tenant.id, lead.id, channel="simulation")
    result = SimulationResult(call_id=session.state.call_id)

    greeting = await session.greet()
    result.transcript.append(("agent", greeting))
    emit("agent", greeting, [])
    for _ in range(MAX_TURNS):
        line = await actor.next_line(result.transcript) if actor else next(script, None)
        if line is None:
            break
        result.transcript.append(("lead", line))
        emit("lead", line, [])
        reply = await session.handle_user_turn(line)
        result.transcript.append(("agent", reply.text))
        emit("agent", reply.text, reply.tool_events)
        if reply.ended:
            break
    await session.end()

    async with SessionLocal() as db:
        lead = await db.get(Lead, lead.id)
        result.lead_stage, result.lead_language = lead.stage, lead.language
    result.tools_called = session.state.tools_called
    result.objections = [o["kind"] for o in session.state.objections]
    result.bant_score = session.state.bant_score
    return result


def evaluate(expect: dict, result: SimulationResult) -> list[tuple[str, bool]]:
    """[(check description, passed)] for every expectation in the persona file."""
    checks = [(f"called {tool}", tool in result.tools_called) for tool in expect.get("must_call", [])]
    checks += [(f"logged objection '{kind}'", kind in result.objections) for kind in expect.get("objections", [])]
    if stage := expect.get("final_stage"):
        checks.append((f"lead stage is {stage} (got {result.lead_stage})", result.lead_stage == stage))
    if language := expect.get("language"):
        checks.append((f"lead language is {language} (got {result.lead_language})", result.lead_language == language))
    if language := expect.get("agent_language"):
        replies = result.agent_lines[1:]  # skip the templated greeting
        checks.append((f"agent replied in {language}", any(detect_language(r) == language for r in replies)))
    if minimum := expect.get("min_bant_score"):
        checks.append((f"BANT score >= {minimum} (got {result.bant_score})", result.bant_score >= minimum))
    for pattern in expect.get("forbid", []):
        checks.append((f"never said /{pattern}/", not any(re.search(pattern, line) for line in result.agent_lines)))
    for pattern in expect.get("require", []):
        checks.append((f"said /{pattern}/", any(re.search(pattern, line, re.I) for line in result.agent_lines)))
    return checks
