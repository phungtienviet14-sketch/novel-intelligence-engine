"""The least-privilege runtime role and the budget functions it has to go through.

A throwaway role (name ending ``_test``) is created in its own scratch database and dropped
afterwards; the app code is then run with an engine connected as that role.
"""

from __future__ import annotations

import io
import json
import secrets
import sys
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal

import httpx
import psycopg
import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import DBAPIError

from nie_api.main import create_app
from nie_core.config import Settings
from nie_core.db import roles
from nie_core.db.base import Base
from nie_core.db.models import (
    EgressEvent,
    ModelInvocation,
    SourceNote,
    WritingProject,
    WritingRun,
)
from nie_core.db.session import make_engine, make_session_factory
from nie_core.llm.budget import BudgetedLlm
from nie_core.llm.mock import MockLlm
from nie_core.llm.openai_compat import OpenAICompatClient
from nie_core.llm.rights import RightsDenied
from nie_core.llm.types import BudgetExceeded
from nie_core.services import rights
from nie_core.source.importer import create_continuation, import_epub
from nie_core.writing import store
from nie_core.writing.runner import claim_run, execute_run
from nie_worker.main import beat, touch_runs
from tests.conftest import alembic_config, recreate_database, scratch_url
from tests.integration.test_source import book
from tests.integration.test_writing_engine import counting_check, llm_settings, make_project

BASE = "/api/v1/writing"
MSG = [{"role": "user", "content": "x" * 200}]
PROTECTED = {
    "llm_usage",
    "model_invocations",
    "budget_account",
    "egress_events",
    "rights_grants",
}


@dataclass
class AppDb:
    # repr=False: a failing test prints its fixtures, and these carry passwords.
    owner_url: str = field(repr=False)
    app_url: str = field(repr=False)
    owner: Engine = field(repr=False)
    app: Engine = field(repr=False)
    role: str
    password: str = field(repr=False)

    def settings(self, **kw) -> Settings:
        values = {
            "database_url": self.owner_url,
            "migration_database_url": None,
            "app_db_user": self.role,
            "app_db_password": self.password,
            "llm_budget_usd": 5.0,
            "env": "test",
            "log_level": "WARNING",
        }
        return Settings(_env_file=None, **(values | kw))

    def bootstrap(self, **kw) -> int:
        return roles.main([], settings=self.settings(**kw))


