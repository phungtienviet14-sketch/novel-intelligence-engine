# 02 — Quyết định repository và công nghệ

Quyết định: **tiến hoá APP tại chỗ**, giữ Python/FastAPI/SQLAlchemy/PostgreSQL/Docker Compose; bỏ Redis; không thêm workflow engine, vector DB, graph DB hay framework LLM; không fork upstream nào.
Phần mới (gateway, release, evaluation, evolution) tự viết dưới dạng module trong cùng monolith, dữ liệu ở PostgreSQL và filesystem.
Mỗi lựa chọn có phương án bị loại, chi phí và điều kiện xem lại; quyết định kiến trúc chính thức nằm ở `adr/`.

Chi phí công sức là ước lượng cho một người [ASSUMPTION]. Nhận định về công cụ bên ngoài chưa được kiểm trong đợt này được đánh dấu [ASSUMPTION].

## 1. Tiêu chí và tổng hợp

| Mã | Tiêu chí | Cách đo |
|---|---|---|
| C1 | Tải vận hành trên máy 16 GB | số container, memory limit, thứ phải backup |
| C2 | Công sức một người | ngày làm việc để đạt cùng chức năng |
| C3 | Rủi ro quyền/riêng tư | dữ liệu có rời máy hay thêm bên thứ ba không |
| C4 | Đảo ngược được | đổi ý sau này tốn gì |
| C5 | Tận dụng code đã có | phần giữ lại so với viết mới |

| # | Chủ đề | Chọn | Loại chính | ADR |
|---|---|---|---|---|
| T1 | Evolve / rewrite / fork | Evolve | rewrite, fork | ADR-013 |
| T2 | Database | PostgreSQL 16 | SQLite | ADR-013 |
| T3 | Search/vector | FTS + pg_trgm | vector DB, pgvector ngay | — (OD-09) |
| T4 | Workflow runtime | Bảng PostgreSQL + lease | Temporal, Celery, LangGraph | ADR-017 |
| T5 | Redis | Bỏ | giữ làm semaphore | ADR-017 (OD-07) |
| T6 | Schema validation | Pydantic + JSON Schema 2020-12 | chỉ prompt/strict tool của provider | ADR-018, ADR-020 |
| T7 | Observability | Ledger trong DB + log JSON | OTel stack, Langfuse, SaaS | — |
| T8 | Frontend | Static; React + Vite khi màn duyệt cần (hoãn được) | SPA ngay | — (OD-08) |
| T9 | Packaging | Docker Compose + `scripts/dev.ps1` | native, k8s, desktop app | ADR-013 |
| T10 | Provider adapter | Port riêng + `httpx` | LiteLLM, SDK, LangChain | ADR-016, ADR-020 |
| T11 | Artifact storage | Filesystem content-addressed | bytea, MinIO/S3 | ADR-018 |
| T12 | Evaluation tooling | Harness nội bộ + pytest | promptfoo, DeepEval, nền tảng eval | ADR-019 |

## 2. Ma trận quyết định

### T1. Evolve, rewrite hay fork

| Phương án | C1 | C2 | C3 | C4 | C5 | Ghi chú |
|---|---|---|---|---|---|---|
| **Evolve APP** | tốt | khoảng 20,5-24,5 tuần cho P0-P6, trong đó P3+P4 khoảng 3 tháng (`15-implementation-roadmap.md`) | tốt | tốt (expand/contract) | cao | Giữ: commit nguyên tử, queue SKIP LOCKED, pipeline 2 bản + so cặp ẩn danh, EPUB reader, 125 unit test |
| Rewrite | tốt | thêm khoảng 4-6 tuần chỉ để đạt lại chức năng hiện có | tốt | kém | thấp | Không lỗi D1-D10 nào đòi viết lại: đều sửa được cục bộ |
| App thứ hai song song | kém | cao nhất | vừa | kém | thấp | `PACK\CLAUDE.md` mục 1.4 cấm |
| Fork upstream | tuỳ | cao (đổi DB, port code) | kém (license GPL/AGPL, relay bên thứ ba) | kém | rất thấp | Không repo nào đạt (mục 3) |

**Chọn:** evolve. **Chi phí chấp nhận:** mang theo tên bảng cũ (`novel_projects`, `writing_projects`) và một đợt backfill (ADR-014). **Xem lại khi:** audit sau P3 cho thấy phần lõi mới không thể đặt cạnh schema cũ mà không dual-write kéo dài quá một phase.

