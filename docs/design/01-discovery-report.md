# 01 — Báo cáo Discovery (Phase A)

Ngày kiểm tra: 2026-12-10. NIE **không phải dự án trắng**: đã có ứng dụng FastAPI + PostgreSQL tự viết truyện và viết tiếp từ EPUB; lúc audit chưa có commit nào, cùng ngày đã có commit baseline và remote riêng tư (mục 4.1).
Ứng dụng có 10 lỗi nghiêm trọng (D1-D10); nặng nhất là gửi nội dung sách ra LLM bên ngoài mà không có cổng quyền, và chương lỗi vẫn vào canon.
Kiến trúc đề xuất vì vậy tiến hoá tại chỗ (`adr/ADR-013-evolve-app-in-place.md`) và sửa an toàn trước khi thêm tính năng.

Nhãn: [VERIFIED] thấy trong code/lệnh/URL; [ASSUMPTION]; [PROPOSAL]; [OPEN] chờ chủ dự án quyết (OD-nn).
Viết tắt đường dẫn: PACK = `Downloads\...\NIE-Evolutionary-Harness-Design-Pack`; APP = `Documents\novel-intelligence-engine`. Đường dẫn code dưới đây tính từ gốc APP; `engine.py`, `store.py`, `runner.py`, `prompts.py`, `gates.py` không ghi thư mục là thuộc `packages/nie_core/writing/`.

## 1. Phạm vi kiểm tra

### 1.1 Đã kiểm tra

| Đối tượng | Cách kiểm tra |
|---|---|
| PACK: `CLAUDE.md`, `README.md`, `CHANGELOG.md`, `docs/00-17`, `docs/adr`, `docs/specs/*.json` | Đọc |
| APP: code trong `apps/`, `packages/`, `workers/`, `migrations/` | Đọc; các dẫn chứng D1-D10 được mở lại trong source khi viết tài liệu này |
| APP: `tests/` | Đếm hàm test, đọc các test liên quan D2/D3/D4 |
| APP: `docs/adr`, `docs/architecture`, `README.md`, runbook, `docs/spec/00_EXISTING_REPOS_AUDIT.md`, `Dockerfile`, `docker-compose.yml`, `pyproject.toml`, `.gitignore` | Đọc |
| Trạng thái Git của APP | `git status`, `git log`, `git remote -v` (chỉ đọc) |
| `Documents\nie-prototype` | Đọc `README.md`, đếm dòng (`llm.py` 114, `pipeline.py` 316): script thử viết cảnh, không có DB; không đọc code |
| `Downloads\NIE_CLAUDE_IMPLEMENTATION_PACK` | Liệt kê file: blueprint, spec viết tự động, repo audit; bản sao đã ở `APP\docs\spec` |
| 3 repo upstream | Đọc qua `gh api`, không clone, không chạy |
| Jev, DeepSeek | Tài liệu web công khai |

### 1.2 Không kiểm tra / không chạy

| Đối tượng | Lý do / hệ quả |
|---|---|
| `.env`, mọi thứ dưới `data/`, mọi `*.epub` | Cấm mở. Không biết DB/đĩa đang chứa gì ngoài việc có một sách đã được import và không có hồ sơ quyền |
| Integration test | Cần PostgreSQL; Docker daemon không chạy lúc kiểm. Mọi hành vi phụ thuộc DB (D2, D4, D7) kết luận từ đọc code |
| Chạy app, gọi LLM, gọi Jev | Không làm: tốn tiền và gửi dữ liệu ra ngoài |
| `docs/images/*.png`, `docs/implementation/AUTONOMOUS_WRITING_WORKSPACE_AUDIT.md`, nội dung hướng dẫn sử dụng, `uv.lock` | Chưa đọc. Ảnh chụp màn hình **có thể** chứa văn bản sách: phải xem trước khi đẩy lên remote |
| Lỗ hổng dependency (`pip-audit`...) | Chưa quét |

## 2. Môi trường

| Hạng mục | Giá trị [VERIFIED, 2026-12-10] | Hệ quả thiết kế |
|---|---|---|
| OS | Windows 11 Pro 10.0.26300 | Dev qua PowerShell; runtime trong container Linux |
| CPU / RAM | i7-10610U 4C/8T; 15,6 GB (4,8 GB trống lúc kiểm) | Tổng memory limit phải nhỏ; không chạy experiment song song production nặng |
| GPU | Chỉ Intel UHD | Không chạy model local |
| Đĩa C: | 169,7 GB trống | Đủ cho artifact + backup cục bộ; backup thật phải sang đĩa khác |
| Công cụ | git 2.56.1; node 26.13.0; pnpm 11.18.0; python 3.14.6; uv 0.12.5; docker 29.7.2 (daemon **không chạy**); gh 2.97.0 đã đăng nhập; không có `psql` | Truy vấn DB qua `docker compose exec` |
| Python trong image | `python:3.13-slim` (`Dockerfile:1`), `requires-python >=3.12` (`pyproject.toml`) | Host 3.14 khác image 3.13: CI/test chuẩn phải chạy cùng phiên bản image [PROPOSAL] |
| RAM của Docker VM | Khoảng 7,6 GB theo `docs/architecture/ARCHITECTURE.md:76` | Số của tài liệu cũ, chưa đo lại |