def _drop_role(owner: Engine, role: str) -> None:
    assert role.endswith("_test")
    with owner.begin() as conn:
        if conn.scalar(text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": role}):
            conn.execute(text(f'DROP OWNED BY "{role}"'))
            conn.execute(text(f'DROP ROLE "{role}"'))


def _url_as(url: str, user: str, password: str) -> str:
    return make_url(url).set(username=user, password=password).render_as_string(hide_password=False)


@pytest.fixture(scope="module")
def appdb() -> Iterator[AppDb]:
    owner_url = scratch_url("roles")
    recreate_database(owner_url)
    command.upgrade(alembic_config(owner_url), "head")
    role, password = f"nie_app_{uuid.uuid4().hex[:8]}_test", secrets.token_hex(16)
    app_url = _url_as(owner_url, role, password)
    owner, app = make_engine(owner_url), make_engine(app_url)
    db = AppDb(owner_url, app_url, owner, app, role, password)
    try:
        assert db.bootstrap() == 0
        yield db
    finally:
        app.dispose()
        _drop_role(owner, role)
        owner.dispose()


@pytest.fixture(autouse=True)
def _clean(appdb: AppDb) -> Iterator[None]:
    yield
    tables = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
    with appdb.owner.begin() as conn:
        conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    assert appdb.bootstrap() == 0  # the truncate also removed the stored ceiling


def run_sql(engine: Engine, sql: str, **params):
    with engine.begin() as conn:
        result = conn.execute(text(sql), params)
        return result.all() if result.returns_rows else []


def assert_refused(engine: Engine, sql: str, sqlstate: str = "42501", **params) -> None:
    with pytest.raises(DBAPIError) as info:
        run_sql(engine, sql, **params)
    orig = info.value.orig
    assert isinstance(orig, psycopg.Error)
    assert orig.sqlstate == sqlstate, str(orig)


def reserve(engine: Engine, pid: uuid.UUID, worst: str, *, cap: str = "100", ceiling: str = "100"):
    call = {
        "call_id": str(uuid.uuid4()),
        "attempt_no": 1,
        "role": "writer",
        "provider": "mock",
        "model": "m",
        "purpose": "x",
    }
    with engine.begin() as conn:
        return conn.execute(
            text("SELECT * FROM public.nie_budget_reserve(:p, :w, :c, :t, CAST(:call AS jsonb))"),
            {
                "p": pid,
                "w": Decimal(worst),
                "c": Decimal(cap),
                "t": Decimal(ceiling),
                "call": json.dumps(call),
            },
        ).one()


def settle(
    engine: Engine,
    rid: uuid.UUID,
    pid: uuid.UUID,
    usd: str = "0.5",
    tokens: int = 1,
    status: str = "OK",
):
    result = {"status": status, "cost_usd": usd, "tokens_in": tokens, "tokens_out": 1}
    run_sql(
        engine,
        "SELECT public.nie_budget_settle(:r, :p, CAST(:result AS jsonb))",
        r=rid,
        p=pid,
        result=json.dumps(result),
    )


def release(engine: Engine, rid: uuid.UUID, pid: uuid.UUID) -> None:
    settle(engine, rid, pid, "0", status="ERROR")


def ledger(engine: Engine) -> list[tuple[str, Decimal | None]]:
    with make_session_factory(engine)() as s:
        query = select(ModelInvocation.status, ModelInvocation.cost_usd)
        rows = s.execute(query.order_by(ModelInvocation.created_at))
        return [(status, cost) for status, cost in rows]


def count(engine: Engine, model) -> int:
    with make_session_factory(engine)() as s:
        return s.scalars(select(func.count()).select_from(model)).one()


# ---- what the role may not do --------------------------------------------------------
def test_role_has_no_special_attributes(appdb):
    row = run_sql(
        appdb.owner,
        "SELECT rolsuper, rolcreatedb, rolcreaterole, rolbypassrls, rolreplication, rolcanlogin "
        "FROM pg_roles WHERE rolname = :r",
        r=appdb.role,
    )[0]
    assert tuple(row) == (False, False, False, False, False, True)
    assert run_sql(appdb.app, "SELECT current_user")[0][0] == appdb.role


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO llm_usage (project_id, role, model, tokens_in, tokens_out, usd) "
        "VALUES (gen_random_uuid(), 'writer', 'm', 1, 1, 0)",
        "UPDATE llm_usage SET usd = 0",
        "DELETE FROM llm_usage",
        "TRUNCATE llm_usage",
        "INSERT INTO model_invocations (project_id, call_id, attempt_no, role, provider, "
        "model_requested, reserved_usd, status) VALUES (gen_random_uuid(), gen_random_uuid(), "
        "1, 'writer', 'mock', 'm', 0, 'RESERVED')",
        "UPDATE model_invocations SET cost_usd = 0",
        "DELETE FROM model_invocations",
        "INSERT INTO budget_account (id) VALUES (2)",
        "UPDATE budget_account SET ceiling_usd = 1000",
        "DELETE FROM budget_account",
        "UPDATE egress_events SET decision = 'ALLOW'",
        "DELETE FROM egress_events",
        "DELETE FROM rights_grants",
        "DELETE FROM writing_projects",
        "DELETE FROM novel_projects",
        "DELETE FROM source_revisions",
        "DELETE FROM writing_runs",
        "TRUNCATE writing_projects CASCADE",
        "CREATE TABLE public.sneaky (id int)",
        "CREATE FUNCTION public.sneaky() RETURNS int LANGUAGE sql AS 'SELECT 1'",
        "ALTER TABLE llm_usage DISABLE TRIGGER ALL",
        "DROP FUNCTION public.nie_budget_settle(uuid, uuid, jsonb)",
        "SELECT * FROM alembic_version",
    ],
)
def test_direct_writes_and_schema_changes_are_refused(appdb, sql):
    assert_refused(appdb.app, sql)


def test_a_project_cannot_be_deleted_to_erase_its_spend(appdb):
    pid = make_project(appdb.owner)
    settle(appdb.app, reserve(appdb.app, pid, "1").reservation_id, pid)
    assert_refused(appdb.app, "DELETE FROM writing_projects WHERE id = :p", p=pid)
    assert count(appdb.owner, ModelInvocation) == 1


