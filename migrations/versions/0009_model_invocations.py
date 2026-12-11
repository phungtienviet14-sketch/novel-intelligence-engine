"""one ledger row per attempt of a model call

``model_invocations`` replaces ``budget_reservations`` and takes over from ``llm_usage``: the
row is written as RESERVED (the hold) before the request is sent and settled once with what it
cost. ``llm_usage`` is copied across and then no longer written.

Revision ID: 0009
Revises: 0008
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import context, op
from sqlalchemy.dialects import postgresql

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

_TABLE = "model_invocations"
_RESERVE = "public.nie_budget_reserve(uuid, numeric, numeric, numeric, jsonb)"
_SETTLE = "public.nie_budget_settle(uuid, uuid, jsonb)"
_OLD_FUNCTIONS = (
    "public.nie_budget_release(uuid, uuid)",
    "public.nie_budget_settle(uuid, uuid, text, text, text, integer, integer, numeric)",
    "public.nie_budget_reserve(uuid, numeric, numeric, numeric)",
)
_DEFINER = "LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp"

_CREATE_RESERVE = f"""
CREATE FUNCTION public.nie_budget_reserve(
    p_project_id uuid, p_worst_case numeric, p_story_cap numeric, p_ceiling numeric,
    p_call jsonb,
    OUT reservation_id uuid, OUT exceeded text, OUT used_usd numeric, OUT limit_usd numeric
) {_DEFINER} AS $$
DECLARE
    v_ceiling numeric;
BEGIN
    IF p_worst_case IS NULL OR p_story_cap IS NULL OR p_ceiling IS NULL
       OR p_worst_case < 0 OR 'NaN' IN (p_worst_case, p_story_cap, p_ceiling) THEN
        RAISE EXCEPTION 'invalid budget amount' USING ERRCODE = 'invalid_parameter_value';
    END IF;

    -- The account row is the mutex: make sure it exists, then lock it for this transaction.
    INSERT INTO public.budget_account (id) VALUES (1) ON CONFLICT (id) DO NOTHING;
    -- LEAST ignores NULL: without a stored ceiling the caller's value applies.
    SELECT LEAST(a.ceiling_usd, p_ceiling) INTO v_ceiling
      FROM public.budget_account a WHERE a.id = 1 FOR UPDATE;

    -- A hold older than any call could last belongs to a crashed caller. Its request may
    -- have been sent, so it counts as spent.
    UPDATE public.model_invocations m
       SET status = 'OUTCOME_UNKNOWN', cost_usd = m.reserved_usd, settled_at = now(),
           error_detail = 'abandoned'
     WHERE m.status = 'RESERVED' AND m.created_at <= now() - interval '3600 seconds';

    -- cost_usd is NULL exactly while a row is RESERVED, so one sum covers spend and holds.
    SELECT COALESCE(sum(COALESCE(m.cost_usd, m.reserved_usd)), 0) INTO used_usd
      FROM public.model_invocations m WHERE m.project_id = p_project_id;
    IF used_usd + p_worst_case > p_story_cap THEN
        exceeded := 'project';
        limit_usd := p_story_cap;
        RETURN;
    END IF;

    SELECT COALESCE(sum(COALESCE(m.cost_usd, m.reserved_usd)), 0) INTO used_usd
      FROM public.model_invocations m;
    IF used_usd + p_worst_case > v_ceiling THEN
        exceeded := 'total';
        limit_usd := v_ceiling;
        RETURN;
    END IF;

    INSERT INTO public.model_invocations (
        project_id, run_id, chapter_number, call_id, attempt_no, role, provider,
        model_requested, purpose, params_json, request_sha256, release_id, reserved_usd, status)
    VALUES (
        p_project_id, (p_call->>'run_id')::uuid, (p_call->>'chapter_number')::integer,
        (p_call->>'call_id')::uuid, (p_call->>'attempt_no')::integer,
        left(p_call->>'role', 16), left(p_call->>'provider', 40), left(p_call->>'model', 80),
        left(COALESCE(p_call->>'purpose', ''), 40), COALESCE(p_call->'params', '{{}}'::jsonb),
        p_call->>'request_sha256', p_call->>'release_id', p_worst_case, 'RESERVED')
    RETURNING id INTO reservation_id;
