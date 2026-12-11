"""Call API: a thin HTTP wrapper around AgentSession (greet / handle_user_turn / end).

The browser does speech-to-text and text-to-speech (Web Speech API); this API only
moves text, so the agent brain is identical to the simulator's. Production swaps the
browser audio for LiveKit + Deepgram + Cartesia without touching session.py.

Live sessions are held in memory: fine for one API process. At scale, a call is pinned
to one voice worker (LiveKit dispatch) and state can be snapshotted to Redis.
"""
import uuid
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response
from pydantic import BaseModel

from app.agent.session import AgentSession
from app.api.deps import current_tenant_id
from app.voice import SpeechUnavailable, synthesize
from app.workers.post_call import analyze_call

router = APIRouter(prefix="/api/calls", tags=["calls"])
SESSIONS: dict[uuid.UUID, AgentSession] = {}


class StartCall(BaseModel):
    lead_id: uuid.UUID
    language: Literal["en", "hinglish", "hi", "mr", "bn", "ta", "te", "gu", "kn", "ml", "pa"] | None = None


class Turn(BaseModel):
    text: str


def _session(call_id: uuid.UUID) -> AgentSession:
    session = SESSIONS.get(call_id)
    if session is None:
        raise HTTPException(404, "Call not found or already ended")
    return session


@router.post("/start")
async def start_call(body: StartCall, tenant_id: uuid.UUID = Depends(current_tenant_id)) -> dict:
    try:
        session = await AgentSession.start(tenant_id, body.lead_id, channel="web", language=body.language)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    greeting = await session.greet()
    SESSIONS[session.state.call_id] = session
    return {"call_id": session.state.call_id, "text": greeting, "language": session.state.language}


@router.post("/{call_id}/turn")
async def take_turn(call_id: uuid.UUID, body: Turn) -> dict:
    session = _session(call_id)
    reply = await session.handle_user_turn(body.text)
    return {
        "text": reply.text,
        "ended": reply.ended,
        "language": session.state.language,
        "stage": session.state.stage,
        "bant_score": session.state.bant_score,
        "latency": reply.latency,
        "tools": [event["tool"] for event in reply.tool_events],
    }


@router.post("/{call_id}/speech")
async def speech(call_id: uuid.UUID, body: Turn) -> Response:
    """Audio for one agent line. Only for live calls, so it can't be used as an open TTS proxy."""
    session = _session(call_id)
    try:
        audio = await synthesize(body.text, session.state.language)
    except SpeechUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc  # the browser falls back to its own voice
    return Response(audio, media_type="audio/mpeg")


@router.post("/{call_id}/end")
async def end_call(call_id: uuid.UUID, background: BackgroundTasks) -> dict:
    session = SESSIONS.pop(call_id, None) or _session(call_id)
    await session.end()
    # Post-call analysis runs after the response is sent. Production: an arq/Celery queue.
    background.add_task(analyze_call, call_id)
    return {"call_id": call_id, "status": "completed", "analysis": "queued"}
