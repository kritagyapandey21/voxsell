"""End-to-end agent tests: every scripted persona must pass its own checks.

Runs the real AgentSession (tools, state machine, guardrails, DB) with the
deterministic mock LLM, the same thing `python simulate_call.py --all` does.
"""
import pytest
from sqlalchemy import func, select

from app.agent.simulation import evaluate, personas, run_persona
from app.core.db import SessionLocal
from app.models import Call, CallTurn, Task


@pytest.mark.parametrize("name", sorted(personas()))
async def test_persona_passes_its_checks(demo_tenant, name):
    result = await run_persona(name, demo_tenant.slug, mode="scripted")
    failed = [desc for desc, passed in evaluate(personas()[name]["expect"], result) if not passed]
    assert not failed, f"{name} failed: {failed}\n" + "\n".join(f"{s}: {t}" for s, t in result.transcript)


async def test_call_and_turns_are_persisted(demo_tenant):
    result = await run_persona("out_of_scope_asker", demo_tenant.slug, mode="scripted")
    async with SessionLocal() as db:
        call = await db.get(Call, result.call_id)
        turns = await db.scalar(select(func.count()).where(CallTurn.call_id == call.id))
        tasks = await db.scalar(select(func.count()).where(Task.payload["call_id"].astext == str(call.id)))
    assert call.status == "completed" and call.channel == "simulation"
    assert turns >= len(result.transcript)  # user + agent + tool turns
    assert tasks >= 2  # SAP and SOC 2 both handed to a specialist


async def test_spoken_follow_up_promise_always_creates_a_task(demo_tenant):
    """Regression (real-model benchmark): the agent promised a specialist follow-up without calling the tool."""
    from app.agent.llm import LLMResult
    from app.agent.session import AgentSession
    from app.models import Lead

    class PromisesButForgets:  # an LLM that says it will follow up but never calls the tool
        name = "forgetful"

        async def complete(self, messages, tools):
            return LLMResult(content="Good question, I'll have a specialist follow up with you on SOC 2.")

    async with SessionLocal() as db:
        lead = await db.scalar(select(Lead).where(Lead.tenant_id == demo_tenant.id).limit(1))
    session = await AgentSession.start(demo_tenant.id, lead.id, channel="simulation", llm=PromisesButForgets())
    reply = await session.handle_user_turn("Do you have a SOC 2 report?")
    async with SessionLocal() as db:
        tasks = await db.scalar(select(func.count()).where(Task.payload["call_id"].astext == str(session.state.call_id)))
    assert tasks == 1
    assert reply.tool_events[-1]["args"]["auto"] is True
