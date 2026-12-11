"""reserve, settle and release run inside the database (SECURITY DEFINER)

The runtime role (``nie_core.db.roles``) may only read the ledger tables; these functions,
owned by the migration role, are its one way to write them. ``budget_account.ceiling_usd``
is the all-stories ceiling the runtime role cannot raise.

Revision ID: 0008
Revises: 0007
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

_RESERVE = "public.nie_budget_reserve(uuid, numeric, numeric, numeric)"
_SETTLE = "public.nie_budget_settle(uuid, uuid, text, text, text, integer, integer, numeric)"
_RELEASE = "public.nie_budget_release(uuid, uuid)"

# pg_temp last, so a caller's temporary objects can never stand in for anything used here.
_DEFINER = "LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp"

_CREATE_RESERVE = f"""
CREATE FUNCTION public.nie_budget_reserve(
    p_project_id uuid, p_worst_case numeric, p_story_cap numeric, p_ceiling numeric,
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

    -- A hold older than any call could last belongs to a crashed caller.
    DELETE FROM public.budget_reservations h
     WHERE h.created_at <= now() - interval '3600 seconds';

    -- Spend and holds are read in one statement (one snapshot), so a call being settled
    -- right now is counted either as its hold or as its cost, never as neither.
    SELECT COALESCE((SELECT sum(u.usd) FROM public.llm_usage u
                      WHERE u.project_id = p_project_id), 0)
         + COALESCE((SELECT sum(h.reserved_usd) FROM public.budget_reservations h
                      WHERE h.project_id = p_project_id), 0)
      INTO used_usd;
    IF used_usd + p_worst_case > p_story_cap THEN
        exceeded := 'project';
        limit_usd := p_story_cap;
        RETURN;
    END IF;

    SELECT COALESCE((SELECT sum(u.usd) FROM public.llm_usage u), 0)
         + COALESCE((SELECT sum(h.reserved_usd) FROM public.budget_reservations h), 0)
      INTO used_usd;
    IF used_usd + p_worst_case > v_ceiling THEN
        exceeded := 'total';
        limit_usd := v_ceiling;
        RETURN;
    END IF;

    INSERT INTO public.budget_reservations (project_id, reserved_usd)
    VALUES (p_project_id, p_worst_case)
    RETURNING id INTO reservation_id;
END
$$
"""

_CREATE_SETTLE = f"""
CREATE FUNCTION public.nie_budget_settle(
    p_reservation_id uuid, p_project_id uuid, p_role text, p_model text, p_purpose text,
    p_tokens_in integer, p_tokens_out integer, p_usd numeric
) RETURNS void {_DEFINER} AS $$
BEGIN
    IF p_usd IS NULL OR p_tokens_in IS NULL OR p_tokens_out IS NULL
       OR p_usd < 0 OR p_usd = 'NaN' OR p_tokens_in < 0 OR p_tokens_out < 0 THEN
        RAISE EXCEPTION 'invalid usage amount' USING ERRCODE = 'invalid_parameter_value';
    END IF;

    DELETE FROM public.budget_reservations h
     WHERE h.id = p_reservation_id AND h.project_id = p_project_id;
    -- No hold at all means it was reaped; the money was still spent and is still recorded.
    IF NOT FOUND AND EXISTS (SELECT 1 FROM public.budget_reservations h
                              WHERE h.id = p_reservation_id) THEN
        RAISE EXCEPTION 'reservation belongs to another project'
            USING ERRCODE = 'insufficient_privilege';
    END IF;

    INSERT INTO public.llm_usage
        (project_id, role, model, purpose, tokens_in, tokens_out, usd)
    VALUES
        (p_project_id, p_role, p_model, p_purpose, p_tokens_in, p_tokens_out, p_usd);
END
$$
"""

_CREATE_RELEASE = f"""
CREATE FUNCTION public.nie_budget_release(p_reservation_id uuid, p_project_id uuid)
RETURNS void {_DEFINER} AS $$
BEGIN
    DELETE FROM public.budget_reservations h
     WHERE h.id = p_reservation_id AND h.project_id = p_project_id;
END
$$
"""


def upgrade() -> None:
    op.add_column("budget_account", sa.Column("ceiling_usd", sa.Numeric(12, 6), nullable=True))
    for create in (_CREATE_RESERVE, _CREATE_SETTLE, _CREATE_RELEASE):
        op.execute(create)
    for function in (_RESERVE, _SETTLE, _RELEASE):
        op.execute(f"REVOKE ALL ON FUNCTION {function} FROM PUBLIC")


def downgrade() -> None:
    for function in (_RELEASE, _SETTLE, _RESERVE):
        op.execute(f"DROP FUNCTION {function}")
    op.drop_column("budget_account", "ceiling_usd")
