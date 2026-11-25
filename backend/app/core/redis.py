"""Shared async Redis client (cache, pub/sub for live dashboard, job queue)."""
from redis.asyncio import Redis

from app.core.config import get_settings

redis_client: Redis = Redis.from_url(get_settings().redis_url, decode_responses=True)
