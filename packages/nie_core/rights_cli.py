"""Manage rights grants.

    python -m nie_core.rights_cli grant <project_id> --provider api.deepseek.com \
        --basis OWN_WORK --attest "Tôi là tác giả của truyện này"
    python -m nie_core.rights_cli status <project_id>
    python -m nie_core.rights_cli revoke <project_id>
"""

from __future__ import annotations

import argparse
import getpass
import sys
import uuid

from nie_core.config import get_settings
from nie_core.db.models import RightsGrant
from nie_core.db.session import make_engine, make_session_factory
from nie_core.errors import NieError
from nie_core.services import rights


def _print_status(grants: list[RightsGrant]) -> None:
    if not grants:
        print("Chưa có quyền nào: nội dung truyện này không được gửi đi đâu.")
        return
    for g in grants:
        state = (
            "đã thu hồi" if g.revoked_at else "đang hiệu lực" if rights.is_active(g) else "hết hạn"
        )
        until = f"{g.expires_at:%Y-%m-%d}" if g.expires_at else "đến khi thu hồi"
        print(
            f"[{state}] {g.basis} → {', '.join(g.allowed_providers)} | "
            f"ghi {g.created_at:%Y-%m-%d} bởi {g.created_by} | hạn: {until}"
        )
        print(f"    {g.attestation_text}")
        if g.evidence_ref:
            print(f"    bằng chứng: {g.evidence_ref}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="nie_core.rights_cli")
    sub = parser.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("grant")
    g.add_argument("project_id", type=uuid.UUID)
    g.add_argument("--provider", action="append", required=True)
    g.add_argument("--basis", required=True, choices=rights.BASES)
    g.add_argument("--attest", required=True)
    g.add_argument("--expires-days", type=int)
    g.add_argument("--evidence", help="where the licence or permission is kept")
    s = sub.add_parser("status")
    s.add_argument("project_id", type=uuid.UUID)
    r = sub.add_parser("revoke")
    r.add_argument("project_id", type=uuid.UUID)
    args = parser.parse_args(argv)

    engine = make_engine(get_settings().database_url)
    try:
        with make_session_factory(engine)() as session:
            if args.cmd == "grant":
                row = rights.grant(
                    session,
                    args.project_id,
                    basis=args.basis,
                    providers=args.provider,
                    attestation=args.attest,
                    created_by=getpass.getuser(),
                    expires_days=args.expires_days,
                    evidence_ref=args.evidence,
                )
                print(f"Đã ghi quyền {row.id} cho {', '.join(row.allowed_providers)}.")
            elif args.cmd == "status":
                _print_status(rights.list_grants(session, args.project_id))
            else:
                print(f"Đã thu hồi {rights.revoke(session, args.project_id)} quyền.")
    except NieError as exc:
        print(exc.message, file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(main())