### T2. Database

| Phương án | Ưu | Nhược | Chi phí |
|---|---|---|---|
| **PostgreSQL 16** (image `pgvector/pgvector:pg16` đang dùng) | Transaction cho canon commit, `SKIP LOCKED`, FTS, trigram, role riêng cho experiment/eval | Cần Docker chạy | Limit đề xuất 2 GB (compose hiện đặt 2.560 MB) [ASSUMPTION, đo lại] |
| SQLite | Không daemon | Một writer; phải viết lại queue, partial index, JSONB, phân quyền role | Port 4 migration + test |
| PostgreSQL managed (cloud) | Không vận hành | Văn bản và canon rời máy; phí hàng tháng | Trái C3 |

**Chọn:** PostgreSQL, ba database `nie`, `nie_exp`, `nie_eval` cùng schema Alembic và các role `nie_owner`, `nie_app`, `nie_exp`, `nie_ctl`, `nie_eval` trên cùng instance (`09-evolution-engine.md` mục 7). Cô lập bằng role/database yếu hơn cô lập máy; chấp nhận cho một người dùng vì candidate chỉ là cấu hình (ADR-019). **Xem lại khi:** Phase 7 cho chạy code candidate.

### T3. Search và vector

| Phương án | Ưu | Nhược | Chi phí |
|---|---|---|---|
| **FTS `simple` + `unaccent` + `pg_trgm`** | Không thêm service, rebuild được, đúng với tên riêng và truy vấn chính xác | Không tìm theo nghĩa | 1 migration (`unaccent` chưa cài: `0001_foundation.py:19-20` chỉ tạo `vector`, `pg_trgm`) |
| pgvector + embedding API | Tìm theo nghĩa | Gửi thêm toàn văn cho provider embedding (thêm một luồng egress), tốn tiền, chưa chứng minh giá trị | DeepSeek embedding chưa được kiểm; cần provider khác |
| Vector DB riêng (Qdrant...) | Scale | Thêm service và hai nguồn nhất quán | RAM + backup |
| Embedding local | Không egress | CPU 4 nhân, không GPU | Chậm [ASSUMPTION] |

**Chọn:** phương án đầu; `EmbeddingProvider` chỉ khai báo port; extension `vector` giữ nguyên, không dùng. **Xem lại khi:** thí nghiệm retrieval ở P7 cho thấy recall lexical dưới ngưỡng trên bộ ca đã gán nhãn.

Cảnh báo kỹ thuật cần test trước khi dựa vào [ASSUMPTION]:
1. `simple` không tách từ tiếng Trung: một chuỗi chữ Hán liền thành một token. Với tiếng Trung phải dựa vào exact alias và trigram/`ILIKE`; tên 1-2 chữ Hán không đủ trigram.
2. `pg_trgm` coi ký tự là chữ hay không theo locale của database; test CJK trên đúng image.
3. `unaccent` không `IMMUTABLE`, index biểu thức cần hàm bọc. Bỏ dấu tiếng Việt gộp từ khác nghĩa: lưu cả cột gốc, ưu tiên khớp có dấu.

Test: bộ 50 truy vấn (alias Việt có/không dấu, tên Hán 2-4 chữ, vật phẩm) với recall@10 mong đợi.

### T4. Workflow runtime

| Phương án | Ưu | Nhược | Chi phí |
|---|---|---|---|
| **`workflow_runs` + `workflow_steps` + lease epoch trên PostgreSQL** | Một nguồn trạng thái; đã có nền `claim_run` (`writing/runner.py:40-69`) | Tự viết và test recovery | 5-8 ngày (thuộc P1-P2) |
| Temporal | Durability, retry, history sẵn | Server + DB riêng, mô hình lập trình mới | RAM và học [ASSUMPTION] |
| Celery / RQ / arq | Phổ biến | Cần broker; trạng thái job thành nguồn thứ hai (đã loại ở APP ADR-010) | |
| LangGraph checkpointer | Hợp luồng agent | Domain dính thư viện; vẫn phải tự làm lease/fencing | |

**Chọn:** PostgreSQL. **Chi phí chấp nhận:** tự gánh tính đúng của lease; bắt buộc test fault-injection (kill worker giữa bước). **Xem lại khi:** cần nhiều host worker, hoặc đồ thị workflow có fan-out/join động mà bảng step không biểu diễn gọn.

### T5. Redis

