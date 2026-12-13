"""A measured trial of the writing harness: write a few chapters and report cost, quality and
consistency in one Markdown file.

    python -m nie_core.trial new --title "Thử nghiệm" --genre tien_hiep \
        --idea "..." --budget 0.8
    python -m nie_core.trial run <project_id> --chapters 3 [--here] [--offpeak-only]
    python -m nie_core.trial report <project_id> [--out data/trial/report.md]

``run`` queues a normal run, so the worker writes it exactly as in production; with ``--here``
this process writes it instead (stop the worker first, or the two race for the run). ``run``
never records a rights grant: sending a story to a provider needs the owner's own grant first
(``nie_core.rights_cli grant``). Nothing here prints the API key.
"""

from __future__ import annotations

import argparse
import sys
import time
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from nie_core.config import Settings, get_settings
from nie_core.db.models import (
    CanonThread,
    Chapter,
    DecisionLog,
    ModelInvocation,
    PlanningArtifact,
    WritingProject,
    WritingRun,
)
from nie_core.db.session import make_engine, make_session_factory
from nie_core.domain.enums import RunStatus
from nie_core.errors import NieError
from nie_core.llm.pricing import (
    CACHE_HIT_PRICES,
    DRY_RUN_PREFIX,
    OFFPEAK_FACTOR,
    cost_usd,
    is_peak,
    price_for,
)
from nie_core.llm.types import LlmFatalError
from nie_core.schemas.writing import BriefIn, WritingProjectCreate
from nie_core.services import writing as service
from nie_core.writing import store
from nie_core.writing.genres import genre_keys, get_genre
from nie_core.writing.prompts import CRITERIA

_DONE = {
    RunStatus.SUCCEEDED.value,
    RunStatus.FAILED.value,
    RunStatus.BUDGET_EXHAUSTED.value,
    RunStatus.CANCELLED.value,
    RunStatus.WAITING_FOR_INPUT.value,
}
_BILLED = ("OK", "OUTCOME_UNKNOWN")


def provider_host(settings: Settings) -> str | None:
    """The host stories are sent to, or None when nothing leaves the machine (mock)."""
    if settings.llm_provider == "mock":
        return None
    return urlparse(settings.llm_base_url).hostname or "unknown"


# ---------------------------------------------------------------------- report
@dataclass(frozen=True, slots=True)
class StepRow:
    purpose: str
    role: str
    model: str
    calls: int
    tokens_in: int
    cached: int
    tokens_out: int
    usd: float
    seconds: float


def _steps(session: Session, project_id: uuid.UUID) -> list[StepRow]:
    rows = session.execute(
        select(
            ModelInvocation.purpose,
            ModelInvocation.role,
            ModelInvocation.model_requested,
            func.count(),
            func.coalesce(func.sum(ModelInvocation.tokens_in), 0),
            func.coalesce(func.sum(ModelInvocation.tokens_in_cached), 0),
            func.coalesce(func.sum(ModelInvocation.tokens_out), 0),
            func.coalesce(func.sum(ModelInvocation.cost_usd), 0),
            func.coalesce(func.sum(ModelInvocation.latency_ms), 0),
        )
        .where(ModelInvocation.project_id == project_id, ModelInvocation.status.in_(_BILLED))
        .group_by(ModelInvocation.purpose, ModelInvocation.role, ModelInvocation.model_requested)
        .order_by(func.sum(ModelInvocation.cost_usd).desc())
    ).all()
    return [
        StepRow(
            purpose=r[0] or "(khác)",
            role=r[1],
            model=r[2],
            calls=int(r[3]),
            tokens_in=int(r[4]),
            cached=int(r[5]),
            tokens_out=int(r[6]),
            usd=float(r[7]),
            seconds=int(r[8]) / 1000,
        )
        for r in rows
    ]


def _per_chapter_cost(session: Session, project_id: uuid.UUID) -> dict[int | None, float]:
    rows = session.execute(
        select(ModelInvocation.chapter_number, func.coalesce(func.sum(ModelInvocation.cost_usd), 0))
        .where(ModelInvocation.project_id == project_id, ModelInvocation.status.in_(_BILLED))
        .group_by(ModelInvocation.chapter_number)
    ).all()
    return {n: float(usd) for n, usd in rows}


def _failed_calls(session: Session, project_id: uuid.UUID) -> Counter[str]:
    rows = session.execute(
        select(ModelInvocation.status, func.count())
        .where(ModelInvocation.project_id == project_id)
        .group_by(ModelInvocation.status)
    ).all()
    return Counter({status: int(n) for status, n in rows if status != "OK"})


