# 03. Kiến trúc C4, module và triển khai

Tài liệu này quyết định: NIE là một modular monolith tiến hoá tại chỗ từ app hiện có (ADR-013), gồm ba tiến trình thường trực (`postgres`, `api`, `worker`) cùng hai tiến trình cô lập (`exp-worker`, `eval`).
Nó cố định ranh giới module trong `packages/nie_core`, chiều phụ thuộc (kiểm bằng import-linter), ánh xạ module hiện tại sang module đích và cách chạy trên máy thật.
Bảng dữ liệu, state machine, gateway, bảo mật và evolution được mô tả ở tài liệu riêng; ở đây chỉ liên kết.

Liên quan: `02-repository-and-technology-decisions.md`, `04-domain-and-data-model.md`, `05-two-writing-modes.md`, `07-agent-and-tool-contracts.md`, `08-model-gateway-and-decision-interface.md`, `09-evolution-engine.md`, `12-workflow-state-machines.md`, `13-security-rights-and-data-flow.md`.

## 1. C4 Context

```mermaid
flowchart TB
  owner["Chủ sở hữu / người viết<br/>(một người dùng cục bộ)"]
  reader["Độc giả nghiên cứu<br/>(pseudonym, từ phase P5)"]
  nie["Novel Intelligence Engine<br/>(chạy trên một máy Windows)"]
  deepseek["DeepSeek API<br/>(model sinh và model chấm)"]
  jev["TypeSafe Jev API<br/>(tuỳ chọn, mặc định TẮT)"]
  judge2["Họ model thứ hai cho judge<br/>(chưa chọn, OD-05)"]
  files["File nguồn EPUB / text<br/>do chủ sở hữu cung cấp"]
  git["Git remote riêng tư<br/>(chỉ code và thiết kế)"]
  disk["Đĩa thứ hai<br/>(backup)"]

  owner -->|"trình duyệt, 127.0.0.1"| nie
  reader -->|"gói so sánh mù do chủ sở hữu xuất"| nie
  files -->|"upload cục bộ"| nie
  nie -->|"HTTPS, chỉ qua egress gate"| deepseek
  nie -.->|"HTTPS, shadow, chỉ qua egress gate"| jev
  nie -.->|"HTTPS, chưa triển khai"| judge2
  nie -->|"pg_dump, originals, artifacts"| disk
  owner -->|"git push, không kèm data/"| git
```

Ranh giới tin cậy:

1. Mọi byte rời máy tới nhà cung cấp model đi qua đúng một điểm trong `gateway` (ADR-016). Mặc định từ chối.
2. Nội dung sách, file import và output của model là dữ liệu, không phải lệnh (xem `07-agent-and-tool-contracts.md` mục 7).
3. API chỉ bind loopback; không có auth cho một người dùng cục bộ. Bind khác loopback bắt buộc token.
4. Độc giả nghiên cứu không truy cập trực tiếp API trong thiết kế này. [ASSUMPTION] Cách phát gói đánh giá do `11-evaluation-and-human-benchmark.md` quyết định.

## 2. C4 Container

