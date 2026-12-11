"""AgentSession: one live conversation. This is the agent "brain".

Transport-agnostic: the text simulator (Phase 1) and the voice worker (Phase 2)
both just call `greet()`, `handle_user_turn(text)` and `end()`.

One user turn:
  detect language -> LLM (+ tool calls, up to MAX_TOOL_ROUNDS) -> price guardrail
  -> persist turns + lead snapshot in one DB transaction.
"""
import json
import re
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.guardrails import ungrounded_figures
from app.agent.language import detect_language
from app.agent.llm import LLM, LLMResult, get_llm
from app.agent.memory import LeadContext, load_lead_context, render_lead_context
from app.agent.prompts import load_prompt, pick_language
from app.agent.qualification import BANT
from app.agent.state import ConversationState
from app.agent.tools import ToolContext, execute_tool, tool_schemas
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.core.logging import bind_context, get_logger
from app.models import Call, CallStatus, CallTurn, Lead, LeadStage

log = get_logger(__name__)
MAX_TOOL_ROUNDS = 5  # stop runaway tool loops; one turn rarely needs more than 3
# Phrases that commit the team to doing something after the call (English + Hinglish).
FOLLOW_UP_PROMISE = re.compile(
    r"specialist|follow[ -]?up|get back to you|e-?mail (you )?(the )?(details|pricing|info)|details e-?mail", re.I
)


@dataclass
class AgentReply:
    text: str
    tool_events: list[dict]
    ended: bool
    latency: dict  # agent_ms, first_speech_ms, llm_ttft_ms per LLM round, llm (model that answered)