END
$$
"""

_CREATE_SETTLE = f"""
CREATE FUNCTION public.nie_budget_settle(p_id uuid, p_project_id uuid, p_result jsonb)
RETURNS void {_DEFINER} AS $$
DECLARE
    v_status text := p_result->>'status';
    v_cost numeric := (p_result->>'cost_usd')::numeric;
BEGIN
    IF v_status IS NULL OR v_status NOT IN ('OK', 'ERROR', 'OUTCOME_UNKNOWN')
       OR v_cost IS NULL OR v_cost = 'NaN' OR v_cost < 0
       OR COALESCE((p_result->>'tokens_in')::integer, 0) < 0
       OR COALESCE((p_result->>'tokens_out')::integer, 0) < 0 THEN
        RAISE EXCEPTION 'invalid usage amount' USING ERRCODE = 'invalid_parameter_value';
    END IF;

    -- Settled once. The exception is a hold already written off as abandoned: the answer
    -- arrived late, and its real cost replaces the guess.
    UPDATE public.model_invocations m SET
        status = v_status,
        cost_usd = v_cost,
        tokens_in = (p_result->>'tokens_in')::integer,
        tokens_in_cached = (p_result->>'tokens_in_cached')::integer,
        tokens_out = (p_result->>'tokens_out')::integer,
        usage_estimated = COALESCE((p_result->>'usage_estimated')::boolean, false),
        finish_reason = left(p_result->>'finish_reason', 40),
        error_detail = left(p_result->>'error_detail', 120),
        latency_ms = (p_result->>'latency_ms')::integer,
        model_returned = left(p_result->>'model_returned', 80),
        provider_request_id = left(p_result->>'provider_request_id', 120),
        system_fingerprint = left(p_result->>'system_fingerprint', 120),
        response_sha256 = p_result->>'response_sha256',
        egress_event_id = (p_result->>'egress_event_id')::bigint,
        settled_at = now()
     WHERE m.id = p_id AND m.project_id = p_project_id
       AND (m.status = 'RESERVED'
            OR (m.status = 'OUTCOME_UNKNOWN' AND m.error_detail = 'abandoned'));
    -- A missing row means its story was deleted; anything else is not this caller's to change.
    IF NOT FOUND AND EXISTS (SELECT 1 FROM public.model_invocations m WHERE m.id = p_id) THEN
        RAISE EXCEPTION 'invocation cannot be settled' USING ERRCODE = 'insufficient_privilege';
    END IF;