def test_no_deletable_table_cascades_into_a_protected_one(appdb):
    cascades = run_sql(
        appdb.owner,
        "SELECT confrelid::regclass::text, conrelid::regclass::text FROM pg_constraint "
        "WHERE contype = 'f' AND confdeltype <> 'a' AND confdeltype <> 'r'",
    )
    deletable = [
        t.name
        for t in Base.metadata.sorted_tables
        if run_sql(
            appdb.owner, "SELECT has_table_privilege(:r, :t, 'DELETE')", r=appdb.role, t=t.name
        )[0][0]
    ]
    assert deletable  # chapter rejection needs it
    for start in deletable:
        reached, todo = {start}, [start]
        while todo:
            parent = todo.pop()
            for source, child in cascades:
                if source == parent and child not in reached:
                    reached.add(child)
                    todo.append(child)
        assert not reached & PROTECTED, start


def test_every_table_has_an_explicit_grant_decision():
    assert set(roles.TABLE_GRANTS) == {t.name for t in Base.metadata.sorted_tables}


def test_only_revoked_at_of_a_grant_can_change(appdb):
    pid = make_project(appdb.app)
    with make_session_factory(appdb.app)() as s:
        rights.grant(
            s,
            pid,
            basis="OWN_WORK",
            providers=["x"],
            attestation="Tôi là tác giả của truyện",
            created_by="t",
        )
    for column in (
        "basis = 'LICENSE'",
        "allowed_providers = '[\"evil\"]'",
        "permitted_ops = '[]'",
        "attestation_text = 'x'",
        "expires_at = NULL",
        "project_id = gen_random_uuid()",
    ):
        assert_refused(appdb.app, f"UPDATE rights_grants SET {column}")
    with make_session_factory(appdb.app)() as s:
        assert rights.revoke(s, pid) == 1


# ---- the functions -------------------------------------------------------------------
def test_functions_are_definer_pinned_and_closed_to_public(appdb):
    rows = run_sql(
        appdb.owner,
        "SELECT p.proname, p.prosecdef, p.proconfig, "
        "has_function_privilege('public', p.oid, 'EXECUTE') "
        "FROM pg_proc p WHERE p.proname LIKE 'nie\\_budget\\_%' ORDER BY 1",
    )
    assert [r[0] for r in rows] == [
        "nie_budget_reserve",
        "nie_budget_settle",
    ]
    for _name, definer, config, public in rows:
        assert definer and not public
        assert config == ["search_path=pg_catalog, pg_temp"]


def test_temp_objects_cannot_shadow_the_ledger(appdb):
    pid = make_project(appdb.owner)
    with appdb.app.connect() as conn:
        conn.execute(text("CREATE TEMP TABLE model_invocations (LIKE public.model_invocations)"))
        conn.execute(
            text("SELECT * FROM public.nie_budget_reserve(:p, 1, 100, 100, CAST(:call AS jsonb))"),
            {
                "p": pid,
                "call": json.dumps(
                    {
                        "call_id": str(uuid.uuid4()),
                        "attempt_no": 1,
                        "role": "w",
                        "provider": "mock",
                        "model": "m",
                    }
                ),
            },
        )
        conn.commit()
        conn.invalidate()  # the temp table must not survive in the pool
    assert ledger(appdb.owner) == [("RESERVED", None)]


def test_the_stored_ceiling_cannot_be_raised_by_the_caller(appdb):
    pid = make_project(appdb.owner)
    denied = reserve(appdb.app, pid, "6", ceiling="1000")
    assert (denied.exceeded, denied.limit_usd, denied.reservation_id) == ("total", 5, None)
    lower = reserve(appdb.app, pid, "2", ceiling="1")  # the smaller of the two wins
    assert (lower.exceeded, lower.limit_usd) == ("total", 1)
    assert ledger(appdb.owner) == []
    run_sql(appdb.owner, "UPDATE budget_account SET ceiling_usd = NULL")
    assert reserve(appdb.app, pid, "6", ceiling="1000").exceeded is None