```mermaid
flowchart TB
  browser["Trình duyệt<br/>(UI tĩnh, sau này React ở P4+, OD-08)"]

  subgraph prod["Compose mặc định (production)"]
    api["api<br/>FastAPI + static UI<br/>127.0.0.1:8000"]
    worker["worker<br/>vòng lặp workflow"]
    migrate["migrate<br/>(one-shot, alembic)"]
    pg[("postgres 16<br/>DB nie")]
  end

  subgraph exp["Compose profile experiment"]
    expw["exp-worker<br/>cùng image, env và key riêng"]
    pgexp[("DB nie_exp<br/>role nie_exp")]
    dexp[/"data_exp/artifacts"/]
  end

  subgraph ev["Lệnh one-shot"]
    evalc["eval<br/>role nie_eval"]
    pgeval[("DB nie_eval")]
    holdout[/"holdout<br/>ngoài repo, ngoài nie_exp"/]
    ctl["controller (tính gate)<br/>role nie_ctl"]
    imp["releases import<br/>(mã tin cậy)"]
  end

  originals[/"data/originals<br/>(bất biến)"/]
  artifacts[/"data/artifacts/sha256"/]
  llm["Nhà cung cấp model"]

  browser --> api
  api --> pg
  worker --> pg
  migrate --> pg
  api --> originals
  api --> artifacts
  worker --> originals
  worker --> artifacts
  worker -->|"egress gate"| llm
  expw --> pgexp
  expw --> dexp
  expw -->|"egress gate, key experiment"| llm
  migrate --> pgexp
  migrate --> pgeval
  evalc --> holdout
  evalc --> pgeval
  evalc -->|"đọc release cần chấm"| pgexp
  evalc -->|"egress gate, key evaluation"| llm
  ctl --> pgexp
  ctl -->|"đọc pass/fail G5"| pgeval
  pgexp -->|"đọc manifest, bằng chứng gate"| imp
  imp -->|"ghi release vào nie"| pg
```

Ghi chú:

- Ba database `nie`, `nie_exp`, `nie_eval` nằm trong cùng một server PostgreSQL, không phải ba container (tiết kiệm RAM), và dựng bằng cùng schema Alembic. Ma trận bảng theo database: `04-domain-and-data-model.md`. Role `nie_exp` và `nie_eval` không có quyền `CONNECT` vào DB `nie`.
- Kho artifact tách theo database: `data/artifacts` (`nie`), `data/artifacts-exp` (`nie_exp`), `data/artifacts-eval` (`nie_eval`); mỗi runtime chỉ mount kho của mình.
- `exp-worker` không mount `data/originals`. Dữ liệu benchmark DEV/VALIDATION được nạp vào `nie_exp` bằng lệnh tin cậy, không do candidate điều khiển. Mỗi database experiment/benchmark có một project synthetic cho mỗi phiên bản dataset, kèm `rights_grant` thật (`13-security-rights-and-data-flow.md` mục 6).
- Đưa release từ `nie_exp` sang `nie` chỉ qua bước tin cậy `releases import`: chép manifest, prompt bundle và bằng chứng gate, tính lại hash, rồi mới được canary. `promotions`, `rollback_events` nằm ở `nie` nên rollback chỉ cần một database. Chi tiết ở `10-experiment-versioning-and-promotion.md`.
- Redis bị bỏ (ADR-017, OD-07). Giới hạn đồng thời LLM: semaphore trong tiến trình cho tới khi `exp-worker` chạy, sau đó bảng `llm_slots`. Slot ở các database độc lập với nhau; giới hạn chung được đảm bảo bằng việc không chạy experiment cùng lúc với run production nặng.
- UI không điều phối chuỗi model; UI chỉ gọi use case (endpoint ở `05-two-writing-modes.md` mục 7).

## 3. C4 Component

### 3.1 Bên trong `api` và `worker`

```mermaid
flowchart TB
  subgraph roots["Composition roots"]
    apir["nie_api<br/>routers, DTO, static"]
    wkr["nie_worker<br/>poll, claim, heartbeat"]
  end

  app["application<br/>use case [PROPOSAL]"]

  subgraph write["Viết và đánh giá"]
    writing["writing<br/>planner, drafting, review,<br/>revision, commit orchestration"]
    modes["writing.modes<br/>original, continuation"]
    evaluation["evaluation<br/>validators, ai judges"]
    agents["agents<br/>envelope, role registry, grants"]
  end

  subgraph run["Điều phối"]
    workflow["workflow<br/>queue, state machine, leases"]
    releases["releases<br/>manifest, channels, prompt bundles"]
  end

  subgraph domain["Domain"]
    retrieval["retrieval<br/>build_context_pack"]
    canon["canon<br/>CommitService"]
    knowledge["knowledge<br/>phân tích, entity, assertion"]
    sources["sources<br/>parser, passage"]
    projects["projects"]
  end

  subgraph infra["Nền"]
    decisions["decisions<br/>rules, llm_json, jev"]
    gateway["gateway<br/>ports, adapters, ledger, budget"]
    policy["policy<br/>rights, egress, permissions"]
    platform["platform<br/>config, db, logging, artifacts"]
  end

  apir --> app
  wkr --> workflow
  wkr --> app
  app --> writing
  app --> releases
  app --> workflow
  writing --> modes
  writing --> evaluation
  writing --> agents
  writing --> retrieval
  writing --> canon
  evaluation --> agents
  agents --> gateway
  agents --> releases
  retrieval --> canon
  canon --> knowledge
  knowledge --> sources
  sources --> projects
  decisions --> gateway
  gateway --> policy
  policy --> platform
  projects --> platform
  workflow --> policy
```

