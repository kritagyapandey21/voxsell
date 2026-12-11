"""Text-to-speech for Indian languages through Sarvam AI (https://docs.sarvam.ai).

Browsers often have no voice for Punjabi, Tamil and so on. The key stays on the server:
the call page asks us for audio and we ask Sarvam. The spoken text is sent to Sarvam.
"""
import base64

import httpx

from app.core.config import get_settings
from app.core.logging import get_logger

log = get_logger(__name__)
URL = "https://api.sarvam.ai/text-to-speech"
MAX_CHARS = 2500  # Sarvam's per-request limit


class SpeechUnavailable(Exception):
    pass


async def synthesize(text: str, language: str) -> bytes:
    """MP3 audio of `text`. `language` is our code ("pa", "ta", ...)."""
    settings = get_settings()
    if not settings.sarvam_api_key:
        raise SpeechUnavailable("SARVAM_API_KEY is not set")
    code = "en-IN" if language in ("en", "hinglish") else f"{language}-IN"
    body = {
        "text": text[:MAX_CHARS], "language_code": code, "model": "bulbul:v3",
        "speaker": settings.sarvam_speaker, "output_audio_codec": "mp3",
    }
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.post(URL, json=body, headers={"api-subscription-key": settings.sarvam_api_key})
        response.raise_for_status()
        return base64.b64decode(response.json()["audios"][0])
    except httpx.HTTPStatusError as exc:
        log.warning("tts.failed", extra={"data": {"status": exc.response.status_code, "body": exc.response.text[:300]}})
        raise SpeechUnavailable(f"Sarvam returned {exc.response.status_code}") from exc
    except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
        log.warning("tts.failed", extra={"data": {"error": exc.__class__.__name__}})
        raise SpeechUnavailable("Could not reach Sarvam") from exc