def test_the_story_cap_counts_spend_and_holds(appdb):
    pid = make_project(appdb.owner)
    settle(appdb.app, reserve(appdb.app, pid, "0.6", cap="1").reservation_id, pid, "0.5")
    assert reserve(appdb.app, pid, "0.2", cap="1").exceeded is None
    denied = reserve(appdb.app, pid, "0.4", cap="1")
    assert (denied.exceeded, denied.used_usd, denied.limit_usd) == ("project", Decimal("0.7"), 1)


@pytest.mark.parametrize("amount", ["-1", "NaN"])
def test_bad_amounts_are_rejected(appdb, amount):
    pid = make_project(appdb.owner)
    rid = reserve(appdb.app, pid, "1").reservation_id
    with pytest.raises(DBAPIError):
        reserve(appdb.app, pid, amount)
    with pytest.raises(DBAPIError):
        settle(appdb.app, rid, pid, amount)
    with pytest.raises(DBAPIError):
        settle(appdb.app, rid, pid, "0", tokens=-1)
    assert ledger(appdb.owner) == [("RESERVED", None)]


def test_another_projects_hold_cannot_be_settled_or_released(appdb):
    mine, other = make_project(appdb.owner), make_project(appdb.owner)
    rid = reserve(appdb.app, mine, "1").reservation_id
    for attempt in (settle, release):
        with pytest.raises(DBAPIError):
            attempt(appdb.app, rid, other)
    assert ledger(appdb.owner) == [("RESERVED", None)]
    release(appdb.app, rid, mine)
    assert ledger(appdb.owner) == [("ERROR", 0)]


def test_an_attempt_is_settled_only_once(appdb):
    pid = make_project(appdb.owner)
    rid = reserve(appdb.app, pid, "1").reservation_id
    settle(appdb.app, rid, pid, "0.25")
    with pytest.raises(DBAPIError):
        release(appdb.app, rid, pid)  # a billed attempt cannot be rewritten as free
    assert ledger(appdb.owner) == [("OK", Decimal("0.25"))]


def test_an_abandoned_hold_counts_as_spent_until_the_late_answer_arrives(appdb):
    pid = make_project(appdb.owner)
    old = reserve(appdb.app, pid, "1").reservation_id
    run_sql(appdb.owner, "UPDATE model_invocations SET created_at = now() - interval '2 hours'")
    reserve(appdb.app, pid, "1")
    assert ledger(appdb.owner) == [("OUTCOME_UNKNOWN", 1), ("RESERVED", None)]
    settle(appdb.app, old, pid, "0.25")
    assert ledger(appdb.owner) == [("OK", Decimal("0.25")), ("RESERVED", None)]


def test_budget_messages_name_the_effective_ceiling(appdb):
    pid = make_project(appdb.owner, budget=100)
    settings = llm_settings(appdb.app_url).model_copy(
        update={"llm_provider": "openai_compat", "llm_budget_usd": 1000.0}
    )
    client = MockLlm()
    llm = BudgetedLlm(client, make_session_factory(appdb.app), settings, pid, budget_usd=100)
    run_sql(appdb.owner, "UPDATE budget_account SET ceiling_usd = 0.001")
    with pytest.raises(BudgetExceeded, match=r"Ngân sách tổng 0\.00 USD"):
        llm.complete(role="writer", messages=MSG, max_tokens=4000)
    assert client.calls == []


# ---- the bootstrap -------------------------------------------------------------------
def test_bootstrap_is_idempotent_and_removes_extra_privileges(appdb, capsys):
    run_sql(appdb.owner, f'GRANT DELETE, UPDATE ON llm_usage TO "{appdb.role}"')
    run_sql(appdb.owner, f'GRANT UPDATE (basis) ON rights_grants TO "{appdb.role}"')
    assert appdb.bootstrap() == 0 and appdb.bootstrap() == 0
    assert_refused(appdb.app, "DELETE FROM llm_usage")
    assert_refused(appdb.app, "UPDATE rights_grants SET basis = 'LICENSE'")
    output = capsys.readouterr()
    assert appdb.role in output.out and appdb.password not in output.out + output.err