## 3. Nội dung thư mục PROJ

- Không phải Git repository.
- `NIE-Evolutionary-Harness-Design-Pack/`: bản brief (68 dòng README, 154 dòng CLAUDE.md, 18 tài liệu, 6 ADR "Proposed", 3 JSON Schema).
- **Một file sách EPUB (khoảng 44,7 MB) nằm cạnh PACK.** Không mở. Tên file gợi ý là toàn văn một tiểu thuyết; không có hồ sơ quyền. **Không được commit hay đẩy lên bất kỳ remote nào.** [PROPOSAL] Repo chứa `design/` phải có `.gitignore` chặn `*.epub` và chỉ `git add design/` theo đường dẫn tường minh.
- `design/`: đầu ra của đợt này.

## 4. Hiện trạng APP

### 4.1 Repository

[VERIFIED, lúc audit 2026-12-10] Nhánh `main`, **0 commit**, không có remote; 136 file untracked không bị ignore; không có thư mục CI. `.gitignore` loại `.env`, `.env.*` (trừ example) và `data/*` (trừ `.gitkeep`).

[VERIFIED, kiểm lại sau đó cùng ngày bằng `git log`, `git status`, `git remote`, `git ls-files docs`] `main` có hai commit (`72df828` baseline, gồm cả bản nháp `docs/design/`; `7e58b25`), theo dõi `origin/main`, working tree sạch. Remote là riêng tư theo ghi nhận của bên điều phối. P0 còn lại: backup, restore drill và integration test (`15-implementation-roadmap.md`). Số dòng và số test trong báo cáo này là của lần audit, chưa đếm lại sau các commit.

Quy mô: 4.935 dòng Python trong `apps/`, `packages/`, `workers/`; 2.854 dòng trong `tests/` (đếm `wc -l`).

### 4.2 Module map

| Khu vực | File chính (số dòng) | Vai trò hiện tại | Đích |
|---|---|---|---|
| API | `apps/api/src/nie_api/main.py` (164), `routers/{health,projects,writing}.py`, `static/reader.html` (189) | FastAPI, security headers, TrustedHost, UI một trang | Giữ, mở rộng |
| Nền | `config.py` (134), `logging.py` (110), `health.py` (96), `errors.py` (35), `db/` | Cấu hình, log có redaction, session | `platform` |
| Domain/service | `domain/enums.py`, `schemas/`, `services/{projects,writing}.py` | CRUD và use case | `projects` |
| LLM | `llm/{types,openai_compat,budget,pricing,factory,mock}.py` | Một adapter OpenAI-compatible, budget guard, mock | `gateway` |
| Viết | `writing/engine.py` (508), `store.py` (321), `runner.py` (227), `prompts.py` (201), `gates.py` (172) | Toàn bộ pipeline, canon, run loop | `writing`, `canon`, `retrieval`, `evaluation`, `workflow`, `releases` |
| Nguồn | `source/{epub,importer,study,prompts,cli}.py` | Đọc EPUB, nghiên cứu sách, bible tiếp nối | `sources`, `knowledge` |
| Worker | `workers/src/nie_worker/main.py` (165) | Heartbeat + vòng claim run | `workflow` |
| Migration | `migrations/versions/0001-0004` | 15 bảng ứng dụng | Giữ, thêm revision |
| Rỗng | `prompts/`, `configs/`, `apps/web/`, `tests/evaluation/` | Chỉ `.gitkeep`/`__init__.py` | Điền dần |

Quy tắc module và ánh xạ hiện tại → đích: `03-c4-architecture.md`.

### 4.3 Luồng viết (Original)