Mũi tên chỉ phụ thuộc chính; quy tắc đầy đủ ở mục 5. Tầng dưới không import tầng trên: nó khai báo port, `application` hoặc `nie_worker` tiêm hiện thực.

| Port | Khai báo ở (tầng dưới) | Hiện thực ở | Dùng để |
|---|---|---|---|
| `ReleaseRouteLookup` | `gateway` | `releases` | lấy `model_routing` theo `release_id` |
| `RunFence` | `gateway` | `workflow` | `gateway` và `CommitService` kiểm cancel, lease của run |
| `StepCompletion` | `canon` | `workflow` | `CommitService` đóng step trong cùng transaction |
| `FindingSink` | `canon` | `evaluation` | `CommitService` ghi finding mà không ghi bảng của `evaluation` |

[PROPOSAL] Kiểu `VisibleScope` được định nghĩa trong `canon` (để truy vấn canon nhận nó mà không import ngược), còn hàm dựng duy nhất `retrieval.visible_scope` nằm ở `retrieval`. `workflow` không biết gì về viết truyện: `writing` đăng ký step handler, composition root nối hai bên lại.

[PROPOSAL] `knowledge` nằm dưới `agents` nên không tự gọi LLM: nó khai báo port (ví dụ `ExtractionPort`), định nghĩa pass, kiểu `CanonDelta` và logic thuần (đối chiếu evidence, gợi ý gộp entity). Step handler ở `writing.modes.continuation` hiện thực port bằng role `Extractor` qua `agents.RoleRunner`.

### 3.2 Đường đi của một lời gọi model

```mermaid
flowchart LR
  h["step handler<br/>(writing / knowledge / evaluation)"] --> r["agents.RoleRunner"]
  r --> g1["policy: egress check"]
  g1 --> g2["gateway: concurrency slot"]
  g2 --> g2b["policy: đánh giá lại"]
  g2b --> g3["gateway: budget reservation"]
  g3 --> g4["adapter: HTTP call"]
  g4 --> g5["gateway: settle"]
  g5 --> g6["gateway: model_invocations + artifacts"]
  g5 -.->|"retry hoặc repair"| g2b
```

Thứ tự này là bắt buộc: policy được đánh giá lại sau khi giành slot và trước mỗi lần thử, nên revoke trong lúc chờ slot hoặc backoff vẫn chặn được. Chi tiết, kể cả `OUTCOME_UNKNOWN`, ở `08-model-gateway-and-decision-interface.md`.

### 3.3 Evolution (P6, chỉ cấu hình)

```mermaid
flowchart LR
  traces[("model_invocations,<br/>findings, scores")] --> obs["evolution.observe"]
  obs --> diag["evolution.diagnose<br/>(rules + DecisionProvider)"]
  diag --> hyp["evolution.hypotheses<br/>(role HypothesisDesigner)"]
  hyp --> cand["evolution.candidates<br/>(patch theo allowlist)"]
  cand --> relx["releases: manifest mới"]
  relx --> expr["evolution.experiments<br/>(exp-worker)"]
  expr --> gate["evolution.promotion<br/>(G0..G7)"]
  appr[("approvals")] --> gate
  gate --> imp["releases import<br/>(nie_exp sang nie, tính lại hash)"]
  imp --> ch["releases: channel pointer"]
```