| Phương án | Ưu | Nhược |
|---|---|---|
| **Bỏ** | Bớt container (limit 256 MB), bớt dependency, readiness không phụ thuộc thứ không dùng | Mất sẵn pub/sub; wake-up bằng poll |
| Giữ và cài semaphore | Đúng ADR-010 | Semaphore chưa hề được viết; thêm nơi giữ trạng thái |

Bằng chứng: Redis chỉ dùng cho health check (`health.py:36-42`) nhưng `health.py:96` vẫn đòi Redis để ready. **Chọn:** bỏ (OD-07); giới hạn đồng thời bằng semaphore trong process, chuyển sang bảng `llm_slots` khi `exp-worker` chạy. **Chi phí:** khoảng 0,5-1 ngày (compose, `config.redis_url`, `health.py`, marker test, `dev.ps1`, runbook). **Xem lại khi:** poll slot gây tải đáng kể hoặc cần cache chia sẻ đo được.

### T6. Schema validation

| Phương án | Ưu | Nhược |
|---|---|---|
| **Pydantic v2 trong code + JSON Schema 2020-12 cho hợp đồng liên tiến trình (envelope, result, manifest, experiment, typed decision, rights grant)** | Pydantic đã dùng; schema đọc được ngoài Python | Hai biểu diễn: cần contract test so khớp |
| Chỉ Pydantic | Một nguồn | PACK yêu cầu schema; manifest cần ổn định độc lập code |
| Dựa vào strict tool call của provider | Ít repair | DeepSeek chỉ `json_object`, strict đang Beta; khoá vendor |

**Chọn:** phương án đầu; output model luôn được validate trong code, tối đa **một** repair, sau đó fail closed. **Chi phí:** 2-3 ngày. Thêm thư viện validate JSON Schema (`jsonschema`) [PROPOSAL].

### T7. Observability

| Phương án | Ưu | Nhược |
|---|---|---|
| **Log JSON có sẵn + `workflow_runs/steps`, `model_invocations`, `decision_invocations`, `audit_events`** làm trace | Không thêm service; truy vấn SQL; cùng backup; không lưu prompt trong telemetry | Không có UI trace sẵn |
| OpenTelemetry + collector + Jaeger/Grafana | Chuẩn, UI tốt | 2-3 container |
| Langfuse tự host | UI cho LLM | Nhiều thành phần lưu trữ đi kèm [ASSUMPTION] |
| SaaS tracing | Không vận hành | Prompt chứa văn bản truyện rời sang bên thứ ba: vi phạm cổng egress |

**Chọn:** phương án đầu; id tương quan `run_id → step_id → invocation_id`. **Chi phí:** nằm trong ledger P2; trang metrics đơn giản 2 ngày. **Xem lại khi:** chẩn đoán lỗi bằng SQL trở thành việc lặp hằng tuần; khi đó thêm exporter OTel, không đổi domain.

### T8. Frontend

| Phương án | Ưu | Nhược |
|---|---|---|
| **Mở rộng trang static; React + TypeScript + Vite cho workspace review khi thực sự cần** | Không dựng toolchain trước khi biết màn hình cần gì; CSP chặt giữ được | Viết lại một phần UI khi chuyển |
| React ngay P1 | Không viết lại | Lấy thời gian của sửa an toàn |
| Chỉ server-render/static mãi | Đơn giản | So sánh bản nháp, duyệt canon delta, evidence viewer sẽ khó bảo trì |

**Chọn:** phương án đầu (OD-08). **Chi phí:** workspace React khoảng 2 tuần, hoãn được nên có thể rơi sau P4 [ASSUMPTION]; node 26 và pnpm 11 đã có. Output build phục vụ bởi API, không thêm container.

### T9. Packaging

| Phương án | Ưu | Nhược |
|---|---|---|
| **Compose: `postgres`, `api`, `worker`; profile `experiment`: `exp-worker`; lệnh one-shot `eval`; `dev.ps1`** | Đã có; giới hạn RAM; cô lập env/key | Phụ thuộc Docker Desktop (daemon đang tắt lúc kiểm) |
| Cài PostgreSQL native Windows | Ít RAM hơn | Mất cô lập, khó tái lập |
| k8s / nhiều host | | Ngoài nhu cầu |
| Đóng gói desktop (Tauri/Electron) | Trải nghiệm một click | Công sức lớn, không giải quyết vấn đề nào hiện tại |