```mermaid
sequenceDiagram
  participant U as Reader UI
  participant API as API
  participant DB as PostgreSQL
  participant W as Worker
  participant L as LLM ngoài
  U->>API: POST /writing/projects/{id}/runs
  API->>DB: INSERT writing_runs (queued)
  W->>DB: claim_run (FOR UPDATE SKIP LOCKED)
  loop mỗi chương
    W->>L: premise, bible, plan theo lô 5 chương
    loop mỗi cảnh
      W->>L: 2 bản nháp, giám khảo chọn, editor
      W->>DB: upsert scene_drafts
    end
    W->>L: kiểm tra chương, tối đa 2 lần viết lại
    W->>DB: commit_chapter (chapters, canon_facts, canon_threads)
  end
  W->>DB: run succeeded / failed / budget_exhausted / cancelled
```

Dẫn chứng: `services/writing.py:167-184`; `runner.py:40-69,128-227`; `engine.py:190-286,289-366,420-508`; `store.py:244-321`.

### 4.4 Luồng viết tiếp (chỉ có CLI)

```mermaid
flowchart TD
  A["python -m nie_core.source.cli book.epub"] --> B["import_epub: hash, parse, source_chapters, copy vào data/originals"]
  B --> C["create_continuation: first_chapter = last + 1"]
  C --> D{"--chapters N > 0 ?"}
  D -- "có" --> E["start_run"]
  E --> F["worker: SourceStudy gửi toàn văn các chương tới LLM ngoài"]
  F --> G["note, arc digest, source bible, canon_facts + canon_threads"]
  G --> H["pipeline viết như Original"]
```

Dẫn chứng: `source/cli.py:39-54`; `source/importer.py:36-92,95-131`; `source/study.py:283-354`. Không có upload API. Không có bước nào kiểm quyền. `README.md` và ADR-012 nói việc phân tích truyện có sẵn bị hoãn, nhưng đường này đã được cài đặt và **không ADR, tài liệu kiến trúc hay runbook nào mô tả**.

### 4.5 Schema database hiện tại

Extension: `vector`, `pg_trgm` (`migrations/versions/0001_foundation.py:19-20`). Không cột `vector` nào được dùng. Chưa cài `unaccent`.

| Bảng (migration) | Cột đáng chú ý | Khoá/ràng buộc |
|---|---|---|
| `novel_projects` (0001) | `slug`, `title`, `primary_language`, `status`, `settings_json` | unique `slug` |
| `novel_sources` (0001) | `novel_id`, `source_type`, `language`, `authority_rank` | unique (`novel_id`,`source_name`) |
| `source_revisions` (0001) | `file_path`, `file_sha256`, `file_size_bytes`, `ingestion_status`, `parser_version` | unique (`source_id`,`file_sha256`) |
| `source_chapters` (0004) | `revision_id`, `number`, `volume`, `title`, `body`, `word_count` | PK (`revision_id`,`number`) |
| `source_notes` (0004) | `level`, `first_chapter`, `last_chapter`, `model`, `data_json` | PK gồm cả `model`; không có prompt version |
| `writing_projects` (0002, 0003, 0004) | `genre` (mặc định `tien_hiep`), `language`, `brief_json`, `bible_md`, `chosen_premise_json`, `budget_usd` null, `source_revision_id`, `first_chapter` | FK `source_revision_id` RESTRICT |
| `writing_runs` (0002) | `status`, `target_chapters`, `cancel_requested`, `worker_id`, `heartbeat_at` | partial unique `project_id` khi `queued`/`running` (`0002_writing.py:195-201`) |
| `chapter_plans` (0002) | `number`, `scenes_json` | unique (`project_id`,`number`) |
| `scene_drafts` (0002) | `chapter_number`, `scene_index`, `text` | PK ba cột; bị xoá khi commit |
| `chapters` (0002) | `body`, `summary`, `flags_json` | unique (`project_id`,`number`) |
| `canon_facts` (0002) | `fact` (text tự do), `source_chapter` | không evidence, status, branch |
| `canon_threads` (0002) | `thread`, `opened_chapter`, `closed_chapter` | |
| `llm_usage` (0002) | `role`, `model`, `purpose`, `tokens_in/out`, `usd` | |
| `decision_log` (0002) | `chapter_number`, `kind`, `detail` | |
| `worker_heartbeats` (0001) | `worker_id`, `last_seen_at`, `info_json` | |

Máy trạng thái run hiện tại (`domain/enums.py`): `queued → running → succeeded | failed | budget_exhausted | cancelled`; `running → queued` khi worker dừng êm. Đích: `12-workflow-state-machines.md`.

### 4.6 Năng lực theo yêu cầu Discovery