class AgentSession:
    def __init__(self, state: ConversationState, lead: LeadContext, llm: LLM):
        self.state, self.lead, self.llm = state, lead, llm
        self._seq = 0

    # ------------------------------------------------------------------ lifecycle
    @classmethod
    async def start(
        cls, tenant_id: uuid.UUID, lead_id: uuid.UUID, *, channel: str = "web", llm: LLM | None = None,
        language: str | None = None,
    ) -> "AgentSession":
        llm = llm or get_llm()
        now = datetime.now(timezone.utc)
        async with SessionLocal() as db:
            lead_ctx = await load_lead_context(db, tenant_id, lead_id)
            if language:  # the caller picked one; otherwise use the lead's saved preference
                lead_ctx.language = language
            call = Call(
                tenant_id=tenant_id, lead_id=lead_id, channel=channel, status=CallStatus.IN_PROGRESS,
                started_at=now, language=lead_ctx.language,
                metrics={"prompt_version": load_prompt("agent")["version"], "llm": llm.name},
            )
            db.add(call)
            lead = await db.get(Lead, lead_id)
            if lead.stage == LeadStage.NEW:
                lead.stage = LeadStage.CONTACTED
            lead.last_contacted_at = now
            await db.commit()
        bind_context(call_id=str(call.id), tenant_id=str(tenant_id))
        state = ConversationState(
            tenant_id=tenant_id, lead_id=lead_id, call_id=call.id, timezone=lead_ctx.timezone,
            language=lead_ctx.language, bant=BANT(**lead_ctx.bant),
        )
        log.info("call.started", extra={"data": {"lead": lead_ctx.full_name, "llm": llm.name, "channel": channel}})
        return cls(state, lead_ctx, llm)

    async def greet(self) -> str:
        """Templated, not LLM-generated: the first words play instantly, with zero model latency."""
        prompt = load_prompt("agent")
        templates = prompt["returning_greetings"] if self.lead.is_returning else prompt["greetings"]
        text = pick_language(templates, self.state.language).format(
            first_name=self.lead.first_name, agent_name=self._profile("agent_name"), company_name=self._profile("company_name"),
        )
        if get_settings().feature_recording:
            text = f"{pick_language(prompt['recording_notice'], self.state.language)} {text}"
        self.state.add_agent_turn(text)
        async with SessionLocal() as db:
            await self._save(db)
        return text

    async def handle_user_turn(self, text: str) -> AgentReply:
        state = self.state
        state.language = detect_language(text, state.language)
        state.start_user_turn(text)
        started = time.perf_counter()
        timing: dict = {}
        async with SessionLocal() as db:
            ctx = ToolContext(db=db, state=state)
            try:
                reply, timing = await self._think(ctx, started)
            except Exception:
                log.exception("agent.turn_failed")
                reply = self._fallback("error")
            reply = self._enforce_grounding(reply)
            await self._record_unlogged_promise(reply, text, ctx)
            latency = {
                "agent_ms": round((time.perf_counter() - started) * 1000),
                "llm": getattr(self.llm, "last_used", self.llm.name),
                **timing,
            }
            state.add_agent_turn(reply, latency=latency)
            await self._save(db)
        return AgentReply(text=reply, tool_events=state.turn_events, ended=state.ended, latency=latency)

    async def end(self) -> None:
        state = self.state
        async with SessionLocal() as db:
            call = await db.get(Call, state.call_id)
            call.status, call.ended_at = CallStatus.COMPLETED, datetime.now(timezone.utc)
            call.duration_seconds = int((call.ended_at - call.started_at).total_seconds())
            call.language, call.bant, call.bant_score = state.language, state.bant.model_dump(exclude_none=True), state.bant_score
            call.objections = state.objections
            call.outcome = "demo_booked" if state.appointment else None
            call.metrics = {**call.metrics, "tokens": state.tokens, "models_used": sorted(state.models_used)}
            await db.commit()
        log.info("call.ended", extra={"data": {"stage": state.stage, "score": state.bant_score, "tools": state.tools_called}})
        # Phase 3: enqueue the post-call pipeline (summary, sentiment, scoring, follow-up email) here.

    # ------------------------------------------------------------------ internals
    async def _think(self, ctx: ToolContext, turn_started: float) -> tuple[str, dict]:
        """Returns (reply, timing). first_speech_ms = tool rounds + the final round's time to
        first token: how long the caller hears silence before the agent starts speaking."""
        timing: dict = {"llm_ttft_ms": [], "first_speech_ms": None}
        for _ in range(MAX_TOOL_ROUNDS):
            round_started = time.perf_counter()
            result = await self.llm.complete(self._messages(), tool_schemas())
            self._account(result)
            if result.ttft_ms is not None:
                timing["llm_ttft_ms"].append(result.ttft_ms)
            if not result.tool_calls:
                if result.ttft_ms is not None:
                    timing["first_speech_ms"] = round((round_started - turn_started) * 1000) + result.ttft_ms
                return (result.content or "").strip() or self._fallback("error"), timing
            self.state.messages.append(_assistant_tool_message(result))
            for call in result.tool_calls:
                args, output = await execute_tool(call.name, call.arguments, ctx)
                self.state.record_tool(call.name, args, output)
                self.state.messages.append(
                    {"role": "tool", "tool_call_id": call.id, "content": json.dumps(output, ensure_ascii=False, default=str)}
                )
        log.warning("agent.max_tool_rounds")
        return self._fallback("error"), timing

    def _account(self, result: LLMResult) -> None:
        tokens = self.state.tokens
        tokens["prompt"] += result.usage.get("prompt_tokens", 0)
        tokens["completion"] += result.usage.get("completion_tokens", 0)
        tokens["llm_calls"] += 1
        self.state.models_used.add(getattr(self.llm, "last_used", self.llm.name))

    def _messages(self) -> list[dict]:
        """System prompt is rebuilt every round, so it always reflects the current stage, language and BANT."""
        prompt, state = load_prompt("agent"), self.state
        unknown = state.bant.unknown_fields()
        known = state.bant.model_dump(exclude_none=True)
        qualification = (
            f"Score {state.bant_score}/100. Known: {json.dumps(known, ensure_ascii=False) if known else 'nothing yet'}. "
            f"Still unknown: {', '.join(unknown) or 'nothing'}.\n"
            f"Demo booked: {'yes, ' + state.appointment['time'] if state.appointment else 'no'}"
        )
        today = datetime.now(ZoneInfo(state.timezone))
        system = prompt["system"].format(
            agent_name=self._profile("agent_name"), company_name=self._profile("company_name"),
            product_summary=self._profile("product_summary"), today=today.strftime("%A %d %B %Y"), timezone=state.timezone,
            lead_context=render_lead_context(self.lead), stage_goal=prompt["stage_goals"][state.stage],
            qualification=qualification, language_instruction=pick_language(prompt["languages"], state.language),
        )
        return [{"role": "system", "content": system}, *state.messages]

    def _enforce_grounding(self, reply: str) -> str:
        user_lines = [m["content"] for m in self.state.messages if m["role"] == "user"]
        bad = ungrounded_figures(reply, self.state.grounding + user_lines)
        if not bad:
            return reply
        log.warning("guardrail.ungrounded_price", extra={"data": {"figures": sorted(bad), "reply": reply}})
        return self._fallback("price_unverified")

    async def _record_unlogged_promise(self, reply: str, user_text: str, ctx: ToolContext) -> None:
        """Safety net: if the reply promises a follow-up but the model didn't create the task,
        create it here. In the benchmark the agent said "a specialist will follow up" without
        calling the tool, and in production nobody would have followed up."""
        if not FOLLOW_UP_PROMISE.search(reply) or any(e["tool"] == "create_follow_up_task" for e in self.state.turn_events):
            return
        kind = "specialist_question" if re.search(r"specialist", reply, re.I) else "follow_up_email"
        raw = json.dumps({"kind": kind, "note": f"Agent promised: {reply} | Lead said: {user_text}"}, ensure_ascii=False)
        args, result = await execute_tool("create_follow_up_task", raw, ctx)
        self.state.record_tool("create_follow_up_task", {**args, "auto": True}, result)
        log.warning("agent.unlogged_promise_recorded", extra={"data": {"kind": kind, "reply": reply}})

    def _fallback(self, kind: str) -> str:
        return pick_language(load_prompt("agent")["fallbacks"][kind], self.state.language)

    def _profile(self, key: str) -> str:
        return self.lead.tenant_profile.get(key, "")

    async def _save(self, db: AsyncSession) -> None:
        """Commit pending turns + the lead's live language, together with this turn's tool writes."""
        for turn in self.state.pending_turns:
            self._seq += 1
            db.add(CallTurn(tenant_id=self.state.tenant_id, call_id=self.state.call_id, seq=self._seq, **turn))
        self.state.pending_turns.clear()
        lead = await db.get(Lead, self.state.lead_id)
        lead.language = self.state.language
        await db.commit()


def _assistant_tool_message(result: LLMResult) -> dict:
    return {
        "role": "assistant",
        "content": result.content,
        "tool_calls": [
            {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": c.arguments}} for c in result.tool_calls
        ],
    }