`evolution` có entrypoint riêng. API production không import `evolution`: chủ sở hữu duyệt candidate bằng một dòng `approvals` (qua `application`), `PromotionController` đọc dòng đó rồi mới đổi channel. [PROPOSAL] Cách tách này giữ nguyên quy tắc "nothing imports `evolution`". Bảng thí nghiệm (`candidates`, `experiments`, `experiment_trials`, kết quả gate) nằm ở DB `nie_exp`; `approvals`, `release_channels`, `promotions`, `rollback_events` nằm ở DB `nie`, hai bảng cuối do `releases` sở hữu (`04-domain-and-data-model.md`). `PromotionController` vì vậy là lệnh one-shot tin cậy đọc cả hai, không chạy trong `exp-worker`; gate và `candidates.status` ghi bằng role `nie_ctl`, `exp-worker` (role `nie_exp`) chỉ chèn trial thô. Đối soát hai DB: `10-experiment-versioning-and-promotion.md`.

## 4. Ranh giới module

Đường dẫn đích là `packages/nie_core/<module>`. Cột "Ghi bảng" là chủ sở hữu duy nhất của INSERT/UPDATE.

| Module | Trách nhiệm | Ghi bảng | Giao diện công khai chính |
|---|---|---|---|
| `platform` | config, DB engine, logging, id, artifact store | `artifacts` | `ArtifactStore.put(bytes, kind, data_class) -> sha256` |
| `policy` | rights, quyết định egress, capability check | `rights_grants`, `egress_events` | `check_egress(...)`, `require_ops(project_id, ops, provider)` |
| `gateway` | port, adapter, provider profile, ledger, budget, slot | `model_invocations`, `budget_accounts`, `llm_slots` | `GenerationProvider.generate`, `EgressGuard`, port `ReleaseRouteLookup`, `RunFence` |
| `decisions` | `DecisionProvider` (rules, llm_json, jev) | `decision_invocations` | `decide(question, state) -> TypedDecision` |
| `projects` | project hai chế độ, corpus | `novel_projects`, `writing_projects` | CRUD, settings |
| `sources` | import, parse, segment, gắn ấn bản và căn đoạn | `novel_sources`, `source_revisions`, `source_chapters`, `source_passages`, `project_sources`, `passage_alignments` | `import_revision`, `passages(revision_id, ...)` |
| `knowledge` | pass phân tích, entity, đề xuất delta | `source_notes`; định nghĩa kiểu `CanonDelta` | `analyze(...) -> CanonDelta` |
| `canon` | branch, commit, kiểm delta, snapshot | `canon_branches`, `canon_commits`, `entities`, `entity_aliases`, `entity_merges`, `assertions`, `evidence_refs`, `events`, `event_participants`, `temporal_relations`, `knowledge_states`, `threads`, `canon_conflicts`, `chapters`, `chapter_revisions`, `narrative_summaries` [PROPOSAL, theo 04] | `CommitService.commit(...)`, `queries.snapshot(branch, seq)`, port `StepCompletion`, `FindingSink` |
| `retrieval` | context pack, FTS, filter boundary | `context_packs` | `build_context_pack(branch, seq, position, scene_spec, token_budget)` |
| `workflow` | queue, run, step, lease | `workflow_runs`, `workflow_steps`, `worker_heartbeats` | `enqueue`, `claim`, `run_step(key, input_sha, fn)` |
| `releases` | manifest, channel, prompt bundle, `releases import`, promote/rollback | `prompt_bundles`, `harness_releases`, `release_channels`, `release_status`, `promotions`, `rollback_events` | `resolve(channel) -> Release` |
| `agents` | envelope, role registry, tool broker | (không) | `RoleRunner.run(envelope) -> ResultEnvelope` |
| `evaluation` | validator, AI judge, human study | `findings`, `evaluation_suites`, `evaluation_runs`, `evaluation_outputs`, `scores`, `reader_*`, `holdout_evaluations` (DB `nie_eval`) | `validate(draft) -> list[Finding]` |
| `writing` | planner, drafting, review, revision, điều phối commit, strategy theo mode | `chapter_plans`, `planning_artifacts`, `drafts`, `approvals` (qua use case) | step handler, `ModeStrategy` |
| `application` [PROPOSAL] | use case xuyên module, thay `services/` hiện tại | `decision_log`, `audit_events` | hàm use case, mỗi hàm một transaction |
| `evolution` | observe, diagnose, hypothesis, candidate, experiment, promotion | `hypotheses`, `candidates`, `experiments`, `experiment_trials` | CLI riêng |