END
$$
"""

# Backfilled rows get an id derived from the llm_usage row, so downgrade can tell them apart.
_LEGACY_ID = "md5('llm_usage:' || u.id)::uuid"


def upgrade() -> None:
    op.create_table(
        _TABLE,
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid()),
        sa.Column("chapter_number", sa.Integer()),
        sa.Column("call_id", sa.Uuid(), nullable=False),
        sa.Column("attempt_no", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("provider", sa.String(40), nullable=False),
        sa.Column("model_requested", sa.String(80), nullable=False),
        sa.Column("model_returned", sa.String(80)),
        sa.Column("purpose", sa.String(40), server_default="", nullable=False),
        sa.Column(
            "params_json",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("tokens_in", sa.Integer()),
        sa.Column("tokens_in_cached", sa.Integer()),
        sa.Column("tokens_out", sa.Integer()),
        sa.Column("usage_estimated", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("reserved_usd", sa.Numeric(12, 6), nullable=False),
        sa.Column("cost_usd", sa.Numeric(12, 6)),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("finish_reason", sa.String(40)),
        sa.Column("error_detail", sa.String(120)),
        sa.Column("latency_ms", sa.Integer()),
        sa.Column("provider_request_id", sa.String(120)),
        sa.Column("system_fingerprint", sa.String(120)),
        sa.Column("request_sha256", sa.String(64)),
        sa.Column("response_sha256", sa.String(64)),
        sa.Column("egress_event_id", sa.BigInteger()),
        sa.Column("release_id", sa.String(64)),  # foreign key added with the table, in 0011
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("settled_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["writing_projects.id"],
            name=op.f("fk_model_invocations_project_id_writing_projects"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["writing_runs.id"],
            name=op.f("fk_model_invocations_run_id_writing_runs"),
            ondelete="SET NULL",
        ),
        sa.CheckConstraint(
            "status IN ('RESERVED', 'OK', 'ERROR', 'OUTCOME_UNKNOWN')", name="status_valid"
        ),
        sa.CheckConstraint("(status = 'RESERVED') = (cost_usd IS NULL)", name="cost_when_settled"),
        sa.CheckConstraint(
            "reserved_usd >= 0 AND (cost_usd IS NULL OR cost_usd >= 0)", name="amounts_positive"
        ),
    )
    op.create_index(
        "ix_model_invocations_project_id_chapter", _TABLE, ["project_id", "chapter_number"]
    )
    op.create_index(
        "ix_model_invocations_reserved",
        _TABLE,
        ["created_at"],
        postgresql_where=sa.text("status = 'RESERVED'"),
    )

    op.execute(f"""
        INSERT INTO model_invocations (
            id, project_id, call_id, attempt_no, role, provider, model_requested, purpose,
            tokens_in, tokens_out, reserved_usd, cost_usd, status, created_at, settled_at)
        SELECT {_LEGACY_ID}, u.project_id, {_LEGACY_ID}, 1, u.role,
               CASE WHEN u.model LIKE 'mock%' OR u.model LIKE 'dry-run:%' THEN 'mock'
                    ELSE 'legacy' END,
               u.model, u.purpose, u.tokens_in, u.tokens_out, u.usd, u.usd, 'OK',
               u.created_at, u.created_at
          FROM llm_usage u
    """)
    # The app is stopped during an upgrade, so any hold left over is from a crashed call.
    op.execute("""
        INSERT INTO model_invocations (
            id, project_id, call_id, attempt_no, role, provider, model_requested,
            reserved_usd, cost_usd, status, error_detail, created_at, settled_at)
        SELECT h.id, h.project_id, h.id, 1, 'unknown', 'legacy', 'unknown',
               h.reserved_usd, h.reserved_usd, 'OUTCOME_UNKNOWN', 'abandoned', h.created_at, now()
          FROM budget_reservations h
    """)

    for function in _OLD_FUNCTIONS:
        op.execute(f"DROP FUNCTION {function}")
    op.drop_table("budget_reservations")
    for create in (_CREATE_RESERVE, _CREATE_SETTLE):
        op.execute(create)
    for function in (_RESERVE, _SETTLE):
        op.execute(f"REVOKE ALL ON FUNCTION {function} FROM PUBLIC")


def downgrade() -> None:
    for function in (_SETTLE, _RESERVE):
        op.execute(f"DROP FUNCTION {function}")
    op.create_table(
        "budget_reservations",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("reserved_usd", sa.Numeric(12, 6), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["writing_projects.id"],
            name=op.f("fk_budget_reservations_project_id_writing_projects"),
            ondelete="CASCADE",
        ),
    )
    op.create_index("ix_budget_reservations_project_id", "budget_reservations", ["project_id"])
    # Spend recorded since the upgrade must survive, or the ceiling would start over.
    op.execute(f"""
        INSERT INTO llm_usage (
            project_id, role, model, purpose, tokens_in, tokens_out, usd, created_at)
        SELECT m.project_id, m.role, m.model_requested, m.purpose,
               COALESCE(m.tokens_in, 0), COALESCE(m.tokens_out, 0),
               COALESCE(m.cost_usd, m.reserved_usd), m.created_at
          FROM model_invocations m
         WHERE COALESCE(m.cost_usd, m.reserved_usd) > 0
           AND NOT EXISTS (SELECT 1 FROM llm_usage u WHERE {_LEGACY_ID} = m.id)
    """)
    op.drop_table(_TABLE)
    previous = context.script.get_revision("0008").module
    for create in (previous._CREATE_RESERVE, previous._CREATE_SETTLE, previous._CREATE_RELEASE):
        op.execute(create)
    for function in _OLD_FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION {function} FROM PUBLIC")
