"""Redis: (1) each user's most recent trips, (2) a per-user rate limit on plan requests.
Redis is an optimization here, so if it is down we degrade gracefully instead of failing requests."""
import json
import logging
from functools import lru_cache

import redis
from django.conf import settings

log = logging.getLogger(__name__)


@lru_cache
def _r() -> redis.Redis:
    # decode_responses=True returns str instead of bytes. Short timeouts so a dead Redis can't hang requests.
    return redis.Redis.from_url(
        settings.REDIS_URL, decode_responses=True, socket_connect_timeout=1, socket_timeout=1
    )


def _key(user_id: str) -> str:
    return f"recent_trips:{user_id}"


def push_recent(user_id: str, entry: dict) -> None:
    """Stores the newest trip first and keeps the list capped, so it never grows."""
    try:
        pipe = _r().pipeline()
        pipe.lpush(_key(user_id), json.dumps(entry))  # MEMORIZE: LPUSH = add to the front of a list
        pipe.ltrim(_key(user_id), 0, settings.RECENT_TRIPS_MAX - 1)  # MEMORIZE: LTRIM = cap the list
        pipe.expire(_key(user_id), settings.RECENT_TRIPS_TTL_SECONDS)
        pipe.execute()
    except redis.RedisError:
        log.warning("redis unavailable: could not save recent trip", exc_info=True)


def get_recent(user_id: str, n: int = 5) -> list[dict]:
    """Newest first."""
    try:
        return [json.loads(x) for x in _r().lrange(_key(user_id), 0, n - 1)]  # MEMORIZE: LRANGE reads a slice
    except redis.RedisError:
        log.warning("redis unavailable: returning no recent trips", exc_info=True)
        return []


def allow_plan_request(user_id: str) -> bool:
    """Fixed-window rate limit: at most PLAN_LIMIT_PER_HOUR plans per user per hour.
    Protects LLM spend, since one plan triggers about 6 model calls."""
    key = f"ratelimit:plan:{user_id}"
    try:
        pipe = _r().pipeline()
        pipe.set(key, 0, ex=3600, nx=True)  # create the counter with a 1 hour life if it doesn't exist
        pipe.incr(key)                      # MEMORIZE: INCR is atomic, safe under concurrent requests
        _, count = pipe.execute()
        return count <= settings.PLAN_LIMIT_PER_HOUR
    except redis.RedisError:
        return True  # fail open


def allow_guest_request(client_ip: str) -> tuple[bool, str]:
    """Guest demo limits: a few plans per visitor per hour, plus a global daily cap
    so a public demo can never run up the Gemini bill. Fails CLOSED: no Redis, no demo."""
    ip_key = f"ratelimit:guest:{client_ip}"
    day_key = "ratelimit:guest:global"
    try:
        pipe = _r().pipeline()
        pipe.set(ip_key, 0, ex=3600, nx=True)
        pipe.incr(ip_key)
        pipe.set(day_key, 0, ex=86400, nx=True)
        pipe.incr(day_key)
        _, ip_count, _, day_count = pipe.execute()
    except redis.RedisError:
        log.warning("redis unavailable: guest demo disabled", exc_info=True)
        return False, "demo is temporarily unavailable"
    if ip_count > settings.GUEST_LIMIT_PER_HOUR:
        return False, "you have used your demo plans for this hour, try again later"
    if day_count > settings.GUEST_LIMIT_PER_DAY:
        return False, "the demo has reached its daily limit, try again tomorrow"
    return True, ""