Bảng dữ liệu cụ thể: `04-domain-and-data-model.md`. [PROPOSAL] Chủ sở hữu ghi của `entities`/`entity_aliases` là `canon` (chúng đi cùng transaction commit); `knowledge` chỉ đề xuất.

Hoãn tới khi có nhu cầu thật: `temporal_relations`, `event_participants`, `narrative_summaries`, `llm_slots` (semaphore trong tiến trình cho tới khi `exp-worker` chạy), channel `canary`/`experiment` (P6), React.

ORM model chuyển từ `db/models/` vào từng module (`<module>/models.py`); `platform` giữ `Base` và session factory.

## 5. Chiều phụ thuộc và contract import-linter

Tầng trên được import tầng dưới, không ngược lại. Phác thảo cho `pyproject.toml` (cấu hình import-linter, chưa chạy thử vì chưa có cấu trúc module đích):

```toml
[tool.importlinter]
root_packages = ["nie_core", "nie_api", "nie_worker"]
include_external_packages = true

[[tool.importlinter.contracts]]
name = "core-layers"
type = "layers"
layers = [
  "nie_core.evolution",
  "nie_core.application",
  "nie_core.writing",
  "nie_core.evaluation",
  "nie_core.agents",
  "nie_core.releases | nie_core.workflow",
  "nie_core.retrieval",
  "nie_core.canon",
  "nie_core.knowledge",
  "nie_core.sources",
  "nie_core.projects",
  "nie_core.decisions",
  "nie_core.gateway",
  "nie_core.policy",
  "nie_core.platform",
]

[[tool.importlinter.contracts]]
name = "nothing-imports-evolution"
type = "forbidden"
source_modules = ["nie_api", "nie_worker"]
forbidden_modules = ["nie_core.evolution"]

[[tool.importlinter.contracts]]
name = "no-web-framework-in-core"
type = "forbidden"
source_modules = ["nie_core"]
forbidden_modules = ["fastapi", "starlette"]

[[tool.importlinter.contracts]]
name = "only-adapters-talk-to-vendors"
type = "forbidden"
source_modules = ["nie_core", "nie_api", "nie_worker"]
forbidden_modules = ["httpx", "openai", "anthropic", "typesafe_sdk", "requests", "socket"]
allow_indirect_imports = true
ignore_imports = [
  "nie_core.gateway.adapters.* -> httpx",
  "nie_core.decisions.adapters.* -> httpx",
  "nie_worker.main -> socket",  # chỉ gethostname() cho worker id
]

[[tool.importlinter.contracts]]
name = "api-calls-application-only"
type = "forbidden"
source_modules = ["nie_api"]
forbidden_modules = [
  "nie_core.writing", "nie_core.canon", "nie_core.knowledge", "nie_core.sources",
  "nie_core.gateway", "nie_core.decisions", "nie_core.workflow",
]
allow_indirect_imports = true

[[tool.importlinter.contracts]]
name = "canon-tables-are-private"
type = "forbidden"
source_modules = [
  "nie_core.writing", "nie_core.application", "nie_core.evaluation", "nie_core.agents",
  "nie_core.retrieval", "nie_core.knowledge", "nie_api", "nie_worker",
]
forbidden_modules = ["nie_core.canon.models"]
allow_indirect_imports = true
```