**Chọn:** Compose. Memory plan [ASSUMPTION, đo]: postgres ≤ 2 GB, api ≤ 0,8 GB, worker ≤ 1,5 GB, exp-worker ≤ 1 GB và không chạy cùng production nặng. Compose hiện đặt cao hơn (postgres 2.560 MB, worker 2 GB: `docker-compose.yml:52,113`). **Chi phí:** 1-2 ngày.

### T10. Provider adapter

| Phương án | Ưu | Nhược |
|---|---|---|
| **Port nội bộ (`GenerationProvider`, `DecisionProvider`; embedding/rerank chỉ khai báo) + adapter `httpx` + provider profile YAML** | Kiểm soát egress, budget, ledger tại một chỗ; nâng cấp từ `openai_compat.py` | Mỗi vendor mới là một adapter tự viết |
| LiteLLM | Nhiều vendor | Cây dependency lớn, hành vi retry/ghi log riêng đi vòng cổng; đã loại ở APP ADR-004 |
| SDK chính thức từng vendor | Đúng tính năng mới | Domain dễ dính kiểu dữ liệu vendor |
| LangChain/LlamaIndex | Nhiều tiện ích | Ẩn prompt và luồng dữ liệu |

**Chọn:** phương án đầu. Lưu ý APP ADR-004 và `ARCHITECTURE.md` nói có adapter Anthropic và `LLMGateway`; **cả hai chưa tồn tại** (`llm/types.py:45-53` chỉ có `complete`). **Chi phí:** 4-6 ngày trong P2; mỗi adapter thêm 1-2 ngày. Chọn model family thứ hai cho judge là OD-05.

### T11. Artifact storage

| Phương án | Ưu | Nhược |
|---|---|---|
| **Filesystem `data/artifacts/<sha256>` + bảng `artifacts`; `data/originals` bất biến** | Khử trùng lặp, dễ purge theo retention, DB nhỏ | Hai thứ phải backup cùng nhau; cần job kiểm mồ côi |
| `bytea`/TOAST trong PostgreSQL | Một backup, transaction | `pg_dump` phình vì request/response |
| MinIO / S3 | API chuẩn | Thêm service hoặc dữ liệu rời máy |

**Chọn:** phương án đầu. Thứ tự ghi: file tạm → fsync → rename → insert row; hàng DB không bao giờ trỏ file chưa tồn tại. File không mã hoá tại chỗ: dựa vào mã hoá đĩa của hệ điều hành [OPEN, chưa kiểm BitLocker]. **Chi phí:** 2 ngày.

### T12. Công cụ đánh giá

| Phương án | Ưu | Nhược |
|---|---|---|
| **Harness nội bộ `nie_core/evaluation` + pytest cho Layer A; judge qua Gateway; trang chấm mù cho người đọc; thống kê tự viết (Wilson/bootstrap)** | Cùng ledger, budget, cổng quyền, release id; không dữ liệu ra thêm | Phải tự làm UI chấm và thống kê |
| promptfoo | So sánh prompt nhanh [ASSUMPTION] | Đường gọi model riêng, vượt cổng egress/ledger |
| DeepEval / Ragas | Metric sẵn [ASSUMPTION] | Metric thiên QA/RAG, không đo văn chương |
| Nền tảng eval SaaS | UI | Gửi corpus ra ngoài |

**Chọn:** phương án đầu. Thư viện thống kê (`scipy`) chỉ thêm nếu cần phân tích phân cụm [PROPOSAL]. **Chi phí:** phần lớn P5 (2-3 tuần). Chi tiết: `11-evaluation-and-human-benchmark.md`.

## 3. Audit upstream

Kiểm ngày 2026-12-10 bằng `gh api`, **chỉ đọc**: không clone, không chạy code. Mọi nhận định hành vi là đọc code. Nhãn theo `PACK\docs\15-REPOSITORY-AUDIT.md`.

### 3.1 Ba repo PACK nêu

