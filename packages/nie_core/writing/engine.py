"""Autonomous writing engine: bible -> plan -> scenes -> automatic gates -> atomic commit.

A chapter that still has blocking issues after the revision attempts (or whose judge never
answered) is never committed: it is *held* (``ChapterHeld``) and the owner decides to accept
it, rewrite it, or cancel. Nothing unreviewed enters the canon.
"""

from __future__ import annotations

import json
import logging
import random
import uuid
import zlib
from dataclasses import dataclass, replace
from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from nie_core.db.models import WritingProject
from nie_core.llm.budget import BudgetedLlm
from nie_core.llm.types import LlmFormatError, LlmTruncated
from nie_core.logging import redact
from nie_core.source.study import SourceStudy
from nie_core.writing import store
from nie_core.writing.gates import GateConfig, Issue, hard_checks, metrics, words
from nie_core.writing.genres import Genre, get_genre
from nie_core.writing.jsonutil import extract_json
from nie_core.writing.knowledge import verify_delta
from nie_core.writing.outline import (
    DEFAULT_TARGET_CHAPTERS,
    normalize_outline,
    position_for,
)
from nie_core.writing.prompts import (
    CRITERIA,
    TEXT_CLOSE,
    TEXT_OPEN,
    arc_summary_messages,
    bible_messages,
    brief_text,
    check_messages,
    directions_messages,
    edit_messages,
    extract_messages,
    outline_messages,
    pair_messages,
    patch_messages,
    pick_messages,
    plan_messages,
    premises_messages,
    revise_messages,
    scene_messages,
)
from nie_core.writing.state import Claim, check_states, ladder_from_bible, latest_states
from nie_core.writing.text import ends_cleanly

logger = logging.getLogger("nie_writing")

MAX_REVISIONS = 2
# Ceilings, not targets: a Vietnamese scene of ~1200 words needs well over 3000 tokens, and a
# whole rewritten chapter several times that. Too low a ceiling silently truncates the text.
SCENE_MAX_TOKENS = 4000
PLAN_MAX_TOKENS = 10000  # five chapters of a long story overflowed 6000
CHECK_MAX_TOKENS = 6000  # 2500 was cut off three times on a real 5000-word chapter
EXTRACT_MAX_TOKENS = 6000  # 3000 was cut off on a 5000-word chapter
BIBLE_MAX_TOKENS = 10000  # the bible stopped at 6000 on a real run
REVISE_MAX_TOKENS = 12000
OUTLINE_MAX_TOKENS = 6000
ARC_MAX_TOKENS = 1200
SCENE_BREAK = "\n\n* * *\n\n"  # how the judge is shown scene boundaries
# Judge scores that hold a chapter when low. "suc_hut" (appeal) is taste, never a hard stop;
# "moc_cuoi" (ending hook) only when GateConfig.block_weak_hook is on.
SOFT_CRITERIA = frozenset({"suc_hut"})


class DirectionNeeded(Exception):  # noqa: N818
    """The owner asked to pick where the story goes before more is written."""

    def __init__(self, number: int, options: list[dict[str, str]]) -> None:
        super().__init__(f"chọn hướng trước chương {number}")
        self.number = number
        self.options = options


class ChapterHeld(Exception):  # noqa: N818
    """The chapter failed review: not committed, kept for the owner's decision."""

    def __init__(self, number: int, payload: dict[str, Any]) -> None:
        super().__init__(f"Chương {number} không qua kiểm duyệt và đang được giữ lại.")
        self.number = number
        self.payload = payload


JUDGE_FAILED = "judge_failed"
JUDGE_ATTEMPTS = 3


@dataclass(frozen=True, slots=True)
class ChapterResult:
    number: int
    words: int
    created: bool
    flags: dict[str, Any]


@dataclass(slots=True)
class _Best:
    score: int
    body: str
    issues: list[Issue]
    check: dict[str, Any]