`urllib.request` và `http.client` cũng bị cấm ngoài adapter. [ASSUMPTION] import-linter chỉ cấm được package ngoài ở mức gốc, trong khi `urllib.parse` là hợp lệ (`source/epub.py:16`), nên hai module con này kiểm bằng một test quét AST các lệnh import.

Bất biến kiến trúc (kèm cách kiểm):

1. INV-ARCH-01: chỉ `canon.CommitService` ghi bảng canon. Kiểm bằng contract `canon-tables-are-private` cộng một test quét mã tìm `insert(`/`update(` trên model canon ngoài `canon/`. import-linter một mình không chứng minh được điều này.
2. INV-ARCH-02: chỉ adapter của `gateway` và `decisions` mở kết nối tới nhà cung cấp. Adapter `jev` vẫn phải đi qua `gateway.EgressGuard` (egress, slot, budget, ledger) để ADR-016 chỉ có một điểm kiểm.
3. INV-ARCH-03: `nie_core` không import FastAPI.
4. INV-ARCH-04: không module nào ngoài CLI của chính nó import `evolution`.
5. INV-ARCH-05: `evaluation` không import `writing` (đánh giá không tin vào tuyên bố nội bộ của writer). Contract `core-layers` đã đảm bảo.
6. INV-ARCH-06: domain module không import SDK nhà cung cấp.
7. INV-ARCH-07: `gateway` và `canon` không import `releases`, `workflow`, `evaluation`; chỉ dùng port ở mục 3.1. Contract `core-layers` đã đảm bảo.

Test: chạy `lint-imports` trong CI và trong `scripts/dev.ps1`; thêm một test cố tình tạo import sai trong fixture tạm để chắc contract thực sự bắt lỗi.

## 6. Ánh xạ module hiện tại sang đích

Sự thật về mã hiện tại [VERIFIED], đường dẫn tương đối trong `Documents\novel-intelligence-engine`; `core/` = `packages/nie_core/`.