| Hạng mục | Hiện trạng |
|---|---|
| Model adapter | `complete(model, messages, temperature, max_tokens)` trả text + token (`llm/types.py:45-53`). Một adapter thật; không JSON mode, `finish_reason`, seed, request id, embedding. Gửi tham số `thinking` riêng của DeepSeek, mặc định `disabled` (`config.py:73-75`; `env_ignore_empty=True` ở `config.py:34` khiến không tắt được tham số này qua biến rỗng) |
| Prompt | Chuỗi inline trong hai file `prompts.py`; không version |
| Retrieval/memory | Cửa sổ cố định: 25 tóm tắt, 120 fact, 60 thread, 800-2.500 ký tự đuôi (`store.py:79-150`). Không search |
| Evaluation | Gate code (`gates.py:73-136`) + judge LLM; so cặp ẩn danh có xáo thứ tự (`engine.py:320-346`, nên giữ). Không rubric version, benchmark, experiment, human review |
| Observability | Log JSON có redaction, `X-Request-ID`, `llm_usage`, `decision_log`. Không trace theo run/step, không latency model |
| Bảo mật | Không auth; compose bind `127.0.0.1` (`docker-compose.yml:48,64,86`), TrustedHost (`apps/api/src/nie_api/main.py:99`), CSP cho reader. `Dockerfile:32` bind `0.0.0.0` nên `docker run -p` thủ công sẽ lộ. Engine DB không đặt `hide_parameters` (`db/session.py:17-28`) trong khi có `logger.exception` (`workers/src/nie_worker/main.py:136`, API `main.py:136`): lỗi DB **có thể** đưa nội dung chương vào log [ASSUMPTION, chưa tái hiện] |
| Frontend | `static/reader.html`; React chỉ là kế hoạch |
| Triển khai | Compose: `postgres` (limit 2.560 MB), `redis` (256 MB), `migrate`, `api` (768 MB), `worker` (2 GB) |
| Redis | Chỉ dùng cho health check (`health.py:36-42`), nhưng readiness vẫn bắt buộc Redis (`health.py:96`). Semaphore Redis trong ADR-010 chưa có |
| CI | Không có |

## 5. Lỗi nghiêm trọng D1-D10

Mọi mục dưới đây đã được **mở lại trong source** và khớp với báo cáo audit. "Đã tái hiện" nghĩa là có chạy; còn lại là kết luận từ đọc code.