def estimate_real_cost(steps: list[StepRow], settings: Settings) -> tuple[float, float]:
    """What a dry run's tokens would cost with the real models: (peak, off-peak), no cache."""
    peak = quiet = 0.0
    for s in steps:
        model = s.model.removeprefix(DRY_RUN_PREFIX)
        try:
            usd = cost_usd(s.tokens_in, s.tokens_out, price_for(model, settings))
        except LlmFatalError:
            continue  # a model with no known price: left out of the estimate
        peak += usd
        quiet += usd * (OFFPEAK_FACTOR if model in CACHE_HIT_PRICES else 1.0)
    return peak, quiet


def _fmt_usd(value: float) -> str:
    return f"{value:.4f}"


def build_report(session: Session, project_id: uuid.UUID, settings: Settings) -> str:
    """The trial in Markdown: what it cost, how good the judge found it, how consistent it is."""
    project = session.get(WritingProject, project_id)
    if project is None:
        raise NieError("Không có truyện này.")
    genre = get_genre(project.genre)
    chapters = session.scalars(
        select(Chapter).where(Chapter.project_id == project_id).order_by(Chapter.number)
    ).all()
    steps = _steps(session, project_id)
    total = sum(s.usd for s in steps)
    per_chapter = _per_chapter_cost(session, project_id)
    failed = _failed_calls(session, project_id)
    runs = session.scalars(
        select(WritingRun)
        .where(WritingRun.project_id == project_id)
        .order_by(WritingRun.created_at)
    ).all()
    decisions = Counter(
        session.scalars(select(DecisionLog.kind).where(DecisionLog.project_id == project_id))
    )
    threads = session.scalars(select(CanonThread).where(CanonThread.project_id == project_id)).all()
    artifacts = Counter(
        session.scalars(
            select(PlanningArtifact.kind).where(PlanningArtifact.project_id == project_id)
        )
    )
    outline = store.load_outline(session, project_id)

    lines: list[str] = []
    add = lines.append
    add(f"# Báo cáo viết thử: {project.title}")
    add("")
    add(f"- Mã truyện: `{project.id}`")
    add(f"- Thể loại: {genre.name} (`{genre.key}`)")
    add(f"- Chạy thử bằng model giả: {'có' if project.is_dry_run else 'không'}")
    add(
        f"- Model viết: `{settings.llm_model_writer}`; biên tập: "
        f"`{settings.llm_model_editor or settings.llm_model_writer}`; giám khảo: "
        f"`{settings.llm_model_judge}`"
    )
    add(f"- Lập lúc: {datetime.now(UTC):%Y-%m-%d %H:%M} UTC")
    for run in runs:
        add(
            f"- Lượt chạy tới chương {run.target_chapters}: `{run.status}`"
            + (f" ({run.error})" if run.error else "")
        )
    add("")

    words = [c.word_count for c in chapters]
    add("## Tóm tắt")
    add("")
    add(f"- Chương đã viết: {len(chapters)}; tổng {sum(words)} từ")
    if words:
        add(f"- Độ dài chương: ít nhất {min(words)}, nhiều nhất {max(words)} từ")
    add(f"- Tổng chi phí: **{_fmt_usd(total)} USD**")
    if chapters:
        add(
            f"- Chi phí trung bình mỗi chương (gồm phần dựng truyện): {_fmt_usd(total / len(chapters))} USD"
        )
    setup = per_chapter.get(None, 0.0)
    add(f"- Dựng truyện (đề tài, bible, dàn ý, kế hoạch không gắn chương): {_fmt_usd(setup)} USD")
    budget = (
        float(project.budget_usd) if project.budget_usd is not None else settings.llm_budget_usd
    )
    add(f"- Trần chi phí của truyện: {_fmt_usd(budget)} USD")
    if failed:
        add("- Lượt gọi không thành: " + ", ".join(f"{k} {v}" for k, v in sorted(failed.items())))
    if project.is_dry_run and steps:
        peak, quiet = estimate_real_cost(steps, settings)
        add(
            f"- Ước tính thô nếu chạy thật với cùng số token: {_fmt_usd(peak)} USD giờ cao điểm, "
            f"{_fmt_usd(quiet)} USD giờ thấp điểm (chưa tính cache; model giả đếm 3 ký tự là "
            "1 token, văn thật dài và bối cảnh thật dày hơn nên có thể cao hơn)"
        )
    add("")

    add("## Chi phí theo bước")
    add("")
    add("| Bước | Vai | Model | Lượt | Token vào | Trong đó cache | Token ra | USD | Giây |")
    add("|---|---|---|---:|---:|---:|---:|---:|---:|")
    for s in steps:
        add(
            f"| {s.purpose} | {s.role} | `{s.model}` | {s.calls} | {s.tokens_in} | {s.cached} | "
            f"{s.tokens_out} | {_fmt_usd(s.usd)} | {s.seconds:.0f} |"
        )
    tokens_in = sum(s.tokens_in for s in steps)
    cached = sum(s.cached for s in steps)
    if tokens_in:
        add("")
        add(f"Tỉ lệ token vào trúng cache: {cached / tokens_in:.0%}.")
    add("")

    add("## Từng chương")
    add("")
    header = "| Chương | Từ | USD | Lần chấm | Cờ | " + " | ".join(CRITERIA) + " |"
    add(header)
    add("|" + "---|" * (5 + len(CRITERIA)))
    sums: dict[str, list[int]] = defaultdict(list)
    issue_codes: Counter[str] = Counter()
    for c in chapters:
        flags: dict[str, Any] = dict(c.flags_json or {})
        scores = flags.get("scores") or {}
        for key in CRITERIA:
            if isinstance(scores.get(key), int):
                sums[key].append(scores[key])
        for issue in flags.get("issues") or []:
            issue_codes[str(issue.get("code"))] += 1
        flagged = "có" if flags.get("accepted_with_flags") else ""
        add(
            f"| {c.number} | {c.word_count} | {_fmt_usd(per_chapter.get(c.number, 0.0))} | "
            f"{flags.get('evaluations', '')} | {flagged} | "
            + " | ".join(str(scores.get(k, "")) for k in CRITERIA)
            + " |"
        )
    if sums:
        add("")
        add(
            "Điểm trung bình của giám khảo (1-10): "
            + ", ".join(f"{k} {sum(v) / len(v):.1f}" for k, v in sums.items())
            + "."
        )
    add("")

    add("## Độ nhất quán")
    add("")
    contradictions = sum(n for code, n in issue_codes.items() if code.startswith("contradiction"))
    state = sum(n for code, n in issue_codes.items() if code.startswith("state."))
    add(f"- Mâu thuẫn giám khảo còn ghi lại trong chương đã nhận: {contradictions}")
    add(f"- Lỗi trạng thái nhân vật (chết mà vẫn hành động, tụt cảnh giới): {state}")
    add(
        f"- Lần viết lại cả chương: {decisions.get('revision', 0)}; sửa riêng từng cảnh: "
        f"{decisions.get('scene_patch', 0)}"
    )
    add(f"- Chương bị giữ lại chờ quyết định: {decisions.get('chapter_held', 0)}")
    open_threads = [t for t in threads if t.closed_chapter is None]
    with_due = [t for t in threads if t.due_chapter is not None]
    add(
        f"- Tuyến truyện: mở {len(threads)}, còn treo {len(open_threads)}, có hạn trả "
        f"{len(with_due)}, quá hạn lâu {store.overdue_threads(session, project_id)}"
    )
    arcs = sum(len(v.get("arcs") or []) for v in (outline or {}).get("volumes") or [])
    add(f"- Dàn ý: {len((outline or {}).get('volumes') or [])} tập, {arcs} arc")
    add(
        f"- Tóm tắt giai đoạn đã lưu: {artifacts.get(store.ARC_SUMMARY, 0)} arc, "
        f"{artifacts.get(store.VOLUME_SUMMARY, 0)} tập"
    )
    if issue_codes:
        add(
            "- Mã cảnh báo gặp trong chương đã nhận: "
            + ", ".join(f"{k} ×{v}" for k, v in issue_codes.most_common())
        )
    add("")

    add("## Đọc thử")
    add("")
    for c in chapters[:3]:
        add(f"### Chương {c.number}: {c.title}")
        add("")
        add(c.body[:1500].strip() + ("…" if len(c.body) > 1500 else ""))
        add("")
    return "\n".join(lines).rstrip() + "\n"