| Hiện tại | Bằng chứng | Đích | Cách làm | Phase |
|---|---|---|---|---|
| `core/llm/types.py` | port một hàm `complete` (`llm/types.py:45-53`) | `gateway/ports` | thay bằng `GenerationRequest`/`GenerationResult` | P2 |
| `core/llm/openai_compat.py` | tự retry 4 lần (`openai_compat.py:65-95`), không đọc `finish_reason` | `gateway/adapters/openai_compat` | refactor, chuyển retry từ adapter lên `gateway` | P2 |
| `core/llm/budget.py` | check rồi mới ghi (`budget.py:82-114`) | `gateway/budget` | reservation nguyên tử (sửa D6) | P1 |
| `core/llm/pricing.py`, `factory.py` | giá và provider trong code (`factory.py:11-22`) | `configs/providers/*.yaml` + `gateway/profiles` | chuyển sang dữ liệu | P2 |
| `core/llm/mock.py` | dry run ghi canon thật (D9) | `gateway/adapters/mock` | giữ, thêm cô lập dry run | P1 |
| `core/writing/engine.py` | một lớp làm bible, plan, scene, review, commit (`engine.py:133-508`) | `writing/{planner,drafting,review,revision}`, `writing/modes/original` | tách theo step; fail closed | P1 (D2, D3), P4 |
| `core/writing/store.py` đọc | cửa sổ 120 fact (`store.py:79-150`) | `retrieval/` | thay bằng context pack theo tier | P3c |
| `core/writing/store.py` ghi | commit nguyên tử, idempotent (`store.py:244-321`) | `canon/CommitService` | giữ pattern, thêm branch, `head_seq`; engine hiện tại commit qua `CommitService` với `legacy.statement`, evidence từ P3b | P3a |
| `core/writing/gates.py` | gate thuần code (`gates.py:73`) | `evaluation/validators` | chuyển, ngưỡng theo genre profile | P2, P5 |
| `core/writing/runner.py`, `workers/.../main.py` | không fencing (`runner.py:79-125`); heartbeat mọi run của worker (`main.py:55-67`) | `workflow/` + `nie_worker` mỏng | lease + epoch + step | P1, P2 |
| `core/writing/prompts.py`, `core/source/prompts.py` | prompt inline, gắn cứng tiên hiệp (`writing/prompts.py:12,50`) | `prompts/` + `releases/` | file có version, genre profile | P2 |
| `core/writing/jsonutil.py` | tách JSON khỏi văn bản | `gateway` structured output | giữ, thêm validate schema | P2 |
| `core/writing/text.py` | tiện ích văn bản | `platform/text` [PROPOSAL] | di chuyển | P2 |
| `core/source/epub.py` | khoá chương theo số (`epub.py:108-131`) | `sources/parsers/epub` | khoá theo volume + chapter (D8); `study.py`, `store.py`, `create_continuation` đổi sang `position` cùng lúc | P1 |
| `core/source/importer.py`, `cli.py` | tạo continuation không kiểm quyền (`importer.py:95-131`, `cli.py:39-54`) | `sources/` + `application/` | thêm rights gate (D1) | P1 |
| `core/source/study.py` | gửi nguyên chương tới LLM (`study.py:181-223`) | `knowledge/analysis` + `writing/modes/continuation` | tách pass, evidence, cutoff | P3b, P4 |
| `core/services/` | use case, mỗi hàm một transaction (`services/writing.py:1`) | `application/` [PROPOSAL] | đổi tên, giữ hành vi | P2 |
| `core/schemas/` | DTO của API | `nie_api/schemas` | chuyển ra composition root | P4 |
| `core/db/` | `base.py`, `session.py`, `models/` | `platform/db`, `<module>/models.py` | tách model theo chủ sở hữu | P3a-P3c |
| `core/config.py`, `logging.py`, `health.py`, `errors.py`, `domain/enums.py` | health kiểm Redis (`health.py:36-42,96`) | `platform/`; enum về module sở hữu | bỏ check Redis | P2 |
| `apps/api/src/nie_api` | 3 router, `/reader` (`main.py:148-158`) | giữ tại chỗ | mở rộng endpoint | P4 |
| `prompts/`, `configs/` | chỉ có `.gitkeep` | prompt bundle, provider/genre profile | lấp đầy | P2 |

Quy tắc di chuyển: mỗi bước giữ unit test hiện có xanh (mốc: 125 test pass, do agent audit chạy; integration test chưa chạy). Không có bước "viết lại từ đầu". Bật contract import-linter ở P2 với `ignore_imports` tạm cho code chưa chuyển, rồi xoá dần.

## 7. Triển khai trên máy thật

Máy [VERIFIED 2026-12-10]: Windows 11 Pro 10.0.26300, i7-10610U 4C/8T, 15.6 GB RAM (còn trống 4.8 GB lúc kiểm), chỉ Intel UHD, 169.7 GB trống trên C:. Docker 29.7.2 có sẵn nhưng daemon chưa chạy lúc kiểm; không có `psql` cục bộ; Python trên host là 3.14.6, image app dùng `python:3.13-slim` (`Dockerfile:1`).

```mermaid
flowchart TB
  subgraph host["Máy Windows 11"]
    br["Trình duyệt"]
    subgraph dd["Docker Desktop [ASSUMPTION: backend WSL2]"]
      apic["api, mem 768m"]
      wkc["worker, mem 1536m"]
      pgc["postgres, mem 2g"]
      expc["exp-worker, mem 1g<br/>(profile experiment)"]
    end
    d1[/"./data"/]
    d2[/"./data_exp"/]
    d3[/"holdout ngoài repo"/]
    d4[/"đĩa backup thứ hai"/]
  end
  br -->|"127.0.0.1:8000"| apic
  apic --- pgc
  wkc --- pgc
  expc --- pgc
  apic --- d1
  wkc --- d1
  expc --- d2
  d3 -.->|"chỉ mount cho eval, read-only"| dd
  d1 -.->|"backup hằng ngày"| d4
```