| ID | Lỗi | Bằng chứng | Tác động | Kiểm lại | Phase sửa |
|---|---|---|---|---|---|
| D1 | Không có cổng quyền nào. CLI import tạo dự án viết tiếp và worker gửi nội dung sách tới LLM ngoài | `source/cli.py:41-53`; `source/study.py:188,218` → `llm/budget.py:98` → `llm/openai_compat.py:68`; endpoint mặc định `config.py:62`; 2.500 ký tự cuối sách vào prompt (`store.py:29,136-143`) + mẫu văn 500 từ (`study.py:308`). `external_content_allowed` (`schemas/projects.py:21`) không được đọc ở bất kỳ code chạy nào (grep: ngoài định nghĩa chỉ xuất hiện trong `tests/integration/test_projects_api.py`), trong khi `README.md:66`, `ARCHITECTURE.md:72`, `docs/adr/ADR-004-api-first-models.md:15` nói truyền dữ liệu là opt-in | Rủi ro bản quyền và riêng tư; tài liệu hứa điều code không làm | Đọc code | P1 |
| D2 | Chương không qua kiểm vẫn vào canon với `accepted_with_flags`, kèm fact và thread | `engine.py:477-499`; test khẳng định hành vi này `tests/integration/test_writing_engine.py:177-186`; ADR-012:21-23 cố ý, ADR-011:11-12 ("hard gates passed", "override") nói ngược lại | Canon nhiễm lỗi vĩnh viễn: không có reject/rollback, `write_chapter` trả về sớm nếu chương đã tồn tại (`engine.py:453-458`) | Đọc code + test | P1 |
| D3 | Giám khảo fail-open: JSON hỏng 2 lần → không mâu thuẫn, không fact mới, tóm tắt = 400 ký tự đầu, chương không bị cờ | `engine.py:379-393,485`; chỉ mức "nặng"/"nang" mới chặn (`engine.py:397-399`); sau viết lại bỏ gate theo cảnh (`engine.py:447`) | Lỗi hạ tầng biến thành "đạt" | Đọc code; test `test_writing_engine.py:189-198` khẳng định pipeline không dừng | P1 |
| D4 | Run mồ côi có thể `running` mãi: heartbeat cập nhật mọi run của worker id, kể cả run không còn được thực thi | `workers/src/nie_worker/main.py:55-67,79-83,133-138`; id = hostname-pid (`:30-31`); handler retry cần DB (`runner.py:221`); cancel chỉ đặt cờ khi heartbeat còn mới (`services/writing.py:207-219`) | Dự án bị khoá (partial unique index). Trái `WRITING_RUNBOOK.md:59-63`. Test `test_review_runner.py:192` không bắt được vì heartbeat 10 s không kịp chạy | Đọc code | P1 |
| D5 | Canon = câu text + số chương; không evidence, branch, status, hiệu lực. Fact nguồn bị đẩy khỏi cửa sổ 120 trước tiên | `db/models/writing.py:137-148`; `store.py:86,94-99`; `study.py:341-350` (fact nguồn gắn `source_chapter = first - 1`) | Sau 40 fact mới bắt đầu mất fact nguồn, sau 120 mất hết; trái ADR-006/007 "Accepted" và ADR-011 (không trộn canon nguồn/sinh) | Đọc code | P3 |
| D6 | Budget kiểm-rồi-ghi, không giữ chỗ; lệnh gọi bị tính tiền có thể không được ghi | `llm/budget.py:82-114`; `llm/openai_compat.py:65-95` (thử 4 lần, chỉ ghi khi thành công); study chạy song song (`study.py:223-234`) | Trần 5 USD không cứng | Đọc code | P1 |
| D7 | Không fencing giữa worker: heartbeat, `_finish`, `_release` cập nhật theo run id, không kiểm chủ sở hữu | `runner.py:79-125`; `commit_chapter` cũng không kiểm (`store.py:244-321`) | Worker bị thay vẫn ghi tiếp: tiêu tiền đôi, ghi đè draft/trạng thái; chỉ chống được commit chương đôi | Đọc code | P1 |
| D8 | Chương EPUB khoá theo số, sách đánh số lại theo quyển bị **mất chương âm thầm** | `source/epub.py:108-131`; PK (`revision_id`,`number`) | Phân tích thiếu dữ liệu mà không báo | **Đã tái hiện** bằng EPUB giả lập tự tạo trong scratchpad (2 tài liệu "Quyển 1/2, Chương 1" → giữ 1) | P1 |
| D9 | Chạy thử `mock` ghi bible, plan, chương, fact rác vĩnh viễn vào dự án thật; lần chạy thật sau dùng lại | `llm/factory.py:12`; `engine.py:250-257`; chỉ study note (`study.py:139`) và giá (`budget.py:49-52`) được tách; `WRITING_RUNBOOK.md:29-32` không cảnh báo | Hỏng canon của dự án thật | Đọc code | P1 |
| D10 | Không có hồ sơ tái lập (prompt version, tham số, latency, model version trả về); prompt inline, thể loại gắn cứng; văn bản sách nối thẳng vào prompt không cô lập | `db/models/writing.py:65-78`; `prompts.py:12-18,50`; `source/prompts.py:80` (thuật ngữ riêng của một tiểu thuyết); `source/prompts.py:8-12,22-36` (chỉ một câu system chống injection); `<<<HẾT>>>` không escape | Không chẩn đoán được hồi quy; prompt injection từ sách có thể lái giám khảo và canon | Đọc code | P2 (injection: P1-P2) |

### 5.1 Phát hiện khác (không đánh số)

- Một model giá override (`NIE_LLM_PRICE_IN/OUT`) áp cho mọi model kể cả judge (`llm/pricing.py:14-19` và `price_for`).
- Judge và writer trùng model chỉ bị ghi log (`runner.py:180-181`).
- Các setting `max_deep_reasoning_jobs`, `max_extraction_workers`, `max_parser_workers`, `max_active_analysis_projects` khai báo nhưng không dùng.
- `reader.html` chỉ dùng `textContent`; chưa thấy XSS. POST cancel không body có thể bị gọi cross-site nếu biết UUID dự án (mức thấp).

## 6. Kết quả test

| Bộ | Kết quả | Ghi chú |
|---|---|---|
| Unit (`tests/unit`, 8 file) | `125 passed, 1 warning` [VERIFIED, agent audit chạy ngày 2026-12-10; không chạy lại khi viết tài liệu này] | Warning: deprecation của Starlette/httpx |
| Integration (`tests/integration`, 12 file, khoảng 130 hàm test) | **Chưa chạy** | Cần PostgreSQL |
| Evaluation | Không có | |
| Lint/type (`ruff`, `mypy`) | Chưa chạy | Cấu hình có trong `pyproject.toml` |

Lỗ hổng test: không có test rights/consent, fail-closed, fencing, run mồ côi thật, budget cạnh tranh, leakage ranh giới chương.

## 7. Tài liệu và quyết định hiện có