def normalize_plan(data: dict[str, Any], first: int) -> list[dict[str, Any]]:
    raw = data.get("chapters")
    if not isinstance(raw, list):
        raise LlmFormatError("kế hoạch không có danh sách chương")
    out: list[dict[str, Any]] = []
    for ch in raw:
        if not isinstance(ch, dict):
            continue
        scenes = [
            {
                "goal": str(s.get("goal", "")),
                "conflict": str(s.get("conflict", "")),
                "turn": str(s.get("turn", "")),
            }
            for s in ch.get("scenes") or []
            if isinstance(s, dict)
        ]
        if len(scenes) < 2:
            continue
        number = first + len(out)
        out.append(
            {
                "number": number,
                "title": str(ch.get("title") or f"Chương {number}")[:300],
                "purpose": str(ch.get("purpose", "")),
                "scenes": scenes[:6],
                "ending_hook": str(ch.get("ending_hook", "")),
                "state_change": str(ch.get("state_change", "")),
            }
        )
    if not out:
        raise LlmFormatError("kế hoạch không có chương hợp lệ")
    return out


def _strip_delimiters(text: str) -> str:
    return text.replace(TEXT_OPEN, "").replace(TEXT_CLOSE, "").strip()


def _scene_index(raw: Any, scenes: int) -> int | None:
    try:
        index = int(raw)
    except (TypeError, ValueError):
        return None
    return index if 1 <= index <= scenes else None


def _scores(raw: Any) -> dict[str, int]:
    """The judge's 1-10 scores for the known criteria; anything else is dropped."""
    if not isinstance(raw, dict):
        return {}
    out: dict[str, int] = {}
    for key in CRITERIA:
        try:
            value = int(round(float(raw[key])))
        except (KeyError, TypeError, ValueError):
            continue
        if 1 <= value <= 10:
            out[key] = value
    return out


def _threads_opened(raw: Any) -> tuple[list[str], dict[str, int]]:
    """New threads as text, and the judge's estimate of how many chapters until each pays off.

    Accepts the older answer shape too: a plain list of strings.
    """
    texts: list[str] = []
    due: dict[str, int] = {}
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, str):
            text = item.strip()
            after = None
        elif isinstance(item, dict):
            text = str(item.get("tuyen") or item.get("thread") or "").strip()
            after = item.get("han")
        else:
            continue
        if not text:
            continue
        texts.append(text)
        try:
            if after is not None and int(after) > 0:
                due[text] = int(after)
        except (TypeError, ValueError):
            pass
    return texts, due


def resolve_closed_threads(raw: Any, open_threads: list[str]) -> list[str]:
    """Turn the judge's ``threads_closed`` into thread texts.

    The judge is shown the open threads numbered from 0 and answers with those numbers;
    free text is still accepted. Out-of-range numbers and other junk are dropped.
    """
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    for item in raw:
        if isinstance(item, bool):
            continue
        index: int | None = None
        if isinstance(item, int):
            index = item
        elif isinstance(item, float) and item.is_integer():
            index = int(item)
        elif isinstance(item, str) and item.strip().isdecimal():
            index = int(item.strip())
        elif isinstance(item, str) and item.strip():
            out.append(item.strip())
            continue
        if index is not None and 0 <= index < len(open_threads):
            out.append(open_threads[index])
    return out


