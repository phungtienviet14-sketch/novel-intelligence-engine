"""Store an imported book and create the Writing Project that continues it."""

from __future__ import annotations

import hashlib
import shutil
import uuid
from pathlib import Path

from sqlalchemy import func, insert, select
from sqlalchemy.orm import Session

from nie_core.config import Settings
from nie_core.db.models import (
    NovelProject,
    NovelSource,
    SourceChapter,
    SourceRevision,
    WritingProject,
)
from nie_core.domain.enums import IngestionStatus, SourceType
from nie_core.errors import NotFoundError
from nie_core.services.projects import slugify
from nie_core.source.epub import EpubError, read_epub
from nie_core.writing.text import words


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def import_epub(
    session: Session, settings: Settings, path: Path, title: str | None = None
) -> tuple[uuid.UUID, int]:
    """Import once per file content. Returns the revision id and its chapter count."""
    size = path.stat().st_size
    if size > settings.max_upload_bytes:
        raise EpubError("File lớn hơn giới hạn cho phép.")
    sha = _sha256(path)
    existing = session.scalar(select(SourceRevision.id).where(SourceRevision.file_sha256 == sha))
    if existing is not None:
        count = session.scalar(select(func.count()).where(SourceChapter.revision_id == existing))
        return existing, int(count or 0)

    book_title, chapters = read_epub(path)
    name = (title or book_title or path.stem)[:300]
    novel = NovelProject(
        slug=f"{slugify(name)[:60] or 'novel'}-{sha[:8]}", title=name, primary_language="vi"
    )
    source = NovelSource(
        project=novel,
        source_name=path.name[:300],
        source_type=SourceType.TRANSLATION.value,
        language="vi",
    )
    relative = f"originals/{sha}.epub"
    revision = SourceRevision(
        source=source,
        revision_label=sha[:12],
        file_path=relative,
        file_sha256=sha,
        file_size_bytes=size,
        ingestion_status=IngestionStatus.COMPLETED.value,
        parser_name="epub",
        parser_version="1",
    )
    session.add(novel)
    session.flush()
    session.execute(
        insert(SourceChapter),
        [
            {
                "revision_id": revision.id,
                "number": c.number,
                "volume": c.volume,
                "volume_index": c.volume_index,
                "source_number": c.source_number,
                "title": c.title,
                "body": c.body,
                "word_count": len(words(c.body)),
            }
            for c in chapters
        ],
    )
    target = settings.data_root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        shutil.copyfile(path, target)
    session.commit()
    return revision.id, len(chapters)


def create_continuation(
    session: Session,
    revision_id: uuid.UUID,
    title: str,
    *,
    idea: str | None = None,
    read_budget_usd: float | None = None,
    dry_run: bool = False,
) -> WritingProject:
    """A Writing Project that starts after the last chapter of the book. Reused by title and mode."""
    last = session.scalar(
        select(func.max(SourceChapter.number)).where(SourceChapter.revision_id == revision_id)
    )
    if last is None:
        raise NotFoundError("Chưa nạp truyện gốc này.")
    existing = session.scalar(
        select(WritingProject).where(
            WritingProject.source_revision_id == revision_id,
            WritingProject.title == title,
            # A dry run under the mock provider must not be handed back for a real one.
            WritingProject.is_dry_run == dry_run,
        )
    )
    if existing is not None:
        return existing
    brief: dict[str, object] = {}
    if idea:
        brief["idea"] = idea
    if read_budget_usd is not None:
        brief["read_budget_usd"] = read_budget_usd
    project = WritingProject(
        slug=f"{slugify(title)[:60] or 'truyen'}-{uuid.uuid4().hex[:6]}",
        title=title[:300],
        brief_json=brief,
        source_revision_id=revision_id,
        first_chapter=int(last) + 1,
        data_class="UNVERIFIED_SOURCE",
        is_dry_run=dry_run,
    )
    session.add(project)
    session.commit()
    session.refresh(project)
    return project