| Mục | `myboker/MyNovel` | `SHREE167/storycanon` | `XTmingyue/harnessNovel` |
|---|---|---|---|
| **Nhãn** | **REJECT** | **REFERENCE ONLY** | **REFERENCE ONLY** |
| Branch / hoạt động | `master`; 1 commit `70f2f38` (2026-04-26); 1 star; không release/CI | `main`; 5 commit (2026-09-06 → 09-27, cuối `24e221a`); 1 star | `main`; 54 commit (2026-05-22 → 08-23, cuối `9f37f6c`); 219 star; v2.0.2; không CI |
| License | `LICENSE` = AGPL-3.0, **README ghi GPL-3.0** (mâu thuẫn) | MIT (`LICENSE`, `pyproject.toml`, `package.json`) | GPL-3.0 (nhất quán) |
| Stack, dependency | Python 3.11+ stdlib + UI Node; không có file khai báo dependency | Python 3.11+ (typer, rich, mcp; chỉ chặn dưới) + wrapper npm | Python 3.9+ (openai, fastapi...; phần lớn không ghim) |
| Lưu trữ / migration | File JSON/text (`novel_agent/utils.py:10-11,37-39`) | SQLite WAL (`data/schema.sql`, `db.py:60-83`) | File markdown/JSON theo workspace (`core/workspace.py:21-39`) |
| Ingestion tài liệu dài | Chỉ TXT; chia chương regex; không hash nguồn (`ingest.py:124-205`) | Không import corpus; nhận delta JSON từng chương (`ingest.py:48-49`) | Tốt nhất: dò encoding, thẻ chương song song có SHA-256, ghi nguyên tử, version pipeline (`training/reference_analyzer.py:35-39,409-431`) |
| Evidence / canon | Không | Evidence là số chương, không span; thuộc tính bị ghi đè (`ingest.py:137-153`) | Không DB thực thể; nguồn evidence là text tự do |
| Ranh giới thời gian | Không | `brief(n)` không lọc theo `n` → **rò rỉ tương lai** (`brief.py:65-95`) | Ngữ cảnh viết chỉ 2 chương trước + arc (`adaptive_builder.py:5286-5331`) |
| Workflow/recovery | Job trong Map bộ nhớ (`server.js:14`); không resume | Commit một lần cuối ingest | Resume bỏ qua file đã có; ghi chương không nguyên tử (`adaptive_builder.py:144-147`) |
| Prompt/model abstraction | Client OpenAI-compatible, tăng `max_tokens` khi retry (`api_client.py:31-111`) | Không gọi model | Chỉ OpenAI-compatible (`core/config.py:59-72`) |
| Quyền agent/tool | Không auth, không kiểm Origin | MCP `auditor_prompt` đọc **file bất kỳ** (`serve.py:128-132`) | Chặn thư mục `reference/` bằng so chuỗi, có vẻ vượt được (`task_runner.py:477-486`) |
| Evaluation/test | LLM tự chấm ≥ 7 (`generation_runtime.py:588-615`); **không test** | Validator code (`validate.py:9-188`); 23 test (không chạy) | Không test; `.gitignore` loại `tests/` |
| Bảo mật khác | Base URL mặc định là relay bên thứ ba (`api_client.py:13`): key và văn bản đi qua đó | HTTP mode: token tuỳ chọn cả khi bind `0.0.0.0`, origin `*` (`serve.py:277-334`); npm postinstall chạy pip và ghi file vào dự án | FastAPI không auth; `PUT /api/config` đổi được `base_url` (`webui/app.py:257-278`) |
| Dễ tách module | Kém (`generation_runtime.py` 3.808 dòng) | Vừa, nhưng slug chỉ giữ `[a-zA-Z0-9]` (`models.py:23-27`): tên chữ Hán thành "unnamed", mất chữ đ | Kém (dính workspace file); GPL |
| Ý tưởng đáng mượn | "Hợp đồng liên tục" ở ranh giới chương (`memory.py:1107-1116`) | Schema delta, tách drafter/auditor, luật validator (nhân vật chết xuất hiện, bí mật chưa học, payoff không có plant) | Thẻ chương khoá theo digest, phân đoạn theo tầng, plan theo quyển |
| Khác | Marker scrape gắn cứng (`generation_runtime.py:1133-1141`) | | Có khả năng lỗi API ghi chương rỗng rồi bị bỏ qua khi chạy lại (`core/llm_provider.py:68-83`) |

**Kết luận:** không FORK, không ADOPT MODULE. Chỉ mượn ý tưởng, tự cài đặt lại; ghi rõ nguồn ý tưởng trong ADR nếu dùng.

### 3.2 Danh sách trong audit cũ (`docs/spec/00_EXISTING_REPOS_AUDIT.md`, 2026-12-06)

Đợt này **chỉ kiểm metadata** (license, star, lần push cuối); **không đọc code**. Nhãn là [PROPOSAL] dựa trên license, metadata và mô tả đã ghi trong audit cũ.

