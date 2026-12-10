"""Component health checks. Never include secrets or raw driver messages in results."""

from __future__ import annotations

from dataclasses import dataclass

import redis
from sqlalchemy import text
from sqlalchemy.engine import Engine

from nie_core.config import Settings

OK = "ok"
DEGRADED = "degraded"
DOWN = "down"
UNKNOWN = "unknown"
NOT_CONFIGURED = "not_configured"


@dataclass(frozen=True, slots=True)
class Component:
    name: str
    status: str
    detail: str = ""


def check_database(engine: Engine) -> Component:
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return Component("database", OK)
    except Exception as exc:
        return Component("database", DOWN, type(exc).__name__)


def check_redis(url: str, timeout: float = 1.0) -> Component:
    client = redis.Redis.from_url(url, socket_connect_timeout=timeout, socket_timeout=timeout)
    try:
        client.ping()
        return Component("redis", OK)
    except Exception as exc:
        return Component("redis", DOWN, type(exc).__name__)
    finally:
        client.close()


def check_worker(engine: Engine, stale_seconds: float) -> Component:
    try:
        with engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT max(last_seen_at), "
                    "EXTRACT(EPOCH FROM (now() - max(last_seen_at))) FROM worker_heartbeats"
                )
            ).one()
    except Exception as exc:
        return Component("worker", UNKNOWN, type(exc).__name__)
    if row[0] is None:
        return Component("worker", UNKNOWN, "no heartbeat recorded")
    age = float(row[1])
    if age > stale_seconds:
        return Component("worker", DOWN, f"last heartbeat {int(age)}s ago")
    return Component("worker", OK)


def check_models(settings: Settings) -> Component:
    """Whether a model is configured. No call is made, so a wrong key only shows up in a run."""
    if settings.llm_provider == "mock":
        return Component("models", OK, "mock provider: offline and free, nonsense text")
    if settings.llm_api_key is None or not settings.llm_api_key.get_secret_value().strip():
        return Component("models", NOT_CONFIGURED, "NIE_LLM_API_KEY is empty")
    return Component("models", OK, "API key set, not verified until a run")


def run_checks(engine: Engine, settings: Settings) -> list[Component]:
    return [
        Component("api", OK),
        check_database(engine),
        check_redis(settings.redis_url),
        check_worker(engine, settings.worker_stale_seconds),
        check_models(settings),
    ]


def overall_status(components: list[Component]) -> str:
    by_name = {c.name: c for c in components}
    if by_name["database"].status == DOWN:
        return DOWN
    if any(c.status in (DOWN, DEGRADED) for c in components):
        return DEGRADED
    return OK


def is_ready(components: list[Component]) -> bool:
    by_name = {c.name: c for c in components}
    return by_name["database"].status == OK and by_name["redis"].status == OK
