"""Study a source book within a reading budget, then build the bible and canon from it.

Reading order is the opening (world rules) and then backwards from the end, so when the
reading budget runs out what is left unread is the oldest middle part. Every batch is saved
as soon as it returns: a restart, retry or second project never pays for it again.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session, sessionmaker

from nie_core.db.models import (
    CanonFact,
    CanonThread,
    ModelInvocation,
    NovelProject,
    NovelSource,
    SourceChapter,
    SourceNote,
    SourceRevision,
    WritingProject,
)
from nie_core.llm.budget import BudgetedLlm
from nie_core.llm.types import LlmFatalError, LlmFormatError, LlmTransientError
from nie_core.source import prompts
from nie_core.writing.jsonutil import extract_json
from nie_core.writing.prompts import brief_text

BATCH = 10
OPENING_CHAPTERS = 50
TAIL_CHAPTERS = 20
TAIL_BATCH = 5
RECENT_BATCHES = 4  # the current state of the story matters most: read these first
ARC_NOTES = 20
STUDY_MAX_TOKENS = 5000
READ_SHARE = 0.7  # of the project budget; the rest is kept for writing
MAX_CONSECUTIVE_FAILURES = 3
_PURPOSES = ("study", "study_tail", "arc")

Log = Callable[[str, str], None]


def reading_order(numbers: list[int]) -> list[list[int]]:
    """Fixed batches: the latest ones, then the opening, then the rest newest to oldest."""
    ordered = sorted(numbers)
    batches = [ordered[i : i + BATCH] for i in range(0, len(ordered), BATCH)]
    recent = batches[-RECENT_BATCHES:][::-1]
    older = batches[:-RECENT_BATCHES]
    opening = OPENING_CHAPTERS // BATCH
    return recent + older[:opening] + older[opening:][::-1]


def arc_groups(notes: list[SourceNote]) -> list[list[SourceNote]]:
    """Runs of notes with no unread gap inside, at most ARC_NOTES long."""
    groups: list[list[SourceNote]] = []
    for note in notes:
        group = groups[-1] if groups else None
        if group and len(group) < ARC_NOTES and note.first_chapter <= group[-1].last_chapter + 1:
            group.append(note)
        else:
            groups.append([note])
    return groups


def _skippable(exc: Exception) -> bool:
    """One unreadable batch (bad answer, network, provider content filter) is not fatal."""
    if isinstance(exc, LlmFormatError | LlmTransientError):
        return True
    return isinstance(exc, LlmFatalError) and str(exc).startswith("HTTP 400")


class SourceStudy:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        llm: BudgetedLlm,
        project_id: uuid.UUID,
        *,
        log: Log,
        workers: int = 2,
    ) -> None:
        self.sf = session_factory
        self.llm = llm
        self.project_id = project_id
        self.log = log
        self.workers = max(1, workers)

    # ------------------------------------------------------------------ helpers
    def _ask_json(
        self, messages: list[dict[str, str]], purpose: str, max_tokens: int
    ) -> dict[str, Any]:
        for _ in range(2):
            text = self.llm.complete(
                role="writer",
                messages=messages,
                temperature=0.2,
                max_tokens=max_tokens,
                purpose=purpose,
            )
            try:
                return extract_json(text)
            except ValueError:
                pass
        raise LlmFormatError(f"{purpose}: model không trả về JSON hợp lệ")

    def _spent_reading(self) -> float:
        with self.sf() as session:
            total = session.scalar(
                select(func.coalesce(func.sum(ModelInvocation.cost_usd), 0)).where(
                    ModelInvocation.project_id == self.project_id,
                    ModelInvocation.purpose.in_(_PURPOSES),
                )
            )
        return float(total or 0)

    def _chapters(self, revision_id: uuid.UUID, numbers: list[int]) -> list[tuple[int, str, str]]:
        with self.sf() as session:
            rows = session.execute(
                select(SourceChapter.number, SourceChapter.title, SourceChapter.body)
                .where(SourceChapter.revision_id == revision_id, SourceChapter.number.in_(numbers))
                .order_by(SourceChapter.number)
            ).all()
        return [(r[0], r[1], r[2]) for r in rows]

    def _notes(self, revision_id: uuid.UUID, level: int) -> list[SourceNote]:
        with self.sf() as session:
            return list(
                session.scalars(
                    select(SourceNote)
                    .where(
                        SourceNote.revision_id == revision_id,
                        SourceNote.level == level,
                        SourceNote.model == self.llm.model_for("writer"),
                    )
                    .order_by(SourceNote.first_chapter)
                )
            )

    def _save_note(
        self, revision_id: uuid.UUID, level: int, first: int, last: int, data: dict[str, Any]
    ) -> None:
        with self.sf() as session:
            session.execute(
                pg_insert(SourceNote)
                .values(
                    revision_id=revision_id,
                    level=level,
                    first_chapter=first,
                    last_chapter=last,
                    model=self.llm.model_for("writer"),
                    data_json=data,
                )
                .on_conflict_do_nothing()
            )
            session.commit()

    # -------------------------------------------------------------------- steps
    def _tail_numbers(self, revision_id: uuid.UUID) -> list[int]:
        with self.sf() as session:
            numbers = session.scalars(
                select(SourceChapter.number)
                .where(SourceChapter.revision_id == revision_id)
                .order_by(SourceChapter.number.desc())
                .limit(TAIL_CHAPTERS)
            ).all()
        return sorted(numbers)

    def _tail_summaries(self, revision_id: uuid.UUID) -> dict[int, str]:
        """Per-chapter summaries of the book's last chapters, kept as level-2 notes."""
        return {
            n.first_chapter: str(n.data_json.get("summary", ""))
            for n in self._notes(revision_id, 2)
        }

    def _read_tail(self, revision_id: uuid.UUID) -> None:
        known = self._tail_summaries(revision_id)
        missing = [n for n in self._tail_numbers(revision_id) if n not in known]
        for start in range(0, len(missing), TAIL_BATCH):
            numbers = missing[start : start + TAIL_BATCH]
            try:
                data = self._ask_json(
                    prompts.tail_messages(self._chapters(revision_id, numbers)),
                    "study_tail",
                    3000,
                )
            except Exception as exc:
                if not _skippable(exc):
                    raise
                self.log("study_skip", f"Bỏ qua tóm tắt chương {numbers[0]}-{numbers[-1]}.")
                continue
            for item in data.get("chapters") or []:
                if not isinstance(item, dict):
                    continue
                number, summary = item.get("n"), str(item.get("summary", "")).strip()
                if number in numbers and summary:
                    self._save_note(revision_id, 2, number, number, {"summary": summary[:2000]})

    def _read_batches(self, revision_id: uuid.UUID, budget: float) -> None:
        with self.sf() as session:
            numbers = list(
                session.scalars(
                    select(SourceChapter.number).where(SourceChapter.revision_id == revision_id)
                )
            )
        done = {(n.first_chapter, n.last_chapter) for n in self._notes(revision_id, 0)}
        batches = reading_order(numbers)
        todo = [b for b in batches if (b[0], b[-1]) not in done]
        read, failures = len(batches) - len(todo), 0

        def ask(batch: list[int]) -> dict[str, Any]:
            return self._ask_json(
                prompts.study_messages(self._chapters(revision_id, batch)),
                "study",
                STUDY_MAX_TOKENS,
            )

        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            for start in range(0, len(todo), self.workers):
                spent = self._spent_reading()
                if spent >= budget and read > 0:  # never leave the book completely unread
                    self.log(
                        "study_budget",
                        f"Hết ngân sách đọc ({spent:.2f}/{budget:.2f} USD): đã đọc {read}/"
                        f"{len(batches)} đoạn, phần còn lại chưa đọc.",
                    )
                    return
                wave = todo[start : start + self.workers]
                futures = [pool.submit(ask, batch) for batch in wave]
                fatal: Exception | None = None
                for batch, future in zip(wave, futures, strict=True):
                    try:
                        data = future.result()
                    except Exception as exc:
                        failures += 1
                        if not _skippable(exc) or failures >= MAX_CONSECUTIVE_FAILURES:
                            fatal = fatal or exc
                        else:
                            self.log("study_skip", f"Bỏ qua chương {batch[0]}-{batch[-1]}: {exc}")
                        continue
                    failures = 0
                    self._save_note(revision_id, 0, batch[0], batch[-1], data)
                    read += 1
                    if read % 20 == 0 or read == len(batches):
                        self.log(
                            "study",
                            f"Đã đọc {read}/{len(batches)} đoạn ({BATCH} chương mỗi đoạn), "
                            f"tốn {self._spent_reading():.2f} USD.",
                        )
                if fatal is not None:  # the successful answers of this wave are already saved
                    raise fatal

    def _digest(self, revision_id: uuid.UUID, notes: list[SourceNote]) -> list[str]:
        known = {
            (n.first_chapter, n.last_chapter): n.data_json for n in self._notes(revision_id, 1)
        }
        arcs: list[str] = []
        for group in arc_groups(notes):
            first, last = group[0].first_chapter, group[-1].last_chapter
            saved = known.get((first, last), {})
            # A digest is only reused when it was made from the same number of batches.
            text = str(saved.get("text", "")) if saved.get("notes") == len(group) else ""
            if not text:
                text = self.llm.complete(
                    role="writer",
                    messages=prompts.arc_messages(first, last, [n.data_json for n in group]),
                    temperature=0.2,
                    max_tokens=2000,
                    purpose="arc",
                ).strip()
                if not text:
                    raise LlmFormatError("bản tổng kết rỗng")
                self._save_note(revision_id, 1, first, last, {"text": text, "notes": len(group)})
            arcs.append(f"[Chương {first}-{last}] {text}")
        return arcs

    # ---------------------------------------------------------------------- run
    def run(self) -> str:
        with self.sf() as session:
            project = session.get(WritingProject, self.project_id)
            if project is None or project.source_revision_id is None:
                raise LookupError("Dự án này không viết tiếp từ truyện nào.")
            revision_id, first = project.source_revision_id, project.first_chapter
            brief = dict(project.brief_json or {})
            title = session.scalar(
                select(NovelProject.title)
                .join(NovelSource, NovelSource.novel_id == NovelProject.id)
                .join(SourceRevision, SourceRevision.source_id == NovelSource.id)
                .where(SourceRevision.id == revision_id)
            )
        budget = float(brief.get("read_budget_usd") or READ_SHARE * self.llm.budget_usd)

        self._read_tail(revision_id)
        self._read_batches(revision_id, budget)
        notes = self._notes(revision_id, 0)
        if not notes:
            raise LlmFormatError("chưa đọc được đoạn nào của truyện gốc")
        arcs = self._digest(revision_id, notes)

        known = self._tail_summaries(revision_id)
        numbers = self._tail_numbers(revision_id)
        summaries = [(n, known[n]) for n in numbers if known.get(n)]
        sample = " ".join(self._chapters(revision_id, numbers[-1:])[0][2].split(" ")[:500])
        recent = [n.data_json for n in notes[-RECENT_BATCHES:]]
        bible = self.llm.complete(
            role="writer",
            messages=prompts.source_bible_messages(
                str(title or ""),
                brief_text(brief),
                first,
                [n.data_json for n in notes if n.first_chapter <= OPENING_CHAPTERS],
                arcs,
                recent,
                summaries,
                sample,
            ),
            temperature=0.3,
            max_tokens=8000,
            purpose="source_bible",
        ).strip()
        if not bible:
            raise LlmFormatError("bible rỗng")
        canon = self._ask_json(
            prompts.source_canon_messages(bible, recent, summaries), "source_canon", 6000
        )

        with self.sf() as session:  # bible and canon appear together or not at all
            project = session.get(WritingProject, self.project_id, with_for_update=True)
            assert project is not None
            if not project.bible_md:
                project.bible_md = bible
                project.chosen_premise_json = {
                    "continuation_of": title,
                    "source_summaries": [[n, s] for n, s in summaries],
                }
                for fact in _strings(canon.get("facts"), 80):
                    session.add(
                        CanonFact(project_id=self.project_id, fact=fact, source_chapter=first - 1)
                    )
                for thread in _strings(canon.get("threads"), 30):
                    session.add(
                        CanonThread(
                            project_id=self.project_id, thread=thread, opened_chapter=first - 1
                        )
                    )
            session.commit()
            result = project.bible_md or bible
        self.log("study_done", f"Đã dựng bible từ truyện gốc; viết tiếp từ chương {first}.")
        return result


def _strings(items: Any, limit: int) -> list[str]:
    if not isinstance(items, list):
        return []
    return [x.strip()[:400] for x in items if isinstance(x, str) and x.strip()][:limit]
