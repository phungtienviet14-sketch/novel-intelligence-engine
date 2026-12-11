"""Manage rights grants.

    python -m nie_core.rights_cli grant <project_id> --provider api.deepseek.com \
        --basis OWN_WORK --attest "Tôi là tác giả của truyện này"
    python -m nie_core.rights_cli revoke <project_id>
"""

from __future__ import annotations

import argparse
import getpass
import sys
import uuid

from nie_core.config import get_settings
from nie_core.db.session import make_engine, make_session_factory
from nie_core.errors import NieError
from nie_core.services import rights


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="nie_core.rights_cli")
    sub = parser.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("grant")
    g.add_argument("project_id", type=uuid.UUID)
    g.add_argument("--provider", action="append", required=True)
    g.add_argument("--basis", required=True, choices=rights.BASES)
    g.add_argument("--attest", required=True)
    g.add_argument("--expires-days", type=int)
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
                )
                print(f"Đã ghi quyền {row.id} cho {', '.join(row.allowed_providers)}.")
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
