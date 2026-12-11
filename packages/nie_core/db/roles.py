"""Create or update the least-privilege role the API and the worker connect as.

    python -m nie_core.db.roles

Runs as the owner (NIE_MIGRATION_DATABASE_URL, else NIE_DATABASE_URL), after the migrations.
Without NIE_APP_DB_PASSWORD there is no runtime role and the app connects as before.
Idempotent: every run resets the role's attributes and privileges to exactly what is below.
"""

from __future__ import annotations

import sys
from typing import TextIO

import psycopg
from psycopg import sql
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from nie_core.config import Settings, get_settings
from nie_core.db.session import make_engine

# Only what the application code really does. The ledger tables are read-only: they are
# written by the SECURITY DEFINER functions of migration 0008. DELETE is never granted on a
# table whose ON DELETE CASCADE would erase spend or egress records (referential actions
# run with the table owner's rights).
TABLE_GRANTS: dict[str, str] = {
    "novel_projects": "SELECT, INSERT, UPDATE",
    "novel_sources": "SELECT, INSERT",
    "source_revisions": "SELECT, INSERT",
    "source_chapters": "SELECT, INSERT",
    "source_notes": "SELECT, INSERT",
    "worker_heartbeats": "SELECT, INSERT, UPDATE",
    "writing_projects": "SELECT, INSERT, UPDATE",
    "writing_runs": "SELECT, INSERT, UPDATE",
    "chapter_plans": "SELECT, INSERT, UPDATE (purpose), DELETE",
    "scene_drafts": "SELECT, INSERT, UPDATE, DELETE",
    "chapters": "SELECT, INSERT, UPDATE (title, body, word_count, flags_json), DELETE",
    "canon_facts": "SELECT, INSERT, DELETE",
    "canon_threads": "SELECT, INSERT, UPDATE, DELETE",
    "decision_log": "SELECT, INSERT",
    "rights_grants": "SELECT, INSERT, UPDATE (revoked_at)",
    "egress_events": "SELECT, INSERT",
    "llm_usage": "SELECT",
    "model_invocations": "SELECT",
    "budget_account": "SELECT",
    # A recorded release is never rewritten; only the channel pointer moves.
    "harness_releases": "SELECT, INSERT",
    "release_channels": "SELECT, INSERT, UPDATE",
    "call_checkpoints": "SELECT, INSERT, DELETE",
    "chapter_revisions": "SELECT, INSERT",
    "canon_branches": "SELECT, INSERT, UPDATE (head_seq)",
    "canon_commits": "SELECT, INSERT",
    "drafts": "SELECT, INSERT, UPDATE (status, decided_at)",
    "findings": "SELECT, INSERT, UPDATE (status, reason)",
    "approvals": "SELECT, INSERT",
    "entities": "SELECT, INSERT",
    "entity_aliases": "SELECT, INSERT",
    "entity_merges": "SELECT, INSERT",
    "assertions": "SELECT, INSERT, UPDATE (retracted_commit_id)",
    "evidence_refs": "SELECT, INSERT",
    "planning_artifacts": "SELECT, INSERT",
    "evaluation_pairs": "SELECT, INSERT",
    "evaluation_ratings": "SELECT, INSERT",
}
_SEQUENCES = ("decision_log_id_seq", "egress_events_id_seq")
_FUNCTIONS = (
    "public.nie_budget_reserve(uuid, numeric, numeric, numeric, jsonb)",
    "public.nie_budget_settle(uuid, uuid, jsonb)",
)
_ATTRIBUTES = sql.SQL(
    "LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD {}"
)


class UnsafeRole(Exception):
    """The configured name belongs to an account that must not be turned into the app role."""


def _say(message: str, stream: TextIO) -> None:
    """A piped Windows console cannot encode Vietnamese: degrade the text, never fail."""
    encoding = stream.encoding or "utf-8"
    print(message.encode(encoding, "replace").decode(encoding), file=stream)