| Nguồn | Nội dung | Giá trị hiện tại |
|---|---|---|
| APP `docs/adr/ADR-001..012` | 12 ADR "Accepted" 2026-12-06 | Còn dùng phần lớn; trạng thái từng cái: `adr/README.md`. Một số claim chưa cài đặt (gateway, adapter Anthropic, semaphore Redis, evidence, invocation record) |
| APP `docs/architecture/ARCHITECTURE.md` | Baseline phase 0 | Mô tả nhiều thứ chưa có; mục lục ADR thiếu 012 |
| APP `docs/spec/` | Blueprint + 7 file spec viết tự động + repo audit | Vẫn là nguồn yêu cầu bổ sung (mục 8.2) |
| APP `docs/operations/WRITING_RUNBOOK.md` | Vận hành | Đoạn recovery sai khi gặp D4 |
| PACK | Brief mới + 6 ADR "Proposed" | Nguồn yêu cầu chính của đợt này |
| `Documents\nie-prototype` | Script thử | Tham khảo, không đưa vào kiến trúc |

## 8. Xung đột PACK ↔ APP

### 8.1 Bảng xung đột và hướng xử lý

| # | Chủ đề | APP / spec cũ | PACK | Xử lý | Mức |
|---|---|---|---|---|---|
| 1 | Phê duyệt | Tự chủ hoàn toàn mặc định (ADR-011, ADR-012) | Chỉ ACCEPTED có phê duyệt mới commit | Chính sách theo branch; ADR-015; OD-01 | BLOCKER |
| 2 | Bản nháp lỗi | Commit kèm cờ | Draft lỗi không bao giờ cập nhật canon | Bất biến fail-closed; ADR-015 | BLOCKER |
| 3 | Quyền | Không có | Mặc định từ chối, có cơ sở/hạn/thu hồi | ADR-016; OD-02 | BLOCKER |
| 4 | Mô hình dự án | `novel_projects` (nguồn) và `writing_projects` tách rời; 3 `creation_type` | Một Project + mode + canon branch | Giữ tên bảng, thêm mode/branch; ADR-014 | HIGH |
| 5 | Từ vựng canon | confirmed/inferred/hypothesis/rejected; PROPOSED/COMMITTED/... | `SOURCE_*`, `CONTINUATION_*`, `USER_OVERRIDE` | Ba trục `origin`, `epistemic_status`, `lifecycle`; ADR-014, ADR-021 | HIGH |
| 6 | Workflow runtime | LangGraph + Redis (blueprint) → thực tế PostgreSQL (ADR-010) | Để mở | Giữ PostgreSQL; ADR-017 | MEDIUM |
| 7 | Trạng thái job/draft | PAUSED, QUALITY_BLOCKED, BUDGET_BLOCKED... | Thiếu PAUSED/blocked | Một bộ trạng thái; `12-workflow-state-machines.md` | MEDIUM |
| 8 | Đánh giá | Điểm trọng số 1-10, ngưỡng 8.0 | Vector metric, cần người đọc | Điểm chỉ để triage; `11-evaluation-and-human-benchmark.md` | HIGH |
| 9 | Model gateway | Một `LLMGateway`/một `complete()` | Port tách theo năng lực | `08-model-gateway-and-decision-interface.md`; ADR-020 | MEDIUM |
| 10 | Evolution | Không có | Engine đầy đủ | Configuration-only trước; ADR-019 | HIGH |
| 11 | Ngân sách | Một trần 5 USD cho tất cả | Cần experiment, holdout, nghiên cứu người đọc | Tách budget; OD-04 | HIGH |
| 12 | Auth/tenancy | Local, không auth | Cô lập, kiểm soát truy cập | Một người dùng, localhost; bắt token nếu bind ngoài loopback; `13-security-rights-and-data-flow.md` | LOW |
| 13 | Roadmap | Knowledge-first rồi viết (blueprint), viết trước (ADR-012) | Phase 0-6, knowledge trước writing | Re-baseline trên code có sẵn, sửa an toàn trước; `15-implementation-roadmap.md` | HIGH |
| 14 | Thể loại/ngôn ngữ | Yêu cầu trung lập nhưng code gắn `tien_hiep`/`vi` | Không hard-code | Genre profile; OD-11 | MEDIUM |
| 15 | Cài đặt tài liệu | ADR-001..012 sẵn có | PACK đánh số ADR từ 001 và bảo giải nén vào gốc repo | Không giải nén đè; ADR mới từ 013; OD-10 | HIGH |
| 16 | Quy tắc "không commit/push" | | `PACK\CLAUDE.md` mục 1 và mission chỉ thiết kế | Yêu cầu của chủ dự án đợt này (đẩy tài liệu lên GitHub) do bên điều phối thực hiện; agent này không commit/push | — |