# --------------------------------------------------------------------- commands
def cmd_new(sf: sessionmaker[Session], settings: Settings, args: argparse.Namespace) -> int:
    data = WritingProjectCreate(
        title=args.title,
        genre=args.genre,
        budget_usd=args.budget,
        brief=BriefIn(idea=args.idea or "", target_chapters=args.target_chapters),
    )
    with sf() as session:
        project = service.create_project(session, settings, data)
    print(f"Đã tạo truyện {project.id} ({get_genre(project.genre).name}).")
    print(f"Trần chi phí: {project.budget_usd} USD.")
    host = provider_host(settings)
    if host:
        print(f"Truyện sẽ gửi tới '{host}' chỉ khi chính chủ truyện ghi quyền (rights_cli grant).")
    return 0


def _wait(sf: sessionmaker[Session], run_id: uuid.UUID, timeout: float) -> str:
    deadline = time.monotonic() + timeout
    last = ""
    while time.monotonic() < deadline:
        with sf() as session:
            run = session.get(WritingRun, run_id)
            assert run is not None
            status = run.status
            written = session.scalar(
                select(func.count()).where(Chapter.project_id == run.project_id)
            )
        line = f"{status}: đã có {written} chương"
        if line != last:
            print(line, flush=True)
            last = line
        if status in _DONE:
            return status
        time.sleep(5)
    return "timeout"


