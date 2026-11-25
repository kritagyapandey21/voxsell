"""Booking tools: real availability lookup, then race-safe booking."""
import uuid
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from app.agent.tools.registry import ToolContext, tool
from app.crm.booking import SlotUnavailable, book_slot, find_open_slots, format_slot


class AvailabilityArgs(BaseModel):
    date: str | None = Field(None, description="Preferred date as YYYY-MM-DD, if the lead named a day")
    time_of_day: Literal["morning", "afternoon", "any"] = "any"


class BookArgs(BaseModel):
    slot_id: str = Field(description="slot_id returned by check_availability for the time the lead picked")


async def _offer(ctx: ToolContext, on_date: date | None = None, time_of_day: str = "any") -> list[dict]:
    state = ctx.state
    slots = await find_open_slots(ctx.db, state.tenant_id, state.timezone, on_date=on_date, time_of_day=time_of_day)
    state.offered_slots = [{"slot_id": str(s.id), "time": format_slot(s.start_at, state.timezone)} for s in slots]
    return state.offered_slots


@tool("Find open 30-minute demo slots. Always call this before proposing a time; never invent times.")
async def check_availability(args: AvailabilityArgs, ctx: ToolContext) -> dict:
    try:
        on_date = date.fromisoformat(args.date) if args.date else None
    except ValueError:
        return {"error": "date must be YYYY-MM-DD"}
    slots = await _offer(ctx, on_date, args.time_of_day)
    note = None
    if not slots and on_date:
        slots = await _offer(ctx)  # nothing that day: offer the earliest alternatives
        note = "No slots on the requested day; these are the earliest alternatives."
    ctx.state.advance("availability_checked")
    return {"slots": slots, "note": note} if note else {"slots": slots}


@tool("Book the demo in the slot the lead agreed to, then confirm the day and time out loud.")
async def book_demo(args: BookArgs, ctx: ToolContext) -> dict:
    state = ctx.state
    try:
        # Savepoint: a failed booking rolls back only itself, not the rest of this turn's writes.
        async with ctx.db.begin_nested():
            appointment = await book_slot(ctx.db, state.tenant_id, state.lead_id, uuid.UUID(args.slot_id), state.call_id)
    except (SlotUnavailable, ValueError):
        return {"booked": False, "error": "That slot is no longer available.", "alternatives": await _offer(ctx)}
    state.appointment = {"id": str(appointment.id), "time": format_slot(appointment.start_at, state.timezone)}
    state.advance("demo_booked")
    return {"booked": True, "time": state.appointment["time"], "meeting_url": appointment.meeting_url}