| Service | Hiện tại [VERIFIED] | Đích | Lý do |
|---|---|---|---|
| `postgres` | `pgvector/pgvector:pg16`, `mem_limit 2560m`, `127.0.0.1:5432` (`docker-compose.yml:28-52`) | giữ image, `mem_limit` 2g; thêm DB `nie_exp`, `nie_eval`; role `nie_owner`, `nie_app`, `nie_exp`, `nie_ctl`, `nie_eval` | khớp kế hoạch bộ nhớ |
| `redis` | `docker-compose.yml:59-65` | xoá (OD-07) | chỉ dùng cho health check |
| `migrate` | `docker-compose.yml:72-74` | giữ | |
| `api` | `mem_limit 768m`, `127.0.0.1:8000` (`docker-compose.yml:81-89`) | giữ | |
| `worker` | `mem_limit 2g` (`docker-compose.yml:104-113`) | 1536m | |
| `exp-worker` | chưa có | profile `experiment`, 1g | cô lập candidate |
| `eval` | chưa có | `docker compose run --rm eval` | holdout one-shot |

Ràng buộc vận hành:

1. Tổng trần bộ nhớ khi chạy production là khoảng 4.3 GB; thêm `exp-worker` thành 5.3 GB, lớn hơn 4.8 GB trống đo được. `mem_limit` là trần chứ không phải cấp phát, nhưng vẫn không chạy experiment cùng lúc với run production nặng. [ASSUMPTION] Phải đo RSS thực ở P2.
2. Không GPU: không chạy model cục bộ trong phạm vi P0-P6.
3. Không bao giờ `docker compose down -v` (mất `pgdata`). Backup và restore drill: `14-observability-cost-and-operations.md`.
4. `Dockerfile:32` bind `0.0.0.0` bên trong container; an toàn phụ thuộc việc compose chỉ publish loopback. [PROPOSAL] Thêm kiểm tra khởi động: nếu `NIE_API_ALLOWED_HOSTS` có host không phải loopback mà chưa đặt token thì từ chối chạy.
5. Máy ngủ giữa chừng là tình huống bình thường: lease hết hạn, run được claim lại với epoch mới (`12-workflow-state-machines.md`).

## 8. Test kiến trúc

1. `lint-imports` xanh; fixture import sai phải làm nó đỏ.
2. Container `exp-worker`: không đọc được `data/originals`, `CONNECT nie` bị từ chối, không có biến env chứa key production. Lệnh `eval`: `CONNECT nie` bị từ chối.
3. Khởi động toàn bộ stack không có Redis, `/api/v1/health/ready` trả 200.
4. Quét `compose config`: mọi `ports` publish bắt đầu bằng `127.0.0.1:`.

## Mở/Chưa xác minh

- OD-07: bỏ Redis (khuyến nghị: bỏ).
- OD-08: UI mở rộng trang tĩnh đến P4, sau đó React + Vite cho màn review.
- OD-05: họ model thứ hai cho judge; chưa chọn nhà cung cấp nên container diagram không có endpoint cụ thể.
- OD-10: bản thiết kế này được copy vào `docs/design` của app, ADR đánh số từ 013.
- Module `application` là [PROPOSAL]: tài liệu yêu cầu UI/API chỉ gọi application service nhưng danh sách module chuẩn không đặt tên cho tầng này.
- Chưa xác minh: contract import-linter chưa được chạy; Docker daemon chưa chạy nên chưa đo bộ nhớ, chưa kiểm profile `experiment`; backend WSL2 của Docker Desktop chưa kiểm tra.