def cmd_run(sf: sessionmaker[Session], settings: Settings, args: argparse.Namespace) -> int:
    peak = is_peak(datetime.now(UTC), settings.llm_peak_hours_utc)
    if args.offpeak_only and settings.llm_provider != "mock" and peak:
        print(
            "Đang giờ cao điểm của DeepSeek (giá gấp đôi). Chạy lại ngoài các khung giờ UTC "
            f"{settings.llm_peak_hours_utc} thứ Hai-thứ Sáu, hoặc bỏ --offpeak-only.",
            file=sys.stderr,
        )
        return 2
    with sf() as session:
        run = service.start_run(
            session, args.project_id, args.chapters, provider=provider_host(settings)
        )
    print(f"Đã xếp lượt chạy {run.id} tới chương {args.chapters}.")
    if args.here:
        from nie_core.writing.runner import claim_lease, execute_run

        claimed = claim_lease(sf, f"trial-{uuid.uuid4().hex[:6]}", settings.run_stale_seconds)
        if claimed is None or claimed[0] != run.id:
            print("Không nhận được lượt chạy: worker đã nhận trước. Bỏ --here.", file=sys.stderr)
            return 1
        execute_run(claimed[0], session_factory=sf, settings=settings, epoch=claimed[1])
        with sf() as session:
            status = session.get(WritingRun, run.id).status  # type: ignore[union-attr]
    else:
        status = _wait(sf, run.id, args.timeout)
    print(f"Kết thúc: {status}.")
    return cmd_report(sf, settings, args)


def cmd_report(sf: sessionmaker[Session], settings: Settings, args: argparse.Namespace) -> int:
    with sf() as session:
        text = build_report(session, args.project_id, settings)
    out = (
        Path(args.out) if args.out else Path(settings.data_root) / "trial" / f"{args.project_id}.md"
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print(f"Báo cáo: {out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="nie_core.trial")
    sub = parser.add_subparsers(dest="cmd", required=True)
    new = sub.add_parser("new", help="tạo truyện thử")
    new.add_argument("--title", required=True)
    new.add_argument("--genre", choices=genre_keys(), default="tien_hiep")
    new.add_argument("--idea", default="")
    new.add_argument("--budget", type=float, required=True, help="trần USD của truyện này")
    new.add_argument("--target-chapters", type=int, default=None)
    run = sub.add_parser("run", help="viết tới chương N rồi lập báo cáo")
    run.add_argument("project_id", type=uuid.UUID)
    run.add_argument("--chapters", type=int, required=True)
    run.add_argument("--here", action="store_true", help="viết trong tiến trình này")
    run.add_argument("--offpeak-only", action="store_true")
    run.add_argument("--timeout", type=float, default=3600)
    run.add_argument("--out")
    report = sub.add_parser("report", help="chỉ lập báo cáo")
    report.add_argument("project_id", type=uuid.UUID)
    report.add_argument("--out")
    args = parser.parse_args(argv)

    settings = get_settings()
    engine = make_engine(settings.database_url)
    sf = make_session_factory(engine)
    try:
        if args.cmd == "new":
            return cmd_new(sf, settings, args)
        if args.cmd == "run":
            return cmd_run(sf, settings, args)
        return cmd_report(sf, settings, args)
    except NieError as exc:
        print(exc.message, file=sys.stderr)
        return 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.exit(main())
