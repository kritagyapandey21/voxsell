"""Short-term memory for one call, plus the stage machine that drives its agenda.

Split of responsibilities:
  * The LLM handles language: what to say and which tool to call.
  * The state machine handles the agenda: which goal is injected into the system
    prompt this turn (greeting -> discovery -> booking -> wrap-up). The call can't
    skip qualification or wander, and every stage change is a logged, testable event.
"""
import uuid
from dataclasses import dataclass, field
from enum import StrEnum

from app.agent.qualification import BANT, hybrid_score
from app.core.logging import get_logger

log = get_logger(__name__)


class Stage(StrEnum):
    GREETING = "greeting"
    DISCOVERY = "discovery"
    BOOKING = "booking"
    WRAP_UP = "wrap_up"
    ENDED = "ended"


# (current stage, event) -> next stage. "*" matches any stage.
TRANSITIONS: dict[tuple[str, str], Stage] = {
    (Stage.GREETING, "user_spoke"): Stage.DISCOVERY,
    (Stage.GREETING, "availability_checked"): Stage.BOOKING,
    (Stage.DISCOVERY, "qualified"): Stage.BOOKING,
    (Stage.DISCOVERY, "availability_checked"): Stage.BOOKING,
    (Stage.BOOKING, "demo_booked"): Stage.WRAP_UP,
    (Stage.DISCOVERY, "demo_booked"): Stage.WRAP_UP,
    ("*", "call_ended"): Stage.ENDED,
}


@dataclass
class ConversationState:
    tenant_id: uuid.UUID
    lead_id: uuid.UUID
    call_id: uuid.UUID
    timezone: str
    language: str = "en"
    stage: Stage = Stage.GREETING
    bant: BANT = field(default_factory=BANT)
    messages: list[dict] = field(default_factory=list)  # OpenAI-format chat history (no system msg)
    objections: list[dict] = field(default_factory=list)
    offered_slots: list[dict] = field(default_factory=list)
    appointment: dict | None = None
    grounding: list[str] = field(default_factory=list)  # KB text retrieved this call (for guardrails)
    tools_called: list[str] = field(default_factory=list)
    tokens: dict = field(default_factory=lambda: {"prompt": 0, "completion": 0, "llm_calls": 0})  # for cost per call
    models_used: set[str] = field(default_factory=set)  # more than one = a failover happened
    ended: bool = False
    # Per-turn scratch, reset at each user turn:
    turn_events: list[dict] = field(default_factory=list)
    turn_citations: list[str] = field(default_factory=list)
    # Turns waiting to be written to call_turns:
    pending_turns: list[dict] = field(default_factory=list)

    @property
    def bant_score(self) -> int:
        return hybrid_score(self.bant)

    def advance(self, event: str) -> None:
        next_stage = TRANSITIONS.get((self.stage, event)) or TRANSITIONS.get(("*", event))
        if next_stage and next_stage != self.stage:
            log.info("agent.stage", extra={"data": {"from": self.stage, "to": next_stage, "event": event}})
            self.stage = next_stage

    def start_user_turn(self, text: str) -> None:
        self.turn_events, self.turn_citations = [], []
        self.messages.append({"role": "user", "content": text})
        self.pending_turns.append({"role": "user", "text": text, "language": self.language})
        self.advance("user_spoke")

    def record_tool(self, name: str, args: dict, result: dict) -> None:
        self.tools_called.append(name)
        self.turn_events.append({"tool": name, "args": args, "result": result})
        self.pending_turns.append({"role": "tool", "tool_name": name, "text": f"{args} -> {result}"})

    def add_agent_turn(self, text: str, latency: dict | None = None) -> None:
        self.messages.append({"role": "assistant", "content": text})
        self.pending_turns.append({
            "role": "agent", "text": text, "language": self.language,
            "latency": latency or {}, "citations": list(self.turn_citations),
        })
