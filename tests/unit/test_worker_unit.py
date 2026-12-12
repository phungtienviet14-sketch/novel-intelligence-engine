import signal
import threading
import time
import uuid
from datetime import UTC, datetime

import nie_worker.main as worker_main
from nie_core.config import Settings

DB = "postgresql+psycopg://nie:pw@127.0.0.1:5432/nie"


def test_worker_id_names_host_and_process():
    worker_id = worker_main.default_worker_id()
    host, _, pid = worker_id.rpartition("-")
    assert host and pid.isdigit()


def test_heartbeat_loop_survives_errors_and_keeps_beating(monkeypatch):
    calls: list[int] = []

    def flaky_beat(*_args, **_kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("database is restarting")

    touched: list[tuple[str, object]] = []
    monkeypatch.setattr(worker_main, "beat", flaky_beat)
    monkeypatch.setattr(
        worker_main, "touch_runs", lambda _engine, wid, rid: touched.append((wid, rid)) or 0
    )
    active = worker_main.ActiveRun()
    active.set(run_id := uuid.uuid4())

    stop = threading.Event()
    thread = threading.Thread(
        target=worker_main._heartbeat_loop,
        args=(None, "w1", datetime.now(UTC), {}, 0.01, stop, active),
        daemon=True,
    )
    thread.start()
    deadline = time.monotonic() + 5
    while len(calls) < 3 and time.monotonic() < deadline:
        time.sleep(0.01)
    stop.set()
    thread.join(timeout=2)

    assert len(calls) >= 3  # the first failure did not stop the loop
    assert touched and set(touched) == {("w1", run_id)}  # the active run is refreshed on every beat
    assert not thread.is_alive()


def test_main_installs_handlers_that_request_a_graceful_stop(monkeypatch):
    handlers: dict[int, object] = {}
    captured: dict[str, threading.Event] = {}

    monkeypatch.setattr(
        worker_main, "get_settings", lambda: Settings(_env_file=None, database_url=DB)
    )
    monkeypatch.setattr(worker_main, "configure_logging", lambda _level: None)
    monkeypatch.setattr(
        worker_main.signal, "signal", lambda sig, handler: handlers.update({sig: handler})
    )
    monkeypatch.setattr(
        worker_main, "run", lambda _settings, *, stop_event: captured.update(stop=stop_event)
    )

    worker_main.main()

    assert signal.SIGINT in handlers
    assert not captured["stop"].is_set()
    handlers[signal.SIGINT](signal.SIGINT, None)
    assert captured["stop"].is_set()


def test_nothing_is_touched_while_no_run_is_active(monkeypatch):
    touched: list[object] = []
    monkeypatch.setattr(worker_main, "beat", lambda *_a, **_k: None)
    monkeypatch.setattr(worker_main, "touch_runs", lambda _e, _w, rid: touched.append(rid) or 0)
    active = worker_main.ActiveRun()
    stop = threading.Event()
    thread = threading.Thread(
        target=worker_main._heartbeat_loop,
        args=(None, "w1", datetime.now(UTC), {}, 0.01, stop, active),
        daemon=True,
    )
    thread.start()
    time.sleep(0.1)
    active.set(run_id := uuid.uuid4())
    time.sleep(0.1)
    active.clear()
    time.sleep(0.05)  # a beat already in flight lands
    seen = [rid for rid in touched if rid is not None]
    time.sleep(0.1)
    stop.set()
    thread.join(timeout=2)
    assert seen and set(seen) == {run_id}  # never touched before the run was active
    assert [rid for rid in touched if rid is not None] == seen  # nor after it was cleared
