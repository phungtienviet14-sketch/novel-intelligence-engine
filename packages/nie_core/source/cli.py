"""Import an EPUB and continue it.

    python -m nie_core.source.cli <file.epub> [--title T] [--idea I] [--chapters N]
                                  [--read-budget USD]

Importing is free and local. ``--chapters N`` queues a run: the worker studies the book
(spending money, within the budget) and then writes N chapters after its last one.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from nie_core.config import get_settings
from nie_core.db.session import make_engine, make_session_factory
from nie_core.errors import ConflictError
from nie_core.services import writing as service
from nie_core.source.epub import EpubError
from nie_core.source.importer import create_continuation, import_epub


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="nie_core.source.cli")
    parser.add_argument("epub", type=Path)
    parser.add_argument("--title", help="Tên truyện viết tiếp")
    parser.add_argument("--idea", help="Hướng viết tiếp bạn muốn")
    parser.add_argument("--chapters", type=int, default=0, help="Số chương viết tiếp")
    parser.add_argument("--read-budget", type=float, help="Trần tiền cho việc đọc (USD)")
    args = parser.parse_args(argv)
    if not args.epub.is_file():
        print(f"Không thấy file: {args.epub}", file=sys.stderr)
        return 2

    settings = get_settings()
    engine = make_engine(settings.database_url)
    sessions = make_session_factory(engine)
    try:
        with sessions() as session:
            revision_id, count = import_epub(session, settings, args.epub)
            project = create_continuation(
                session,
                revision_id,
                args.title or f"{args.epub.stem} - viết tiếp",
                idea=args.idea,
                read_budget_usd=args.read_budget,
                dry_run=settings.llm_provider == "mock",
            )
            print(f"Đã nạp {count} chương. Truyện '{project.title}' ({project.id}).")
            print(f"Sẽ viết tiếp từ chương {project.first_chapter}.")
            if args.chapters > 0:
                target = project.first_chapter + args.chapters - 1
                service.start_run(session, project.id, target)
                print(f"Đã xếp hàng viết đến chương {target}.")
    except (EpubError, ConflictError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(main())