class WritingEngine:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        llm: BudgetedLlm,
        project_id: uuid.UUID,
        *,
        gates: GateConfig | None = None,
        rng: random.Random | None = None,
        plan_batch: int = 5,
        read_workers: int = 2,
        lease: tuple[uuid.UUID, int] | None = None,
        parallel_drafts: bool = False,
    ) -> None:
        self.parallel_drafts = parallel_drafts
        self._genre: Genre | None = None
        self.lease = lease
        self.read_workers = read_workers
        self.sf = session_factory
        self.llm = llm
        self.project_id = project_id
        self.gates = gates or GateConfig()
        self.rng = rng
        self.plan_batch = plan_batch

    # ------------------------------------------------------------------ helpers
    @property
    def genre(self) -> Genre:
        if self._genre is None:
            with self.sf() as session:
                project = session.get(WritingProject, self.project_id)
                self._genre = get_genre(project.genre if project is not None else None)
            if self.gates.cliches is None:
                self.gates = replace(self.gates, cliches=self._genre.all_cliches())
        return self._genre

    def log(self, kind: str, detail: str, chapter: int | None = None) -> None:
        with self.sf() as session:
            # The decision log is served by the API: never store anything that looks like a key.
            store.add_decision(session, self.project_id, kind, redact(detail), chapter)
            session.commit()

    def _json(
        self,
        *,
        role: str,
        messages: list[dict[str, str]],
        temperature: float,
        max_tokens: int,
        purpose: str,
    ) -> dict[str, Any]:
        for _ in range(2):
            text = self.llm.complete(
                role=role,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                purpose=purpose,
            )
            try:
                return extract_json(text)
            except ValueError:
                messages = messages + [
                    {"role": "assistant", "content": text},
                    {
                        "role": "user",
                        "content": "Chỉ trả về một đối tượng JSON hợp lệ, không giải thích.",
                    },
                ]
        raise LlmFormatError(f"{purpose}: model không trả về JSON hợp lệ")

    def _whole(
        self,
        *,
        role: str,
        messages: list[dict[str, str]],
        temperature: float,
        max_tokens: int,
        purpose: str,
    ) -> str:
        """Prose, or "" when the model stopped part way: every caller keeps what it had."""
        try:
            return self.llm.complete(
                role=role,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                purpose=purpose,
            )
        except LlmTruncated:
            return ""

    # -------------------------------------------------------------------- bible
    def _choose_premise(self, brief: str) -> tuple[dict[str, Any], int, str]:
        """The premise the bible is built on. Kept as soon as it is picked: a bible that fails twice
        must not make the next attempt pay for the premises and the pick again."""
        with self.sf() as session:
            project = session.get(WritingProject, self.project_id)
            if project is not None and project.chosen_premise_json:
                return dict(project.chosen_premise_json), -1, "đã chọn từ lần thử trước"
        data = self._json(
            role="writer",
            messages=premises_messages(brief, self.genre),
            temperature=1.0,
            max_tokens=3000,
            purpose="premises",
        )
        premises = data.get("premises")
        if (
            not isinstance(premises, list)
            or not premises
            or not all(isinstance(p, dict) for p in premises)
        ):
            raise LlmFormatError("danh sách premise không hợp lệ")

        pick, reason = 0, "mặc định (giám khảo không trả lời được)"
        try:
            verdict = self._json(
                role="judge",
                messages=pick_messages(premises),
                temperature=0.2,
                max_tokens=500,
                purpose="pick_premise",
            )
            candidate = int(verdict.get("pick", 0))
            if 0 <= candidate < len(premises):
                pick = candidate
            reason = str(verdict.get("reason", ""))
        except (LlmFormatError, ValueError, TypeError):
            self.log("format_fallback", "Không đọc được lựa chọn premise; dùng premise đầu tiên.")
        chosen = premises[pick]
        with self.sf() as session:
            project = session.get(WritingProject, self.project_id)
            assert project is not None
            project.chosen_premise_json = chosen
            session.commit()
        return chosen, pick, reason

    def _bible_text(self, brief: str, premise: dict[str, Any], *, compact: bool) -> str:
        return self.llm.complete(
            role="writer",
            messages=bible_messages(brief, premise, compact=compact, genre=self.genre),
            temperature=0.8,
            max_tokens=BIBLE_MAX_TOKENS,
            purpose="bible",
        ).strip()

    def ensure_bible(self) -> str:
        with self.sf() as session:
            project = session.get(WritingProject, self.project_id)
            if project is None:
                raise LookupError("Không tìm thấy dự án viết truyện.")
            if project.bible_md:
                return project.bible_md
            brief = brief_text(project.brief_json or {}, get_genre(project.genre))
            continuation = project.source_revision_id is not None
        if continuation:
            return SourceStudy(
                self.sf,
                self.llm,
                self.project_id,
                log=self.log,
                workers=self.read_workers,
            ).run()

        chosen, pick, reason = self._choose_premise(brief)

        try:
            bible = self._bible_text(brief, chosen, compact=False)
        except LlmTruncated:
            # Asked again here, not by retrying the chapter: that would pay for the premises again.
            self.log("bible_retry", "Bible bị cắt giữa chừng; viết lại ngắn gọn hơn.")
            bible = self._bible_text(brief, chosen, compact=True)
        if not bible:
            raise LlmFormatError("bible rỗng")

        with self.sf() as session:
            project = session.get(WritingProject, self.project_id)
            assert project is not None
            if not project.bible_md:
                project.bible_md = bible
                project.chosen_premise_json = chosen
            session.commit()
            result = project.bible_md or bible
        if pick >= 0:
            self.log("premise_pick", f"Chọn premise #{pick}: {reason[:300]}")
        return result

    def ensure_direction(self, number: int) -> None:
        """Offer ways forward and stop, when the owner asked to choose."""
        with self.sf() as session:
            project = session.get(WritingProject, self.project_id)
            assert project is not None
            if not (project.brief_json or {}).get("choose_direction"):
                return
            bible = project.bible_md or ""
            canon = store.canon_snapshot(session, self.project_id, number)
        data = self._json(
            role="writer",
            messages=directions_messages(bible, canon, number),
            temperature=0.9,
            max_tokens=2000,
            purpose="directions",
        )
        given = data.get("directions")
        options = [
            {key: str(item.get(key) or "").strip()[:600] for key in ("title", "summary", "stakes")}
            for item in (given if isinstance(given, list) else [])[:4]
            if isinstance(item, dict)
        ]
        options = [o for o in options if o["title"] and o["summary"]]
        if len(options) < 2:
            raise LlmFormatError("không đề xuất được hướng đi")
        with self.sf() as session:
            store.save_options(session, self.project_id, number, options)
            session.commit()
        self.log("directions", f"Chờ chủ truyện chọn hướng trước chương {number}.", number)
        raise DirectionNeeded(number, options)

    # ------------------------------------------------------------------ outline
    def ensure_outline(self) -> dict[str, Any] | None:
        """Volumes and arcs for the whole story, written once after the bible.

        Not fatal: without an outline the plan is made from the bible alone, as before.
        A continuation of an imported book has none (its shape comes from the book).
        """
        with self.sf() as session:
            outline = store.load_outline(session, self.project_id)
            if outline is not None:
                return outline if outline.get("volumes") else None
            project = session.get(WritingProject, self.project_id)
            assert project is not None
            if project.source_revision_id is not None or not project.bible_md:
                return None
            bible = project.bible_md
            try:
                target = int((project.brief_json or {}).get("target_chapters") or 0)
            except (TypeError, ValueError):
                target = 0
        target = target if 10 <= target <= 5000 else DEFAULT_TARGET_CHAPTERS
        try:
            data = self._json(
                role="writer",
                messages=outline_messages(bible, target, self.genre),
                temperature=0.7,
                max_tokens=OUTLINE_MAX_TOKENS,
                purpose="outline",
            )
            outline = normalize_outline(data, target)
        except LlmFormatError:
            outline = None
        with self.sf() as session:
            # An empty outline is kept too: a story that could not get one does not pay again.
            store.save_outline(session, self.project_id, outline or {"volumes": []})
            session.commit()
        if outline is None:
            self.log("outline_skipped", "Không lập được dàn ý tổng; lập kế hoạch theo bible.")
        else:
            arcs = sum(len(v["arcs"]) for v in outline["volumes"])
            self.log(
                "outline", f"Dàn ý {len(outline['volumes'])} tập, {arcs} arc, {target} chương."
            )
        return outline

    # ------------------------------------------------------------- long memory
    def ensure_memory(self, number: int) -> None:
        """Arc and volume summaries for chapters that fell out of the summary window.

        Each is a short judge call; a failed one is skipped (the window still covers the recent
        chapters) and asked again before the next chapter.
        """
        for _ in range(2):  # arcs first; their volume the second time round
            with self.sf() as session:
                todo = store.memory_todo(session, self.project_id, number)
            if not todo:
                return
            done: list[str] = []
            for span in todo[:6]:
                try:
                    text = self._whole(
                        role="judge",
                        messages=arc_summary_messages(span.items, done),
                        temperature=0.2,
                        max_tokens=ARC_MAX_TOKENS,
                        purpose="arc_summary",
                    ).strip()
                except LlmFormatError:
                    text = ""
                if not text:
                    self.log(
                        "memory_skipped", f"Chưa tóm tắt được chương {span.first}-{span.last}."
                    )
                    return
                with self.sf() as session:
                    store.save_memory(session, self.project_id, span, text)
                    session.commit()
                done.append(text)
                self.log("memory", f"Tóm tắt giai đoạn chương {span.first}-{span.last}.")

    # --------------------------------------------------------------------- plan
    def ensure_plan(self, number: int) -> dict[str, Any]:
        for _ in range(4):
            with self.sf() as session:
                plan = store.load_plan(session, self.project_id, number)
                if plan is not None:
                    return plan
                project = session.get(WritingProject, self.project_id)
                assert project is not None
                planned = store.last_plan_number(session, self.project_id)
                first = max(planned, project.first_chapter - 1) + 1
            self.ensure_memory(first)
            outline = self.ensure_outline()
            with self.sf() as session:
                project = session.get(WritingProject, self.project_id)
                assert project is not None
                canon = store.canon_snapshot(session, self.project_id, first)
                bible = project.bible_md or ""
                last = first + self.plan_batch - 1
                due = store.due_threads(session, self.project_id, first, last)
            data = self._json(
                role="writer",
                messages=plan_messages(
                    bible,
                    canon,
                    first,
                    self.plan_batch,
                    genre=self.genre,
                    position=position_for(outline, first),
                    due=due,
                ),
                temperature=0.8,
                max_tokens=PLAN_MAX_TOKENS,
                purpose="plan",
            )
            chapters = normalize_plan(data, first)
            with self.sf() as session:
                store.save_plans(session, self.project_id, chapters)
                session.commit()
            self.log("plan", f"Lập kế hoạch chương {first}-{first + len(chapters) - 1}.")
        raise LlmFormatError("không lập được kế hoạch cho chương yêu cầu")

    # ------------------------------------------------------------------- scenes
    def _write_scene(
        self, bible: str, plan: dict[str, Any], idx: int, canon: store.Canon, so_far: str
    ) -> str:
        number = plan["number"]
        messages = scene_messages(bible, canon, plan, idx, so_far, self.genre)
        draft_a, draft_b = self._two_drafts(messages)

        # An empty or cut-off draft is not worth a judge's time: prefer the complete ones.
        usable = [d for d in (draft_a, draft_b) if d]
        pool = [d for d in usable if ends_cleanly(d)] or usable
        if not pool:
            raise LlmFormatError(f"cảnh {idx + 1}: model trả về văn bản rỗng")
        if len(pool) == 1:
            picked = pool[0]
            self.log(
                "scene_pick", f"Cảnh {idx + 1}: chỉ một bản dùng được, bỏ qua giám khảo.", number
            )
        else:
            pair = list(pool)
            # Anonymous: the judge cannot tell which temperature wrote it. Seeded by the texts,
            # so a restarted chapter asks the judge the same question.
            rng = self.rng or random.Random(zlib.crc32("".join(pair).encode()))
            rng.shuffle(pair)
            winner, reason = 0, "mặc định"
            try:
                verdict = self._json(
                    role="judge",
                    messages=pair_messages(canon.facts, pair[0], pair[1], self.genre),
                    temperature=0.2,
                    max_tokens=400,
                    purpose="scene_pair",
                )
                answer = str(verdict.get("winner", "")).strip()
                if answer in ("1", "2"):
                    winner = int(answer) - 1
                    reason = str(verdict.get("reason", ""))
                else:
                    self.log(
                        "format_fallback", f"Cảnh {idx + 1}: giám khảo không chọn bản nào.", number
                    )
            except LlmFormatError:
                self.log(
                    "format_fallback", f"Cảnh {idx + 1}: giám khảo trả lời sai định dạng.", number
                )
            self.log(
                "scene_pick", f"Cảnh {idx + 1}: chọn bản {winner + 1}/2 — {reason[:300]}", number
            )
            picked = pair[winner]

        edited = _strip_delimiters(
            self._whole(
                role="editor",
                messages=edit_messages(picked, self.genre),
                temperature=0.4,
                max_tokens=SCENE_MAX_TOKENS,
                purpose="scene_edit",
            )
        )
        too_short = len(words(edited)) < 0.6 * len(words(picked))
        cut_off = ends_cleanly(picked) and not ends_cleanly(edited)
        if too_short or cut_off:
            self.log(
                "edit_rejected",
                f"Cảnh {idx + 1}: bản biên tập quá ngắn hoặc bị cắt dở, giữ bản gốc.",
                number,
            )
            edited = picked
        return edited

    def _two_drafts(self, messages: list[dict[str, str]]) -> tuple[str, str]:
        """Two drafts of one scene, at two temperatures. In parallel when asked: the calls are
        independent, each reserves its own budget, and the ledger orders them by purpose."""

        def draft(temperature: float, purpose: str) -> str:
            return self._whole(
                role="writer",
                messages=messages,
                temperature=temperature,
                max_tokens=SCENE_MAX_TOKENS,
                purpose=purpose,
            ).strip()

        if not self.parallel_drafts:
            return draft(0.95, "scene_a"), draft(0.75, "scene_b")
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(draft, 0.95, "scene_a")
            second = pool.submit(draft, 0.75, "scene_b")
            return first.result(), second.result()

    # ---------------------------------------------------------------- evaluation
    def _evaluate(
        self,
        body: str,
        scenes: list[str] | None,
        plan: dict[str, Any],
        canon: store.Canon,
        states: list[str] | None = None,
    ) -> tuple[list[Issue], dict[str, Any]]:
        _ = self.genre  # the genre's cliché list is in the gates from here on
        issues = hard_checks(
            body, scenes=scenes, expected_scenes=len(plan["scenes"]), cfg=self.gates
        )
        shown = SCENE_BREAK.join(scenes) if scenes else body
        check: dict[str, Any] = {}
        compact = False
        for attempt in range(JUDGE_ATTEMPTS):
            try:
                reply = self._json(
                    role="judge",
                    messages=check_messages(
                        canon.facts,
                        shown,
                        canon.threads,
                        compact=compact,
                        genre=self.genre,
                        plan=plan,
                        states=states,
                        scenes=len(scenes) if scenes else None,
                    ),
                    temperature=0.1,
                    max_tokens=CHECK_MAX_TOKENS,
                    purpose="chapter_check",
                )
                if not isinstance(reply.get("contradictions"), list):
                    # {} or a string would read as "nothing found": a review that never ran
                    raise LlmFormatError("chapter_check: thiếu danh sách mâu thuẫn")
                check = reply
                break
            except LlmFormatError as exc:
                # Asking the same question again gets the same cut-off answer: ask for less.
                compact = compact or isinstance(exc, LlmTruncated)
                self.log(
                    "judge_retry",
                    f"Giám khảo trả lời sai định dạng (lần {attempt + 1}/{JUDGE_ATTEMPTS}).",
                    plan["number"],
                )
        else:
            issues.append(
                Issue(JUDGE_FAILED, "Giám khảo không trả lời được; chưa thể kiểm duyệt.", True)
            )
        for item in check.get("contradictions") or []:
            if not isinstance(item, dict):
                continue
            severity = str(item.get("muc_do", "")).lower()
            heavy = severity.startswith("nặng") or severity.startswith("nang")
            scene = _scene_index(item.get("canh"), len(scenes) if scenes else 0)
            issues.append(
                Issue(
                    "contradiction", str(item.get("mo_ta", ""))[:300], blocking=heavy, scene=scene
                )
            )
        if check.get("hook") is False:
            issues.append(
                Issue("weak_hook", "Kết chương chưa gài móc.", blocking=self.gates.block_weak_hook)
            )
        issues.extend(self._score_issues(check))
        return issues, check

    def _score_issues(self, check: dict[str, Any]) -> list[Issue]:
        scores = _scores(check.get("diem"))
        check["diem"] = scores  # kept clean for the flags
        out: list[Issue] = []
        for key, value in scores.items():
            if value > self.gates.min_score:
                continue
            blocking = key not in SOFT_CRITERIA and (
                key != "moc_cuoi" or self.gates.block_weak_hook
            )
            out.append(
                Issue(f"score.{key}", f"Giám khảo chấm {CRITERIA[key]}: {value}/10.", blocking)
            )
        return out

    def _revise(self, bible: str, canon: store.Canon, body: str, issues: list[Issue]) -> str:
        text = _strip_delimiters(
            self._whole(
                role="writer",
                messages=revise_messages(
                    bible,
                    canon.facts,
                    body,
                    [f"{i.code}: {i.detail}" for i in issues],
                    self.genre,
                ),
                temperature=0.7,
                max_tokens=REVISE_MAX_TOKENS,
                purpose="revise",
            )
        )
        if len(words(text)) < 0.5 * len(words(body)) or not ends_cleanly(text):
            return ""  # too short or cut off mid-sentence: keep the previous version
        return text

    def _patch(
        self,
        bible: str,
        canon: store.Canon,
        scenes: list[str],
        issues: list[Issue],
        number: int,
    ) -> list[str] | None:
        """Rewrite only the scenes the judge named; None when a rewrite came back unusable."""
        out = list(scenes)
        for index in sorted({i.scene for i in issues if i.scene}):
            original = out[index - 1]
            text = _strip_delimiters(
                self._whole(
                    role="writer",
                    messages=patch_messages(
                        bible,
                        canon.facts,
                        "\n\n".join(out[: index - 1]),
                        original,
                        [f"{i.code}: {i.detail}" for i in issues if i.scene == index],
                        self.genre,
                    ),
                    temperature=0.7,
                    max_tokens=SCENE_MAX_TOKENS,
                    purpose="patch",
                )
            )
            if len(words(text)) < 0.6 * len(words(original)) or not ends_cleanly(text):
                self.log("patch_rejected", f"Cảnh {index}: bản sửa hỏng, sửa cả chương.", number)
                return None
            out[index - 1] = text
        return out

    def _polish(
        self,
        bible: str,
        plan: dict[str, Any],
        canon: store.Canon,
        scenes: list[str],
        states: list[str] | None = None,
    ) -> tuple[_Best, int]:
        body = "\n\n".join(scenes)
        current_scenes: list[str] | None = scenes
        best: _Best | None = None
        evaluations = 0
        for attempt in range(MAX_REVISIONS + 1):
            issues, check = self._evaluate(body, current_scenes, plan, canon, states)
            evaluations += 1
            score = sum(10 for i in issues if i.blocking) + len(issues)
            if best is None or score < best.score:
                best = _Best(score, body, issues, check)
            if not any(i.blocking for i in issues) or attempt == MAX_REVISIONS:
                break
            fixable = [i for i in issues if i.blocking and i.code != JUDGE_FAILED]
            if not fixable:
                break  # only the judge is missing: rewriting the text would not help
            if current_scenes is not None and all(i.scene for i in fixable):
                patched = self._patch(bible, canon, current_scenes, fixable, plan["number"])
                if patched is not None:
                    self.log(
                        "scene_patch",
                        f"Vòng sửa {attempt + 1} (chỉ sửa cảnh "
                        + ", ".join(str(n) for n in sorted({i.scene or 0 for i in fixable}))
                        + "): "
                        + "; ".join(i.code for i in fixable),
                        plan["number"],
                    )
                    current_scenes = patched
                    body = "\n\n".join(patched)
                    continue
            revised = self._revise(bible, canon, body, fixable)
            self.log(
                "revision",
                f"Vòng sửa {attempt + 1}: " + "; ".join(f"{i.code}" for i in issues if i.blocking),
                plan["number"],
            )
            if not revised:
                break
            body, current_scenes = revised, None
        assert best is not None
        return best, evaluations

    def _extract_json(self, body: str, known: list[str], *, compact: bool) -> dict[str, Any]:
        return self._json(
            role="judge",
            messages=extract_messages(body, known[-200:], compact=compact),
            temperature=0.1,
            max_tokens=EXTRACT_MAX_TOKENS,
            purpose="extract",
        )

    def _extract(self, number: int, best: _Best) -> dict[str, Any]:
        """What the chosen text establishes. Claims without a quote from it are dropped."""
        with self.sf() as session:
            known = [
                name
                for p in store.profiles(session, self.project_id, number)
                for name in (p.name, *p.aliases)
            ]
        try:
            try:
                raw = self._extract_json(best.body, known, compact=False)
            except LlmTruncated:
                # A long chapter's quotes can overrun the ceiling: ask once for fewer, shorter ones.
                self.log("extract_retry", "Bộ trích xuất bị cắt giữa chừng; thử lại gọn hơn.")
                raw = self._extract_json(best.body, known, compact=True)
        except LlmFormatError:
            best.issues.append(
                Issue("extract.schema_invalid", "Không trích được nội dung chương.", True)
            )
            return {}
        delta, dropped = verify_delta(raw, best.body, known)
        if dropped:
            best.issues.append(
                Issue("evidence.missing", f"{dropped} điều không có câu trích đúng, đã bỏ.", False)
            )
        best.issues.extend(self._state_issues(number, delta))
        return delta

    def _state_issues(self, number: int, delta: dict[str, Any]) -> list[Issue]:
        """A dead person acting, or a rank falling with no reason: the chapter is held."""
        new = [
            Claim(a["subject"], a["predicate"], a["value"], a.get("quote", ""), number)
            for a in delta.get("assertions") or []
        ]
        if not new:
            return []
        with self.sf() as session:
            claims, names = store.state_claims(session, self.project_id, number)
            project = session.get(WritingProject, self.project_id)
            bible = project.bible_md if project is not None else ""
        ladder = ladder_from_bible(bible or "", self.genre.ranks)
        found = check_states(latest_states(claims), new, ladder, names=names)
        return [Issue(f.code, f.detail, True) for f in found]

    # ------------------------------------------------------------------ chapter
    def write_chapter(self, number: int) -> ChapterResult:
        self.llm.chapter_number = number  # the ledger records which chapter each call served
        try:
            return self._write_chapter(number)
        finally:
            self.llm.chapter_number = None

    def _write_chapter(self, number: int) -> ChapterResult:
        with self.sf() as session:
            existing = store.get_chapter(session, self.project_id, number)
            if existing is not None:
                return ChapterResult(
                    number, existing.word_count, False, dict(existing.flags_json or {})
                )

        bible = self.ensure_bible()
        self.ensure_direction(number)
        plan = self.ensure_plan(number)
        with self.sf() as session:
            canon = store.canon_snapshot(session, self.project_id, number)
            drafts = store.scene_drafts(session, self.project_id, number)
            # The people this chapter's plan names come first, then their older facts, then the recent ones.
            mentioned = json.dumps(plan, ensure_ascii=False)
            known = store.profiles(session, self.project_id, number)
            notes = store.character_notes(session, self.project_id, number, mentioned, known=known)
            old_facts = store.pinned_facts(session, self.project_id, number, mentioned, known=known)
            canon = replace(canon, facts=[*notes, *old_facts, *canon.facts])
        states = notes

        scenes: list[str] = []
        for idx in range(len(plan["scenes"])):
            if idx in drafts:
                scenes.append(drafts[idx])
                continue
            text = self._write_scene(bible, plan, idx, canon, "\n\n".join(scenes))
            with self.sf() as session:
                store.save_scene_draft(
                    session, self.project_id, number, idx, text, lease=self.lease
                )
                session.commit()
            scenes.append(text)

        best, evaluations = self._polish(bible, plan, canon, scenes, states)
        knowledge = self._extract(number, best)
        flagged = any(i.blocking for i in best.issues)
        flags = {
            "issues": [i.to_dict() for i in best.issues],
            "accepted_with_flags": flagged,
            "evaluations": evaluations,
            "metrics": metrics(best.body, self.gates.cliche_list()),
            "genre": self.genre.key,
        }
        scores = _scores(best.check.get("diem"))
        if scores:
            flags["scores"] = scores  # clean integers only: the overview averages them in SQL
        opened, due = _threads_opened(best.check.get("threads_opened"))
        summary = str(best.check.get("summary") or best.body[:400]).strip()
        committed = dict(
            title=plan["title"],
            body=best.body,
            summary=summary,
            facts=best.check.get("new_facts"),
            threads_opened=opened,
            threads_closed=resolve_closed_threads(best.check.get("threads_closed"), canon.threads),
            flags=flags,
            knowledge=knowledge,
            thread_due=due,
        )
        with self.sf() as session:
            draft_id = store.save_draft(
                session,
                self.project_id,
                number,
                committed,
                status="HUMAN_REVIEW" if flagged else "REVIEWING",
                release_id=self.llm.release_id,
                lease=self.lease,
            )
            session.commit()
        if flagged:
            self.log(
                "chapter_held",
                "Giữ lại, không đưa vào canon: "
                + "; ".join(i.code for i in best.issues if i.blocking),
                number,
            )
            raise ChapterHeld(number, {**committed, "draft_id": str(draft_id)})
        with self.sf() as session:
            created = store.commit_chapter(
                session,
                project_id=self.project_id,
                number=number,
                lease=self.lease,
                draft_id=draft_id,
                **committed,
            )
        return ChapterResult(number, len(words(best.body)), created, flags)