### 8.2 Yêu cầu cũ mà PACK bỏ sót, thiết kế này giữ lại

Kế hoạch cuốn chiếu 3-8 chương; hợp đồng chương có reveal bắt buộc/cấm; mỗi cảnh phải thay đổi điều gì đó; giới hạn số vòng sửa; revision brief có `preserve`/`must_not_change`; tiêu chí hoàn thành truyện (số chương không phải tiêu chí); decision ledger; retcon bằng branch mới; stance tri thức nhân vật; commit nguyên tử có kiểm snapshot cũ; không gộp alias chỉ vì tên giống; leakage test theo `chapter_cutoff`; tối đa 1 lần repair JSON; budget giữ chỗ trước gọi; localhost + Host allow-list; restore có thử, không `down -v`; không tự xuất bản; không bắt chước đúng giọng tác giả được nêu tên; ca continuity gieo sẵn và test end-to-end. (Nguồn: blueprint và spec 00-07 trong `APP\docs\spec`.)

## 9. Lỗ hổng bên trong PACK

| # | Lỗ hổng | Nơi |
|---|---|---|
| 1 | Phê duyệt vừa bắt buộc vừa "if configured" | 03, 05, 06, 11 §3 so với 11 §5 |
| 2 | Vòng đời draft tuyến tính: không có đường đạt bỏ qua revision, không re-review, không giới hạn vòng sửa, không FAILED | 11 §3 |
| 3 | Trạng thái job thiếu PAUSED/blocked; PARTIAL có terminal không | 11 §2 |
| 4 | Vòng đời candidate thiếu revise, archive, fail/cancel, PROMOTED → ROLLED_BACK | 11 §4 so với 01, 08, 16 |
| 5 | Thứ tự promote mâu thuẫn (auto-promote trước canary và ngược lại) | 08 §2, 11 §4 |
| 6 | Danh sách cần phê duyệt ở 11 §5 thiếu Level 2/3, rights, data schema so với 08 §7 | 08, 11 |
| 7 | Đặt tên branch theo edition trong khi ranh giới theo revision; `original:<project-id>` chỉ cho một branch; fact nguồn vừa `branch_id` null vừa có branch nguồn | 05 §2, §5 |
| 8 | Canon class không bao Original, HYPOTHESIS, REJECTED, SUPERSEDED; `epistemic_status`/`review_status` không có giá trị | 04 §6, 05 §2 |
| 9 | Trạng thái quyền thiếu EXPIRED; chính sách giữ khi REVOKED chưa định nghĩa | 04, 13 |
| 10 | Viết cần reviewer độc lập ở Phase 3 nhưng AI evaluation ở Phase 4; test backup là acceptance nhưng không thuộc phase | 16 |
| 11 | Mô hình dữ liệu thiếu context snapshot, consent, user feedback, retcon, failure taxonomy | 12 |
| 12 | `agent-task-envelope.schema.json`: `data_policy`, `idempotency_key` không bắt buộc; budget cho phép null (không trần); `EVOLUTION_INTERNAL` là mode thứ ba trái "đúng hai mode"; thiếu deadline, retry; không có schema kết quả | `docs/specs` |
| 13 | `harness-release-manifest.schema.json`: `model_routing` là object trống cũng hợp lệ; thiếu module version, tham số sinh, extraction schema, change level; `additionalProperties:false` chặn trường candidate | `docs/specs` |
| 14 | `typed-decision.schema.json`: không typing theo `outcome.type`; thiếu input hash, rubric version, cost, task id | `docs/specs` |
| 15 | PACK không biết code đã tồn tại | `CLAUDE.md` PACK |

Schema thay thế (v2/v1) được thiết kế trong `design/specs/`; schema của PACK không sửa.

## 10. Upstream (tóm tắt)

| Repo | Nhãn | Lý do chính |
|---|---|---|
| `myboker/MyNovel` | REJECT | File LICENSE là AGPL-3.0 nhưng README ghi GPL-3.0; 1 commit; không test |
| `SHREE167/storycanon` | REFERENCE ONLY | MIT; tên toàn chữ Hán bị gộp thành "unnamed"; tri thức chương sau lọt vào chương trước |
| `XTmingyue/harnessNovel` | REFERENCE ONLY | GPL-3.0; lưu file; không test |

Không có FORK hay ADOPT MODULE. Bảng đầy đủ kèm bằng chứng và danh sách repo từ audit cũ: `02-repository-and-technology-decisions.md` mục 3.

## 11. Jev và DeepSeek

Truy cập 2026-12-10. Trang web được đọc qua công cụ tóm tắt, nên phải đọc lại nguyên văn trước khi dựa vào câu chữ pháp lý.