def _check_target(cur: psycopg.Cursor, user: str) -> bool:
    """Whether the role exists. Refuses the owner and any account with powers of its own."""
    cur.execute("SELECT current_user")
    if cur.fetchone() == (user,):
        raise UnsafeRole(f"NIE_APP_DB_USER '{user}' trùng với tài khoản chủ database.")
    # Temporary objects are not counted: the app role may create those.
    cur.execute(
        "SELECT r.rolsuper "
        "OR EXISTS (SELECT 1 FROM pg_auth_members m WHERE m.member = r.oid) "
        "OR EXISTS (SELECT 1 FROM pg_database d WHERE d.datdba = r.oid) "
        "OR EXISTS (SELECT 1 FROM pg_class c WHERE c.relowner = r.oid "
        "           AND c.relnamespace = 'public'::regnamespace) "
        "OR EXISTS (SELECT 1 FROM pg_proc p WHERE p.proowner = r.oid "
        "           AND p.pronamespace = 'public'::regnamespace) "
        "FROM pg_roles r WHERE r.rolname = %s",
        (user,),
    )
    row = cur.fetchone()
    if row is not None and row[0]:
        raise UnsafeRole(
            f"Role '{user}' đang là superuser, thành viên của role khác hoặc sở hữu đối tượng; "
            "chọn NIE_APP_DB_USER khác."
        )
    return row is not None


def _apply(cur: psycopg.Cursor, user: str, password: str, ceiling_usd: float) -> None:
    role = sql.Identifier(user)
    verb = sql.SQL("ALTER ROLE" if _check_target(cur, user) else "CREATE ROLE")
    # Only the SCRAM verifier is sent, so the password never reaches the server's logs.
    verifier = cur.connection.pgconn.encrypt_password(
        password.encode(), user.encode(), b"scram-sha-256"
    ).decode()
    cur.execute(
        sql.SQL("{} {} WITH {}").format(verb, role, _ATTRIBUTES.format(sql.Literal(verifier)))
    )

    cur.execute("SELECT current_database()")
    database = sql.Identifier(cur.fetchone()[0])  # type: ignore[index]
    cur.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(database, role))
    # PostgreSQL 15+ already denies this; databases upgraded from older versions may not.
    cur.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
    for target in ("TABLES", "SEQUENCES", "FUNCTIONS"):
        cur.execute(sql.SQL(f"REVOKE ALL ON ALL {target} IN SCHEMA public FROM {{}}").format(role))
    cur.execute(sql.SQL("REVOKE ALL ON SCHEMA public FROM {}").format(role))

    cur.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(role))
    for table, privileges in TABLE_GRANTS.items():
        cur.execute(sql.SQL(f"GRANT {privileges} ON public.{table} TO {{}}").format(role))
    for sequence in _SEQUENCES:
        cur.execute(sql.SQL(f"GRANT USAGE ON SEQUENCE public.{sequence} TO {{}}").format(role))
    for function in _FUNCTIONS:
        cur.execute(sql.SQL(f"GRANT EXECUTE ON FUNCTION {function} TO {{}}").format(role))

    cur.execute(
        "INSERT INTO public.budget_account (id, ceiling_usd) VALUES (1, %s) "
        "ON CONFLICT (id) DO UPDATE SET ceiling_usd = EXCLUDED.ceiling_usd",
        (str(ceiling_usd),),
    )


def main(argv: list[str] | None = None, *, settings: Settings | None = None) -> int:
    settings = settings or get_settings()
    user = settings.app_db_user
    password = settings.app_db_password
    engine = make_engine(settings.owner_database_url)
    try:
        if password is None:
            _say(
                "Chưa đặt NIE_APP_DB_PASSWORD: không tạo role runtime, giữ kết nối như cũ.",
                sys.stdout,
            )
            # A ceiling stored while the role was on would keep overriding the setting.
            try:
                with engine.begin() as conn:
                    conn.execute(text("UPDATE public.budget_account SET ceiling_usd = NULL"))
            except SQLAlchemyError as exc:
                _say(f"Không xoá được trần đã lưu ({type(exc).__name__}).", sys.stderr)
            return 0
        with engine.begin() as conn:
            raw = conn.connection.driver_connection
            assert raw is not None  # a connection that has just begun always has one
            with raw.cursor() as cur:
                _apply(cur, user, password.get_secret_value(), settings.llm_budget_usd)
    except UnsafeRole as exc:
        _say(str(exc), sys.stderr)
        return 1
    finally:
        engine.dispose()
    _say(
        f"Đã cấu hình role runtime '{user}', trần tổng {settings.llm_budget_usd:.2f} USD "
        "(NIE_LLM_BUDGET_USD).",
        sys.stdout,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
