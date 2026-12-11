"""CRM tools: qualification, objections, follow-ups, ending the call."""
from typing import Literal

from pydantic import BaseModel, Field

from app.agent.qualification import BANT, infer_timeline_days
from app.agent.tools.registry import ToolContext, tool
from app.models import Lead, LeadStage, Task

QUALIFIED_SCORE = 60  # at or above this score the lead is qualified and the agent moves to booking


@tool("Record what the lead revealed about Budget, Authority, Need or Timeline. Include only fields you learned.")
async def update_qualification(args: BANT, ctx: ToolContext) -> dict:
    state = ctx.state
    if args.timeline and args.timeline_days is None:
        args.timeline_days = infer_timeline_days(args.timeline)  # recover a field the model skipped
    state.bant = state.bant.model_copy(update=args.model_dump(exclude_none=True))
    score = state.bant_score
    lead = await ctx.db.get(Lead, state.lead_id)
    lead.bant, lead.bant_score = state.bant.model_dump(exclude_none=True), score
    if score >= QUALIFIED_SCORE:
        if lead.stage in (LeadStage.NEW, LeadStage.CONTACTED):
            lead.stage = LeadStage.QUALIFIED
        state.advance("qualified")
    return {"score": score, "still_unknown": state.bant.unknown_fields()}


class ObjectionArgs(BaseModel):
    kind: Literal["price", "timing", "competitor", "authority", "send_email", "not_interested", "other"]
    detail: str = Field(description="The objection in the lead's own words")


@tool(
    "Log an objection: the lead PUSHES BACK (too expensive, not now, send me an email, using a competitor). "
    "Simply asking the price or a question is NOT an objection, so don't log it."
)
async def log_objection(args: ObjectionArgs, ctx: ToolContext) -> dict:
    ctx.state.objections.append(args.model_dump())
    return {"logged": True, "kind": args.kind}


class FollowUpArgs(BaseModel):
    kind: Literal["follow_up_email", "specialist_question", "call_back"]
    note: str = Field(description="What the team should do, e.g. 'Asked whether we integrate with SAP'")


TASK_TITLES = {
    "follow_up_email": "Email the lead the details they asked for",
    "specialist_question": "Specialist to answer a question the agent couldn't",
    "call_back": "Call the lead back",
}


@tool("Create a task for the sales team: email details, have a specialist answer an unanswered question, or call back.")
async def create_follow_up_task(args: FollowUpArgs, ctx: ToolContext) -> dict:
    state = ctx.state
    ctx.db.add(Task(
        tenant_id=state.tenant_id, lead_id=state.lead_id, title=TASK_TITLES[args.kind], kind=args.kind,
        payload={"note": args.note, "call_id": str(state.call_id)},
    ))
    return {"created": True, "kind": args.kind}


class EndCallArgs(BaseModel):
    reason: Literal["completed", "not_interested", "call_back_later", "wrong_person"] = "completed"


class SwitchLanguageArgs(BaseModel):
    language: Literal["en", "hinglish", "hi", "mr", "bn", "ta", "te", "gu", "kn", "ml", "pa"] = Field(
        description="en English, hinglish, hi Hindi, mr Marathi, bn Bengali, ta Tamil, te Telugu, "
                    "gu Gujarati, kn Kannada, ml Malayalam, pa Punjabi"
    )


@tool("Switch the call to another language when the lead asks to speak in it.")
async def switch_language(args: SwitchLanguageArgs, ctx: ToolContext) -> dict:
    ctx.state.language = args.language
    return {"switched_to": args.language, "next": "Reply entirely in this language."}


@tool("End the call, only after the lead has said goodbye or has nothing more to discuss.")
async def end_call(args: EndCallArgs, ctx: ToolContext) -> dict:
    # Deterministic guard on top of the prompt rule: hanging up in the same turn as a booking
    # cut leads off mid-sentence in the benchmark. The error goes back to the model, which recovers.
    if any(e["tool"] == "book_demo" and e["result"].get("booked") for e in ctx.state.turn_events):
        return {"error": "Don't end the call yet: confirm the booking and ask if there's anything else."}
    ctx.state.ended = True
    ctx.state.advance("call_ended")
    return {"ended": True, "reason": args.reason}