def test_bootstrap_updates_the_password_and_the_ceiling(appdb):
    changed = secrets.token_hex(16)
    assert appdb.bootstrap(app_db_password=changed, llm_budget_usd=2.5) == 0
    engine = make_engine(_url_as(appdb.owner_url, appdb.role, changed))
    try:
        assert run_sql(engine, "SELECT ceiling_usd FROM budget_account")[0][0] == Decimal("2.5")
    finally:
        engine.dispose()
    assert appdb.bootstrap() == 0


def test_without_a_password_nothing_is_created(appdb, capsys):
    absent = f"nie_none_{uuid.uuid4().hex[:8]}_test"
    assert appdb.bootstrap(app_db_user=absent, app_db_password=None) == 0
    assert "NIE_APP_DB_PASSWORD" in capsys.readouterr().out
    assert not run_sql(appdb.owner, "SELECT 1 FROM pg_roles WHERE rolname = :r", r=absent)
    # Turned off again: a ceiling left behind would silently override NIE_LLM_BUDGET_USD.
    assert run_sql(appdb.owner, "SELECT ceiling_usd FROM budget_account")[0][0] is None


def test_without_a_password_an_unmigrated_database_is_not_an_error(appdb):
    url = scratch_url("roles_empty")
    recreate_database(url)
    assert appdb.bootstrap(database_url=url, app_db_password=None) == 0


@pytest.mark.parametrize("password_set", [True, False])
def test_a_console_without_vietnamese_does_not_fail_the_bootstrap(appdb, monkeypatch, password_set):
    """A piped Windows console is cp1252; the exit code must not depend on the message."""
    console = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", console)
    assert appdb.bootstrap(**({} if password_set else {"app_db_password": None})) == 0


def test_the_owner_account_is_never_turned_into_the_app_role(appdb, capsys):
    owner_user = make_url(appdb.owner_url).username
    assert appdb.bootstrap(app_db_user=owner_user) == 1
    assert owner_user in capsys.readouterr().err
    assert run_sql(appdb.owner, "SELECT current_user")[0][0] == owner_user  # password unchanged


def test_a_role_with_memberships_is_refused(appdb):
    run_sql(appdb.owner, f'GRANT pg_write_all_data TO "{appdb.role}"')
    try:
        assert appdb.bootstrap() == 1
    finally:
        run_sql(appdb.owner, f'REVOKE pg_write_all_data FROM "{appdb.role}"')


# ---- the app works as that role -------------------------------------------------------
def _execute(appdb: AppDb, client: MockLlm | None = None) -> None:
    sf = make_session_factory(appdb.app)
    run_id = claim_run(sf, "role-worker", 120)
    assert run_id is not None
    execute_run(
        run_id,
        session_factory=sf,
        settings=llm_settings(appdb.app_url),
        client=client or MockLlm(),
        sleep=lambda _s: None,
    )


def test_api_flow_and_mock_chapter_run(appdb):
    settings = llm_settings(appdb.app_url)
    with TestClient(create_app(settings, appdb.app)) as client:
        assert client.get("/api/v1/health").json()["checks"]["database"]["status"] == "ok"
        analysis = client.post("/api/v1/projects", json={"title": "Phân tích"})
        assert analysis.status_code == 201
        url = f"/api/v1/projects/{analysis.json()['id']}"
        assert client.patch(url, json={"title": "Đổi tên"}).status_code == 200
        assert client.get("/api/v1/projects").json()["total"] == 1

        pid = client.post(f"{BASE}/projects", json={"title": "Truyện"}).json()["id"]
        root = f"{BASE}/projects/{pid}"
        assert client.post(f"{root}/runs", json={"chapters": 2}).status_code == 201
        _execute(appdb)
        overview = client.get(root).json()
        assert overview["run"]["status"] == "succeeded" and overview["chapters_written"] == 2
        assert client.get(f"{root}/usage").json()["total_usd"] > 0
        assert client.get(f"{root}/chapters/1").status_code == 200
        assert client.get(f"{root}/decisions").json()
        assert client.get(f"{root}/bible").json()["bible_md"]
        assert client.delete(f"{root}/chapters/2").status_code == 204

        # A held chapter, the owner's two answers, and cancelling a queued run.
        assert client.post(f"{root}/runs", json={"chapters": 2}).status_code == 201
        _execute(appdb, MockLlm(counting_check(bad_checks=99)))
        held = client.post(f"{root}/runs/held", json={"action": "rewrite"})
        assert held.status_code == 200
        _execute(appdb, MockLlm(counting_check(bad_checks=99)))
        assert client.post(f"{root}/runs/held", json={"action": "accept"}).status_code == 200
        assert client.post(f"{root}/runs/cancel").status_code == 200
        assert client.get(root).json()["chapters_written"] == 2
        assert client.get(f"{root}/chapters/1/trace").json()
    assert "RESERVED" not in {status for status, _ in ledger(appdb.owner)}