### 11.1 Jev (TypeSafe AI, "System One")

| Phát hiện | Độ tin cậy |
|---|---|
| `POST https://api.typesafe.ai/v1/systemone`; loại câu hỏi `noul`, `choice`, `score`, `box`; không có trường abstain (https://api.typesafe.ai/openapi.json) | Cao (OpenAPI của vendor) |
| `confidence` đo độ tập trung phân phối, không phải xác suất đúng (https://docs.typesafe.ai/confidence.md) | Cao |
| Điểm yếu vendor tự nêu: số học, ngày tháng, phủ định, suy luận nhiều bước, prompt injection, thiên vị lựa chọn đầu (https://docs.typesafe.ai/model-jaggedness.md) | Cao |
| 0,042 USD/1M token vào; ghim `jev-1.14.0`; alias di chuyển (https://docs.typesafe.ai/models) | Cao tại ngày đọc |
| Host ở Mỹ, không thời hạn lưu cố định, cam kết không train trên input (https://typesafe.ai/legal/privacy-policy) | Trung bình (điều khoản có thể đổi) |
| Không có danh sách ngôn ngữ chính thức; early access từ 2026-09 | Cao |
| Số liệu tiếng Việt/Trung từ preprint bên thứ ba (arXiv 2610.31422, 2611.14861): khá ở phân loại, kém ở một số tập, bỏ dấu giảm rõ | Thấp, **chưa được chúng tôi kiểm** |
| Rate limit, SOC 2, timeout | Chưa xác minh |

Kết luận: tuỳ chọn, tắt mặc định, shadow trước (ADR-020, OD-06).

### 11.2 DeepSeek

| Phát hiện | Độ tin cậy |
|---|---|
| `deepseek-flash` và `deepseek-v4-pro` đều tồn tại; USD/1M off-peak: flash vào 0,15 (cache hit 0,003) ra 0,60; pro vào 0,66 (0,022) ra 1,98; peak = 2x (01-04 và 06-10 UTC ngày thường) (https://api-docs.deepseek.com/quick_start/pricing) | Cao tại ngày đọc |
| Bảng giá trong code dùng giá peak, không cache (`llm/pricing.py:14-19`): bảo thủ, khớp | Cao |
| Chat completions chỉ có `json_object`; strict tool call đang Beta; thinking **bật mặc định** | Cao |
| Dữ liệu xử lý và lưu tại PRC (https://cdn.deepseek.com/policies/en-US/deepseek-privacy-policy.html) | Trung bình (chính sách chung, không bao trùm rõ end-user của API) |
| Thời hạn lưu nội dung API, việc dùng để train, zero-retention | **Chưa xác minh** — không được giả định là không train |
| Id model là alias di chuyển → phải ghi chuỗi model trả về | Cao |

## 12. Ràng buộc → hệ quả

| Ràng buộc | Hệ quả |
|---|---|
| Một người phát triển | Modular monolith, ít service, không công cụ phải vận hành riêng |
| 16 GB, không GPU | API model; bỏ Redis; không vector/graph service |
| Trần 5 USD | Không đủ cho Evolution; tách budget, chạy off-peak |
| Nội dung riêng tư/có bản quyền, provider ở PRC | Cổng egress mặc định từ chối là việc đầu tiên |
| Chưa restore drill, chưa chạy integration test | P0 trước mọi thay đổi dữ liệu (commit và remote đã xong, mục 4.1) |

## Mở/Chưa xác minh

Các OD dưới đây là câu hỏi lúc Discovery; trạng thái hiện hành (đã chấp nhận theo khuyến nghị, trừ các hành động phải xác nhận riêng như grant OD-02 và consent OD-03) ở `16-open-decisions.md`.

- OD-01: mặc định phê duyệt theo mode.
- OD-02: quyền của sách đang nằm trên đĩa và đã import; coi là UNKNOWN.
- OD-03: lớp dữ liệu nào được gửi cho provider nào; retention/training của DeepSeek chưa xác minh.
- OD-04: ngân sách experiment/evaluation.
- OD-10, OD-11: nơi đặt tài liệu; phạm vi thể loại/ngôn ngữ của benchmark.
- Chưa chạy integration test, app, lint; D2, D4, D6, D7 chưa tái hiện bằng thực thi.
- Chưa xem `docs/images` (có thể chứa văn bản sách); chưa quét dependency; chưa quét secret ngoài mẫu `sk-` (agent audit).
- Không biết dữ liệu thật trong PostgreSQL volume (ảnh hưởng kế hoạch backfill trong `04-domain-and-data-model.md`).