| Repo | License / star / push | Audit cũ khuyên | Nhãn [PROPOSAL] | Lý do |
|---|---|---|---|---|
| `iD4c/txt2world` | Apache-2.0 / 32 / 2026-06-20 | Đọc trước khi viết prompt extraction | REFERENCE ONLY | Java; chưa evidence/bitemporal |
| `NousResearch/autonovel` | không license / 1727 / 2026-03-20 | Chỉ ý tưởng | REFERENCE ONLY | Không license = chỉ ý tưởng |
| `pmilford/autonovel` | không license / chưa lấy / 2026-11-02 | Chỉ ý tưởng | REFERENCE ONLY | Như trên |
| `Cyw-twntpc/AutoNovelWriter` | MIT / 0 / 2026-11-23 | Tham khảo daemon | REFERENCE ONLY | Rất mới, nhắm model local |
| `letuhao/lore-weave` | AGPL-3.0 / 47 / 2026-11-30 | Ý tưởng, xem schema extraction | REFERENCE ONLY | AGPL |
| `YILING0013/AI_NovelGenerator` | AGPL-3.0 / 6611 / 2026-11-05 | Bỏ qua | REJECT | AGPL, không cổng đánh giá/canon |
| `MaoXiaoYuZ/Long-Novel-GPT` | không license / 1264 / 2025-11-05 | Bỏ qua | REJECT | Không canon |
| `Moosphan/novel-orchestrator` | NOASSERTION / 3 / 2026-05-18 | Liếc qua | REJECT | License không rõ, nhỏ |
| `abrahamp47/storyforge-wiki` | MIT / chưa lấy / 2026-05-12 | Ý tưởng lint | REFERENCE ONLY | Wiki, không phải engine |
| `daviburg/narrative-state-engine` | AGPL-3.0 / chưa lấy / 2026-12-07 | Ý tưởng provenance | REFERENCE ONLY | AGPL |
| `sheikkinen/yamlgraph` | NOASSERTION / chưa lấy / 2026-12-04 | Ý tưởng bitemporal | REFERENCE ONLY | Interactive fiction |
| `IDSIA/novel2graph` | không license / 14 / 2023-03-30 | Bỏ qua | REJECT | Bỏ hoang |
| `sgswzglwlx/gu-zhenren-lore` | không license / 18 / 2026-07-23 | Gold reference riêng tư | REJECT | Không license, gắn một tác phẩm cụ thể chưa rõ quyền; **không được vào benchmark** (corpus chỉ gồm tự viết, synthetic, public domain, được cấp phép) |
| `xHyperVoid/Reverend-Insanity`, `ailxsenax/akm`, mirror EPUB/TXT | — | Không import | REJECT | Toàn văn có bản quyền; chưa kiểm metadata |
| `le600-lun/fang-yuan-skill` và các fan project | MIT / — | Không liên quan | REJECT | Ngoài phạm vi |
| arXiv 2505.24803 | paper | Ý tưởng vòng KG | REFERENCE ONLY | Chưa đọc lại |

Điểm cần cập nhật so với audit cũ:
1. Ba repo ở 3.1 **không có** trong danh sách cũ (bị sót).
2. Mục "chưa có implementation nào trên máy" đã lỗi thời: APP đã tồn tại.
3. Mục "Do not rebuild: LangGraph, LiteLLM" đã bị APP ADR-010/004 và T4, T10 thay thế.
4. Không chạy tìm kiếm repo mới; không chứng minh rằng không còn repo nào khác.
5. Việc "đọc `txt2world` trước khi viết prompt extraction" không thấy được ghi nhận đã làm: đưa vào đầu P3b [PROPOSAL].

## Mở/Chưa xác minh

- OD-05 (model family thứ hai), OD-07 (bỏ Redis), OD-08 (UI), OD-09 (embedding), OD-10 (nơi đặt tài liệu) đã chấp nhận theo khuyến nghị (`16-open-decisions.md`); provider mới theo OD-05 vẫn cần xác nhận riêng.
- Chưa đo memory thực của stack; chưa đo FTS/trigram với tiếng Việt và chữ Hán.
- Chưa quét lỗ hổng dependency của APP; chưa xem `uv.lock`.
- Nhận định về Temporal, LiteLLM, Langfuse, promptfoo, DeepEval là kiến thức chung, chưa kiểm lại ngày 2026-12-10.
- Nhãn ở 3.2 chưa dựa trên đọc code; code của repo upstream ở 3.1 chưa được chạy.