def test_canon_threads_close_and_reopen(appdb):
    pid = make_project(appdb.app)
    sf = make_session_factory(appdb.app)
    for number, opened, closed in ((1, ["bí mật của lão nhân"], []), (2, [], ["lão nhân"])):
        with sf() as s:
            assert store.commit_chapter(
                s,
                project_id=pid,
                number=number,
                title="T",
                body="a b c",
                summary="s",
                facts=[f"f{number}"],
                threads_opened=opened,
                threads_closed=closed,
                flags={},
            )
    with sf() as s:
        store.save_scene_draft(s, pid, 3, 0, "một")
        store.save_scene_draft(s, pid, 3, 0, "hai")  # the upsert needs UPDATE
        s.commit()
    for number in (2, 1):
        with sf() as s:
            store.reject_chapter(s, pid, number)
            s.commit()


def test_import_and_continue_a_book(appdb, tmp_path):
    settings = llm_settings(appdb.app_url, data_root=tmp_path / "data")
    with make_session_factory(appdb.app)() as s:
        revision, _ = import_epub(s, settings, book(tmp_path / "a.epub", 12))
        project = create_continuation(s, revision, "Viết tiếp", dry_run=True)
        s.add(WritingRun(project_id=project.id, target_chapters=project.first_chapter))
        s.commit()
        pid = project.id
    _execute(appdb)
    with make_session_factory(appdb.app)() as s:
        assert s.get(WritingProject, pid).bible_md
        assert s.scalar(select(func.count()).select_from(SourceNote)) > 0
        assert s.scalar(select(WritingRun.status)) == "succeeded"


def test_rights_gate_and_egress_log(appdb):
    pid = make_project(appdb.app)
    sf = make_session_factory(appdb.app)
    ok = {
        "choices": [{"message": {"content": "ok"}}],
        "usage": {"prompt_tokens": 3, "completion_tokens": 1},
    }
    client = OpenAICompatClient(
        "https://api.example.test/v1",
        "k",
        http=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=ok))),
        sleep=lambda _: None,
    )
    llm = BudgetedLlm(client, sf, llm_settings(appdb.app_url), pid, budget_usd=5.0)
    with pytest.raises(RightsDenied):
        llm.complete(role="writer", messages=MSG)
    with sf() as s:
        rights.grant(
            s,
            pid,
            basis="OWN_WORK",
            providers=["api.example.test"],
            attestation="Tôi là tác giả của truyện",
            created_by="t",
        )
    assert llm.complete(role="writer", messages=MSG) == "ok"
    assert count(appdb.app, EgressEvent) == 2
    refused, sent = ledger(appdb.app)
    assert refused == ("ERROR", 0) and sent[0] == "OK" and sent[1] > 0


def test_rights_endpoints(appdb):
    pid = make_project(appdb.app)
    url = f"{BASE}/projects/{pid}/rights"
    body = {
        "basis": "LICENSE",
        "providers": ["api.example.test"],
        "attestation": "Có giấy phép",
        "evidence_ref": "hop-dong.pdf",
    }
    with TestClient(create_app(llm_settings(appdb.app_url), appdb.app)) as client:
        assert client.post(url, json=body | {"expires_days": 1}).status_code == 201
        assert client.get(url).json()[0]["active"]
        assert client.delete(url).json() == {"revoked": 1}
        assert not client.get(url).json()[0]["active"]


def test_worker_heartbeat(appdb):
    started = datetime.now(UTC)
    beat(appdb.app, "w1", started, {"k": 1})
    beat(appdb.app, "w1", started, {"k": 2}, task_done=True)
    assert touch_runs(appdb.app, "w1", uuid.uuid4()) == 0
