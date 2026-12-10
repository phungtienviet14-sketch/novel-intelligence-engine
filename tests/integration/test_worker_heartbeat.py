import threading
from datetime import UTC, datetime

from sqlalchemy import text

from nie_worker.main import beat, run


def test_beat_inserts_then_updates_one_row(engine):
    started = datetime.now(UTC)
    beat(engine, "w1", started, {"k": 1})
    beat(engine, "w1", started, {"k": 2}, task_done=True)
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT worker_id, info_json->>'k', last_task_at FROM worker_heartbeats")
        ).all()
    assert len(rows) == 1
    assert rows[0][1] == "2"
    assert rows[0][2] is not None


def test_health_reports_worker_ok_then_down_when_stale(client, engine):
    assert client.get("/api/v1/health").json()["checks"]["worker"]["status"] == "unknown"

    beat(engine, "w1", datetime.now(UTC))
    assert client.get("/api/v1/health").json()["checks"]["worker"]["status"] == "ok"

    with engine.begin() as conn:
        conn.execute(
            text("UPDATE worker_heartbeats SET last_seen_at = now() - interval '10 minutes'")
        )
    body = client.get("/api/v1/health").json()
    assert body["checks"]["worker"]["status"] == "down"
    assert body["status"] == "degraded"


def test_run_loop_stops_on_event(api_settings, engine):
    stop = threading.Event()
    settings = api_settings.model_copy(update={"worker_heartbeat_seconds": 0.05})
    thread = threading.Thread(target=run, args=(settings,), kwargs={"stop_event": stop})
    thread.start()
    try:
        deadline = datetime.now(UTC).timestamp() + 5
        count = 0
        while datetime.now(UTC).timestamp() < deadline and count == 0:
            with engine.connect() as conn:
                count = conn.execute(text("SELECT count(*) FROM worker_heartbeats")).scalar_one()
    finally:
        stop.set()
        thread.join(timeout=5)
    assert count == 1
    assert not thread.is_alive()
