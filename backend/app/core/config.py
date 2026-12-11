"""Application settings, loaded from environment variables / `.env`.

Every tunable lives here, so a live change ("swap the LLM", "turn on phone calls")
is a one-line `.env` edit and never a code change.
"""
from functools import lru_cache
from typing import Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # `.env` lives at the repo root; "../.env" lets us run from backend/ too.
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    # --- App ---
    app_env: Literal["local", "test", "prod"] = "local"
    log_level: str = "INFO"
    default_tenant_slug: str = "cloudbooks"

    # --- Infra ---
    database_url: str = "postgresql+asyncpg://voxsell:voxsell@localhost:5432/voxsell"
    redis_url: str = "redis://localhost:6379/0"

    # --- LLM (provider-agnostic: switch with LLM_PROVIDER + LLM_MODEL) ---
    llm_provider: Literal["openai", "groq", "gemini", "mock"] = "groq"
    llm_model: str = "openai/gpt-oss-120b"
    llm_reasoning_effort: Literal["", "low", "medium", "high"] = "low"  # reasoning models only; "" = don't send
    # Failover chain, tried in order after the primary: "groq:openai/gpt-oss-20b,gemini:gemini-2.5-flash"
    llm_fallbacks: str = "groq:openai/gpt-oss-20b"
    llm_max_rate_limit_wait_s: float = 2.0  # wait this long on a 429 before failing over (live call budget)
    # Who plays the lead in `simulate_call.py --mode llm` (a different model, so it uses separate rate limits).
    simulation_persona_llm: str = "groq:qwen/qwen3.8-27b"
    openai_api_key: str = ""
    groq_api_key: str = ""
    gemini_api_key: str = ""

    # --- Embeddings (see app/rag/embeddings.py for dimensions per provider) ---
    embedding_provider: Literal["openai", "local", "hash"] = "local"
    embedding_model: str = ""  # empty = the provider's default model

    # --- Voice (Phase 2) ---
    livekit_url: str = "ws://localhost:7880"
    livekit_api_key: str = ""
    livekit_api_secret: str = ""
    deepgram_api_key: str = ""
    cartesia_api_key: str = ""
    elevenlabs_api_key: str = ""
    sarvam_api_key: str = ""  # natural voices for Indian languages (app/voice.py)
    sarvam_speaker: str = "priya"

    # --- Auth (Phase 5) ---
    jwt_secret: str = "change-me-in-prod"
    jwt_expiry_minutes: int = 720

    # --- Feature flags ---
    feature_phone_calls: bool = False
    feature_hubspot_sync: bool = False
    feature_recording: bool = False

    @field_validator("database_url")
    @classmethod
    def _to_asyncpg_url(cls, url: str) -> str:
        """Accept URLs exactly as Neon / Supabase / Render print them.

        postgres:// and postgresql:// become postgresql+asyncpg://, and libpq's
        `sslmode=require` becomes asyncpg's `ssl=require` (asyncpg rejects sslmode).
        """
        parts = urlsplit(url)
        scheme = "postgresql+asyncpg" if parts.scheme in ("postgres", "postgresql") else parts.scheme
        query = [
            ("ssl" if key == "sslmode" else key, value)
            for key, value in parse_qsl(parts.query)
            if key != "channel_binding"  # libpq-only option, unknown to asyncpg
        ]
        return urlunsplit(parts._replace(scheme=scheme, query=urlencode(query)))


@lru_cache
def get_settings() -> Settings:
    """Cached so `.env` is parsed once per process."""
    return Settings()
