# 05. Hai chế độ viết: lõi chung, strategy, workflow và API

Tài liệu này quyết định: `ORIGINAL_CREATION` và `NOVEL_CONTINUATION` dùng chung một vòng viết chương và một lõi canon; khác biệt nằm trong một interface `ModeStrategy`.
Nó định nghĩa các stage (input, output, schema, lỗi), cổng quyền của continuation, và các endpoint mở rộng từ `/api/v1` hiện có.
Evolution Engine không phải chế độ viết thứ ba.

Liên quan: `04-domain-and-data-model.md`, `06-narrative-memory-and-canon.md`, `07-agent-and-tool-contracts.md`, `12-workflow-state-machines.md`, `13-security-rights-and-data-flow.md`.

## 1. Lõi chung và phần riêng

| Lõi chung (một bản duy nhất) | Phần riêng theo mode (`ModeStrategy`) |
|---|---|
| project + `canon_branches` + `canon_commits` | cách khởi tạo branch |
| `context_packs`, retrieval theo tier | scene spec, boundary filter |
| vòng viết chương, validator, reviewer, revision | stage trước khi viết |
| `drafts`, `findings`, `approvals`, `planning_artifacts`, `CommitService` | approval policy mặc định |
| `workflow_runs`/`workflow_steps`, budget, ledger | quyền (rights ops) cần cho từng hành động |
| gateway, releases, evaluation | validator bổ sung |

| | `ORIGINAL_CREATION` | `NOVEL_CONTINUATION` |
|---|---|---|
| Branch | `ORIGINAL` | một `SOURCE` mỗi project (chỉ nhận `IMPORT`/`CORRECTION`, evidence từ mọi revision đã gắn) + một hay nhiều `CONTINUATION` |
| Nguồn sự thật | quyết định người dùng + chương đã nhận | passage nguồn có evidence + chương đã nhận trên branch |
| Approval mặc định | `AUTO_GATED` (OD-01) | `HUMAN` |
| Điều kiện quyền | grant nội dung project, ghi sau bước đồng ý lúc tạo project | grant `DERIVATIVE_GENERATION` còn hiệu lực |
| `first_chapter` | 1 | chương cuối trước boundary + 1 |

```python
class ModeStrategy(Protocol):
    mode: ProjectMode
    default_approval_policy: ApprovalPolicy          # HUMAN | AUTO_GATED

    def required_ops(self, action: ModeAction) -> frozenset[RightsOp]: ...
    def initial_branches(self, project: ProjectView) -> list[BranchSpec]: ...
    def setup_steps(self, project: ProjectView) -> list[StepSpec]: ...
    def next_plan_spec(self, branch: BranchView) -> PlanSpec: ...
    def scene_spec(self, plan: ChapterPlanView, index: int) -> SceneSpec: ...
    def extra_validators(self) -> list[ValidatorId]: ...
    def commit_preconditions(self, draft: DraftView) -> list[Problem]: ...
```

Bất biến chung:

1. INV-MODE-01: draft có finding `BLOCKER` đang `OPEN` không bao giờ cập nhật canon, ở cả hai policy.
2. INV-MODE-02: validator hoặc reviewer không chạy được thì coi là chưa qua (fail closed). Finding của `review.unavailable`, `review.schema_invalid`, `V-BND-01`, `V-INJ-01` và finding quyền/an toàn không dismiss được; chỉ gỡ bằng lần chạy lại thành công, `CommitService` thi hành.
3. INV-MODE-03: đường commit chọn theo trạng thái draft, không chỉ theo policy của branch. Draft `HUMAN_REVIEW` cần dòng `approvals` gắn đúng hash draft và hash delta, ghi `approval_mode=HUMAN` + `approved_by`, trên mọi branch. Draft `REVIEWING` chỉ commit được khi branch `AUTO_GATED` có standing approval của chủ sở hữu còn hiệu lực, ghi `approval_mode=AUTO_GATED`; branch `AUTO_GATED` thiếu standing approval thì draft sang `HUMAN_REVIEW`.
4. INV-MODE-04: continuation không ghi gì vào branch `SOURCE`; retcon là branch mới hoặc commit `RETCON` trên branch của chính nó.
5. INV-MODE-05: một branch có tối đa một run đang hoạt động (chưa ở trạng thái terminal).

## 2. Vòng viết chương (chung)

```mermaid
sequenceDiagram
  autonumber
  participant W as worker
  participant RT as retrieval
  participant WR as Writer
  participant VA as validators
  participant RV as reviewers (Continuity, Literary)
  participant EX as Extractor
  participant CS as CommitService
  participant U as Chủ sở hữu
  W->>RT: build_context_pack(branch, seq, position)
  RT-->>W: ContextPack (hash)
  loop mỗi cảnh
    W->>WR: N ứng viên (workflow_params.scene_candidates)
    WR-->>W: prose
  end
  W->>W: ghép chương, cố định artifact_sha256
  W->>VA: validate
  W->>RV: review
  loop còn BLOCKER sửa được bằng văn và revision dưới 2
    W->>W: RevisionPlanner lập brief
    W->>W: Editor sửa, hash mới
    W->>VA: validate lại toàn bộ
    W->>RV: review lại
  end
  W->>EX: trích canon delta gắn hash
  EX-->>W: delta + quote (artifact, chưa ghi bảng canon)
  W->>CS: verify evidence và mâu thuẫn typed
  alt còn BLOCKER
    W-->>U: draft HUMAN_REVIEW, run WAITING_FOR_INPUT
    U->>CS: xử lý finding, approve (hash draft + hash delta)
    CS->>CS: commit approval_mode=HUMAN
  else AUTO_GATED có standing approval còn hiệu lực
    W->>CS: commit approval_mode=AUTO_GATED
  else policy HUMAN hoặc thiếu standing approval
    W-->>U: draft HUMAN_REVIEW, run REVIEW_REQUIRED
    U->>CS: approve (hash draft + hash delta)
    CS->>CS: commit approval_mode=HUMAN
  end
  Note over CS: một transaction: lock branch, so head_seq, commit seq+1, ghi chương, entity, assertion, evidence
```

Khác với hiện tại [VERIFIED]: chương hỏng vẫn được commit với cờ `accepted_with_flags` (`writing/engine.py:477-499`), judge trả JSON hỏng thì coi như sạch (`writing/engine.py:379-393`), bản sửa không qua lại gate theo cảnh (`writing/engine.py:447`).

Giữ lại từ hiện tại: hai bản nháp mỗi cảnh, xáo thứ tự rồi chọn (`writing/engine.py:289-346`), nhưng người chọn là `LiteraryReviewer` ở chế độ so cặp; số ứng viên là `workflow_params.scene_candidates`. Chương đã commit thì bỏ qua khi resume.

Chi tiết trạng thái draft và run: `12-workflow-state-machines.md`. Hai điểm cần cho tài liệu này:

- Draft chỉ chuyển sang `ACCEPTED` trong cùng transaction commit. Extract và kiểm evidence/mâu thuẫn chạy trước quyết định duyệt, nên một dòng `approvals` phủ cả hash draft và hash delta; không có lượt duyệt delta riêng. Trước commit, delta chỉ là artifact.
- [PROPOSAL] `REQUEST_CHANGES` đưa draft từ `HUMAN_REVIEW` về `REVISION_REQUIRED`; số lần sửa do người yêu cầu không tính vào giới hạn 2 lần tự động.

## 3. Original Creation

### 3.1 Ba kiểu lập kế hoạch

[PROPOSAL] `planning_style` nằm trong `writing_projects.brief_json` (không thêm cột).

| Kiểu | Trước khi viết | Rolling plan | Canon |
|---|---|---|---|
| `OUTLINE_FIRST` | bible đầy đủ + arc/act toàn truyện | 3-8 chương (`plan_horizon_chapters`) | bible được duyệt thành commit |
| `DISCOVERY` | bible tối thiểu: premise, nhân vật chính, giọng, điều cấm | 1 chương | chỉ ghi điều đã xảy ra và quyết định đã xác nhận; suy diễn để `HYPOTHESIS` |
| `HYBRID` (mặc định [PROPOSAL]) | bible + arc gần | 3-5 chương | như `OUTLINE_FIRST` cho phần đã duyệt |

`DISCOVERY` và `HYBRID` có synthesis checkpoint mỗi `synthesis_checkpoint_every` chương (mặc định 5): hệ thống đề xuất tổng hợp, câu hỏi mở và tuyến chưa trả; người dùng chọn điều nào được khoá. Brainstorm không bao giờ tự thành canon.

```mermaid
flowchart TD
  o1["O1 Intake"] --> o2["O2 Làm rõ ý định"]
  o2 --> o3["O3 Concept"]
  o3 --> o4["O4 Story bible"]
  o4 --> o5["O5 Duyệt và commit bible"]
  o5 --> d{"planning_style"}
  d -->|"OUTLINE_FIRST / HYBRID"| o6["O6 Plot architecture"]
  d -->|"DISCOVERY"| o7["O7 Chapter plan"]
  o6 --> o7
  o7 --> o8["O8 Vòng viết chương"]
  o8 --> c{"tới checkpoint?"}
  c -->|"có"| cp["Synthesis checkpoint"]
  c -->|"không"| e{"đạt tiêu chí kết?"}
  cp --> e
  e -->|"chưa"| o7
  e -->|"rồi"| o9["O9 Ending audit"]
```

### 3.2 Stage contracts

Schema id `nie.*.v1` là [PROPOSAL] (xem `07-agent-and-tool-contracts.md`).

| Stage | Input | Output (schema) | Role | Lỗi và trạng thái |
|---|---|---|---|---|
| O1 Intake | form: premise, genre, độc giả, tone, chủ đề, thế giới, nhân vật (muốn, cần, khuyết), xung đột, độ dài, giới hạn nội dung, điều cấm bắt chước | `brief_json`; trường thiếu để trống | (code) | 422 nếu thiếu `title` |
| O2 Làm rõ | brief | `nie.question_set.v1`: câu hỏi trọng tâm + phương án; được bỏ qua | `Planner` | bỏ qua được; không tự bịa ràng buộc cứng |
| O3 Concept | brief + trả lời | `nie.concept_set.v1`: >= 3 hướng khác hẳn nhau (xung đột, động cơ chủ đề, lời hứa, rủi ro) | `Planner` | `INVALID_SCHEMA` thì `FAILED`; không tự lấy phương án đầu |
| O4 Bible | concept được chọn/ghép | `nie.story_bible.v1`: mục `approved` và `provisional` tách riêng; world rules, hồ sơ nhân vật, quan hệ, phe, timeline, motif, bí mật + ai biết, arc, câu hỏi mở | `Planner` | bible rỗng hoặc thiếu mục bắt buộc: `SEMANTIC_INVALID` |
| O5 Commit bible | bible + `approvals` | `canon_commit` kind `DECISION`: entities, assertions `origin=USER` (người sửa) hoặc `GENERATED` (đã duyệt), `pinned` cho bất biến, threads, knowledge | (CommitService) | xung đột nội bộ tạo `canon_conflicts`, chặn commit |
| O6 Plot | bible commit | cung truyện, plotline, turning point, reveal, sổ setup/payoff; không ép ba hồi | `Planner` | như O4 |
| O7 Plan | snapshot + plot | `nie.chapter_plan.v1` vào `chapter_plans` (`branch_id`, `version`, `status`): mục đích, 2-6 cảnh (goal, conflict, turn), thay đổi trạng thái, reveal bắt buộc/cấm, móc kết | `Planner` | không có chương hợp lệ: `SEMANTIC_INVALID` (hiện tại `writing/engine.py:67-99`) |
| O8 Chương | plan + context pack | draft, findings, commit | `Writer`, `Editor`, reviewers, `Extractor` | mục 2 |
| O9 Kết | thread ledger, promises | báo cáo thread chưa trả; người dùng đóng, hoãn hoặc viết thêm | `ContinuityReviewer` | số chương đạt mốc không tự đồng nghĩa hoàn thành |

Output trước khi viết được lưu ở `planning_artifacts` (`04-domain-and-data-model.md`): `project_id`, `branch_id`, `kind`, `version`, `status`, `artifact_sha256`, `based_on_seq`. `kind` là `CONCEPT_SET` (O3), `BIBLE` (O4), `PLOT` (O6); continuation dùng `BOUNDARY_SNAPSHOT`, `STYLE_PROFILE`, `COVERAGE` (C4, C6) và `STRATEGY_SET` (C7). `approvals.subject_id` trỏ tới các dòng này.

Quyết định O3, O5 và duyệt plot [PROPOSAL] luôn cần hành động `HUMAN`; standing approval của `AUTO_GATED` chỉ phủ commit chương. Hiện tại premise do judge tự chọn (`writing/engine.py:223-238`).

Dữ liệu cũ `writing_projects.bible_md` trở thành view sinh ra từ canon; không còn là nguồn sự thật (cách backfill ở `04-domain-and-data-model.md`).

## 4. Novel Continuation

### 4.1 Cổng quyền

Trạng thái `UNKNOWN`, `RESEARCH_ONLY`, `AUTHORIZED`, `REVOKED`, `EXPIRED` được suy ra từ `rights_grants` (quy tắc suy ra ở `13-security-rights-and-data-flow.md`). Upload hay lời cam đoan không chứng minh quyền; hệ thống chỉ ghi nhận.

| Hành động | `permitted_ops` cần | Chạy được khi |
|---|---|---|
| tạo project (vỏ) | không cần grant có trước | luôn; ghi grant nội dung project sau khi người dùng đồng ý |
| parse, segment file import (cục bộ) | `INGEST` | có grant active cho `INGEST` (không phụ thuộc status) |
| phân tích bằng LLM ngoài | `ANALYZE`, `EXTERNAL_PROCESSING` (provider có tên) | `RESEARCH_ONLY`, `AUTHORIZED` |
| strategy, tạo branch continuation, plan, draft, commit | `DERIVATIVE_GENERATION` + `EXTERNAL_PROCESSING` | chỉ `AUTHORIZED` |
| export | `EXPORT` | `AUTHORIZED` |
| đưa vào benchmark | `BENCHMARK_USE` | chỉ khi grant ghi rõ |

Điểm kiểm: tạo continuation (tức C8), enqueue run, đầu mỗi step, egress của gateway (quyết định cuối), commit, export. Bị từ chối thì run sang `BLOCKED_RIGHTS`.

Gateway mặc định từ chối, nên tạo project ở **cả hai mode** có một bước đồng ý tường minh: màn hình (hoặc cờ) hiển thị luồng dữ liệu (provider, vùng xử lý, loại nội dung, kể cả bản nháp và brief), rồi mới ghi grant nội dung project (`source_revision_id` null, `basis=OWN_WORK`, `permitted_ops` gồm `INGEST`, `ANALYZE`, `EXTERNAL_PROCESSING`, `DERIVATIVE_GENERATION`, `EXPORT`, `allowed_providers` = provider đã công khai). Đây cũng là cách đồng ý theo OD-03 được ghi nhận. Không đồng ý thì không có grant và mọi lời gọi ra ngoài bị từ chối. Grant này không bao sách import: continuation vẫn cần grant theo từng revision. P1 có thêm CLI `nie rights grant|revoke|status`.

Hiện trạng [VERIFIED]: không có cổng nào (D1). `python -m nie_core.source.cli <file>` tạo continuation và worker gửi nguyên chương cho LLM (`source/cli.py:39-54`, `source/study.py:181-223`); `external_content_allowed` (`schemas/projects.py:21`) không được đọc. Sách đã import trên đĩa: trạng thái `UNKNOWN`, chặn đến khi có grant (OD-02). Sửa này thuộc P1, không chờ lõi mới.

### 4.2 Luồng

```mermaid
flowchart TD
  c0["C0 Tạo project"] --> c1["C1 Upload kèm attestation"]
  c1 --> g1{"grant có INGEST?"}
  g1 -->|"không"| x1["BLOCKED_RIGHTS<br/>(chỉ tính hash)"]
  g1 -->|"có"| c2["C2 Ghi grant + revision, parse cục bộ"]
  c2 --> c3["C3 Segment passage"]
  c3 --> c5["C5 Chọn boundary"]
  c5 --> g2{"ANALYZE + EXTERNAL_PROCESSING?"}
  g2 -->|"không"| x1
  g2 -->|"có"| c4["C4 Phân tích nhiều pass (đến boundary)"]
  c4 --> c6["C6 Boundary snapshot + duyệt"]
  c6 --> g3{"AUTHORIZED + DERIVATIVE_GENERATION?"}
  g3 -->|"không"| x2["Dừng ở phân tích"]
  g3 -->|"có"| c7["C7 Strategy alternatives"]
  c7 --> c8["C8 Chọn hướng, tạo branch CONTINUATION"]
  c8 --> c9["C9 Vòng viết chương, duyệt HUMAN"]
  c9 --> c10["C10 Export"]
```

C5 đứng trước C4 vì boundary quyết định phạm vi được đọc: mặc định là hết nguồn.

### 4.3 Stage contracts

| Stage | Input | Output | Role | Lỗi |
|---|---|---|---|---|
| C1-C2 Import | EPUB/text <= `max_upload_bytes` + attestation; grant gắn `source_revision_id`, ghi cùng transaction với revision | `novel_projects`, `novel_sources`, `source_revisions` (bất biến, sha256), `project_sources` (role `PRIMARY` hoặc `REFERENCE`, `authority_rank`), `source_chapters` (+`volume_index`, `chapter_index`, `position`); báo cáo: chương thiếu, số trùng, thứ tự nghi ngờ | code | EPUB hỏng: từ chối; số chương trùng giữa các quyển không được nuốt mất (D8, `source/epub.py:108-131`) |
| C3 Segment | revision | `source_passages` (paragraph, offset, `position`, sha256) | code | offset không khớp: `INTERNAL_DEFECT` |
| C5 Boundary | revision + chương/đoạn | `boundary_position` = `position` của đoạn cuối được đọc (mã hoá `ordinal * 10000 + paragraph_index`, định nghĩa ở `04-domain-and-data-model.md`) | người dùng | boundary ngoài phạm vi: 422 |
| C4 Phân tích | passage `position <= boundary_position`; batch không vắt qua boundary, assertion mang `horizon_position` (06) | delta + evidence, note theo batch, báo cáo coverage (`planning_artifacts` `COVERAGE`), conflict register | `Extractor` | batch lỗi: ghi vào coverage, run `PARTIAL`; không giả vờ đã đọc |
| C4 commit | delta đã verify | `canon_commit` kind `IMPORT` trên branch `SOURCE`, `approval_mode=IMPORT` | CommitService | quote không tìm thấy: assertion bị bỏ khỏi delta, finding `INFO`, đếm vào coverage; không có dòng `REJECTED` |
| C6 Snapshot | branch `SOURCE`, boundary | snapshot (`planning_artifacts` `BOUNDARY_SNAPSHOT`, `STYLE_PROFILE`): trạng thái nhân vật, ma trận tri thức, thread/promise mở, conflict chưa giải, style profile (đặc điểm khái quát), coverage; người dùng duyệt | code + `Planner` (diễn giải) | conflict vật chất chưa quyết: `WAITING_FOR_INPUT` |
| C7 Strategy | snapshot đã duyệt, ý người dùng | `nie.strategy_set.v1` (`planning_artifacts` `STRATEGY_SET`): 2-4 hướng (bảo thủ, bất ngờ có gài, theo nhân vật, theo chủ đề); mỗi hướng: promise trả/hoãn, thread bị chạm, arc, rủi ro mâu thuẫn, kỳ vọng độc giả, giả định cần duyệt; ghi rõ là giả thuyết, không phải ý tác giả gốc | `Planner` | `SEMANTIC_INVALID` nếu hướng thiếu trường hoặc trích fact ngoài snapshot |
| C8 Branch | hướng được chọn | `canon_branches` kind `CONTINUATION` (`parent_branch_id`, `fork_commit_seq`, `boundary_position`, `source_revision_id`, `approval_policy=HUMAN`) + commit `DECISION` | CommitService | grant hết hạn giữa chừng: `RIGHTS_DENIED` |
| C9 Chương | plan + context pack có boundary filter | draft, findings (thêm validator leakage, overlap), commit | như mục 2 | mặc định `HUMAN_REVIEW` |
| C10 Export | chương đã commit, op `EXPORT` | file trong `data/artifacts` | code | `RIGHTS_DENIED` |

Nhiều ấn bản hoặc bản dịch: mỗi bản là một `source_revision` riêng gắn vào project qua `project_sources`, cần grant riêng; một branch `SOURCE` của project nhận evidence từ tất cả. Căn đoạn giữa các bản ghi ở `passage_alignments(passage_a, passage_b, confidence, method)`, làm ở P4 và được phép làm tay. [PROPOSAL] `boundary_position` tính theo bản `PRIMARY`; passage của bản `REFERENCE` chỉ vào context khi đã căn tới passage `PRIMARY` không vượt boundary, chưa căn thì loại.

Các pass của C4 (theo pack, `docs/04-NOVEL-CONTINUATION.md` mục 4; cách ghi delta và evidence ở `06-narrative-memory-and-canon.md`): structural, entity, event, state, knowledge, world-rule, thread, style, synthesis. Mỗi `(pass, batch)` là một `workflow_step` idempotent; resume không trả tiền lại. [PROPOSAL] Khoá cache gồm revision, pass, batch, `boundary_position`, prompt bundle, model (hiện `source_notes` chỉ khoá theo model, thiếu version prompt). Ngân sách đọc có trần riêng; hết thì `PARTIAL` kèm coverage, người dùng quyết định đọc tiếp.

### 4.4 Chống rò tương lai

1. INV-CONT-01: mọi đọc passage, note, assertion, event, knowledge, summary cho C6-C9 đi qua một hàm filter duy nhất theo boundary, `retrieval.visible_scope(project_id, branch_id, seq, position)` (định nghĩa và bộ test canary đầy đủ ở `06-narrative-memory-and-canon.md`).
2. INV-CONT-02: dẫn xuất tổng hợp (arc digest, style profile, tóm tắt) chỉ tạo từ dữ liệu `<= boundary_position` và được khoá theo boundary.
3. INV-CONT-03: assertion được lọc theo `revealed_position`, không chỉ theo story time (flashback).
4. INV-CONT-04: biệt danh hay danh tính chỉ lộ sau boundary không được có trong context. `entities` không có cột tên: mọi tên là dòng `entity_aliases` có `added_commit_id`, `first_revealed_position` và phạm vi branch; tên hiển thị được suy ra bên trong `visible_scope`. `entities.notes` không đưa vào context của continuation vì không có vị trí lộ.
5. Đổi boundary sớm hơn tạo branch mới; không sửa branch cũ.
6. INV-CONT-05: với branch cha kind `SOURCE`, snapshot đọc các commit `IMPORT` và `CORRECTION` của cha tới head của cha (không chỉ tới `fork_commit_seq`), vẫn bị chặn bởi boundary và horizon; `context_packs` ghi `source_seq`. Nhờ vậy phân tích lại nguồn đến được branch continuation đã có.
7. INV-CONT-06: assertion và summary mang lineage `source_revision_ids`; `visible_scope` loại revision không còn grant active.

Hiện tại không rò được chỉ vì `first_chapter` luôn là cuối + 1 (`source/importer.py:95-131`); study đọc mọi chương và không có cutoff.

Test leakage canary: sách tổng hợp tự viết có một sự kiện, một biệt danh và một luật chỉ xuất hiện sau boundary; assert không token nào của chúng có trong request artifact của C6-C9.

### 4.5 Văn phong

Style profile chỉ gồm đặc điểm khái quát (nhịp, khoảng cách trần thuật, tỷ lệ thoại, kiểu reveal). Không đặt mục tiêu sao chép giọng riêng của một tác giả. Đoạn nguồn trong prompt là ngữ cảnh nối mạch, có trần độ dài; validator overlap tạo finding khi output trùng chuỗi dài với nguồn. [PROPOSAL] Ngưỡng ở `11-evaluation-and-human-benchmark.md`.

## 5. Run kinds

[PROPOSAL] giá trị `workflow_runs.kind` (danh sách chuẩn do `12-workflow-state-machines.md` chốt):

| kind | Mode | Branch khoá | Stage |
|---|---|---|---|
| `STORY_SETUP` | original | `ORIGINAL` | O2-O6 (dừng `WAITING_FOR_INPUT` tại mỗi điểm chọn) |
| `PLAN_CHAPTERS` | cả hai | branch viết | O7 |
| `WRITE_CHAPTERS` | cả hai | branch viết | O8, C9 |
| `SOURCE_ANALYSIS` | continuation | `SOURCE` | C3, C4, C6 |
| `STRATEGY` | continuation | `SOURCE` | C7 |

Run thí nghiệm và đánh giá (`EXPERIMENT`, `EVALUATION`) không phải mode viết; xem `12-workflow-state-machines.md`.

Mỗi step kiểm lại: cancel, quyền, ngân sách, `lease_epoch`. Revoke chuyển run sang `BLOCKED_RIGHTS` (không terminal), không bao giờ `CANCELLED`. Resume sau trạng thái terminal là run mới có `resumed_from_run_id`.

## 6. Use case UI

UI mở rộng trang tĩnh đến P4; React + Vite cho màn review (OD-08) hoãn tới khi cần. UI chỉ gọi endpoint dưới đây.

| Use case | Mode | Màn |
|---|---|---|
| Tạo truyện từ ý tưởng, trả lời câu hỏi, chọn/ghép concept | original | wizard |
| Duyệt, sửa, khoá story bible; xem plan; checkpoint | original | bible, plan |
| Ghi quyền, upload, xem coverage và conflict, chọn boundary | continuation | nguồn |
| Xem snapshot, ma trận tri thức, so sánh strategy, tạo branch | continuation | boundary, strategy |
| Xem draft, findings, canon delta; approve / reject / yêu cầu sửa | cả hai | review |
| Theo dõi run, tạm dừng, huỷ, chi phí | cả hai | dashboard |
| Đọc chương, xem canon theo thời điểm, sửa canon (override/retcon, gộp/tách entity, alias), sửa chữ chương đã commit, export | cả hai | reader |

## 7. API

Hiện có [VERIFIED], prefix `/api/v1`: `GET /health`, `GET /health/ready`; `POST|GET /projects`, `GET|PATCH /projects/{id}`; `POST|GET /writing/projects`, `GET /writing/projects/{id}`; `POST .../runs`, `POST .../runs/cancel`; `GET .../chapters`, `GET .../chapters/{number}`, `GET .../decisions`, `GET .../usage`, `GET .../bible` (`routers/writing.py:25-105`, `routers/projects.py:17-50`). Không có endpoint upload; import chỉ qua CLI.

Đề xuất [PROPOSAL], viết tắt `P` = `/writing/projects/{project_id}`. Mọi thay đổi đều tương thích ngược: trường mới có mặc định.

| Method + path | Việc | Ghi chú |
|---|---|---|
| `POST /writing/projects` (mở rộng) | thêm `mode` (mặc định `ORIGINAL_CREATION`), `approval_policy_default`, `genre_profile`, `data_class`, `planning_style`, cờ đồng ý gửi dữ liệu kèm provider đã công khai | có cờ thì ghi grant nội dung project; body cũ (`title`, `brief`, `budget_usd`) vẫn hợp lệ nhưng lời gọi ra ngoài bị từ chối tới khi có grant |
| `PATCH P` | đổi policy, genre profile | đổi policy ghi `audit_events` |
| `GET P/rights` | trạng thái suy ra + danh sách grant | |
| `POST P/rights/grants` | body theo `specs/rights-grant.v1.schema.json` (server gán `id`, `created_by`) | cho revision đã có và cho nội dung của project |
| `POST P/rights/grants/{grant_id}/revoke` | đặt `revoked_at` | run đang cần quyền đó sang `BLOCKED_RIGHTS`, `lease_epoch+1`, draft đang mở sang `BLOCKED_RIGHTS` |
| `POST P/source` | upload multipart gồm file và attestation (thư viện đã có trong `pyproject.toml`); ấn bản thêm kèm `role`, `authority_rank` | 403 nếu attestation không cho `INGEST` |
| `GET P/source/alignments`, `POST P/source/alignments` | xem, ghi tay căn đoạn giữa các ấn bản | [PROPOSAL] P4 |
| `GET P/source` | inventory, coverage | không trả văn bản nguồn hàng loạt |
| `POST P/runs` (mở rộng) | `{kind, chapters?, branch_id?}`; mặc định `WRITE_CHAPTERS` | 409 nếu branch đã có run |
| `GET P/runs`, `GET P/runs/{run_id}` | trạng thái, step, `error_code` | |
| `POST P/runs/{run_id}/pause`, `/resume`, `/cancel` | resume run terminal trả run mới | `POST P/runs/cancel` cũ giữ làm alias |
| `GET P/concepts`, `POST P/concepts/{set_id}/select` | O3 | |
| `GET P/bible` (mở rộng `?seq=`), `POST P/bible/proposals`, `POST P/bible/proposals/{id}/approve` | O4, O5 | |
| `GET P/plans`, `PATCH P/plans/{number}`, `POST P/plans/{number}/approve` | sửa tạo `version` mới | |
| `POST P/boundaries`, `GET P/boundaries/{id}`, `POST P/boundaries/{id}/approve` | C5, C6 | |
| `GET P/strategies`, `POST P/strategies/{id}/select` | tạo branch (C8) | 403 nếu không `AUTHORIZED` |
| `GET P/branches`, `POST P/branches` | branch thay thế / retcon | |
| `GET P/branches/{branch_id}/canon?seq=` | snapshot | |
| `POST P/branches/{branch_id}/corrections` | commit `CORRECTION`/`RETCON`, `origin=USER` | cần `expected_head_seq` |
| `POST P/branches/{branch_id}/entity-corrections` | [PROPOSAL] gộp, tách, thêm hoặc gỡ alias bằng commit `CORRECTION` (`entity_merges`, `entity_aliases`) | cần `expected_head_seq` |
| `POST P/chapters/{number}/revisions` | [PROPOSAL] sửa chữ chương đã commit trên cùng branch: commit `CORRECTION` + `chapter_revisions`, bản commit mới nhất nhìn thấy được thắng | chạy lại validator, gắn cờ evidence bị ảnh hưởng |
| `POST P/chapters/{number}/acknowledge-legacy` | [PROPOSAL] "acknowledge legacy chapter": commit `CORRECTION` nâng fact legacy và gỡ `FROZEN` | ngoại lệ duy nhất được commit trên branch `FROZEN`; không thêm dòng `chapters` |
| `GET P/conflicts`, `POST P/conflicts/{id}/resolve` | | |
| `GET P/drafts?status=`, `GET P/drafts/{draft_id}` | kèm findings và canon delta | |
| `POST P/drafts/{draft_id}/findings/{finding_id}/dismiss` | `{reason}` bắt buộc | 409 với finding không dismiss được (INV-MODE-02) |
| `POST P/drafts/{draft_id}/decision` | `{decision: APPROVE\|REJECT\|REQUEST_CHANGES, reason, expected_sha256, expected_delta_sha256, expected_head_seq}` | 409 nếu draft hoặc branch đã đổi |
| `GET P/chapters`, `GET P/chapters/{number}` (mở rộng `?branch_id=`) | mặc định branch viết chính | |
| `POST P/branches/{branch_id}/standing-approval`, `DELETE` cùng path | bật/tắt `AUTO_GATED` | `approvals.subject_type='BRANCH_POLICY'` |
| `POST P/exports` | C10 | 403 nếu thiếu `EXPORT` |

`approvals.subject_type` là danh sách đóng, viết hoa, có `CHECK` ở `04-domain-and-data-model.md`: `DRAFT`, `BRANCH_POLICY`, `STORY_BIBLE`, `CONCEPT_SET`, `PLAN`, `BOUNDARY`, `STRATEGY`, `CONFLICT`, `CANDIDATE`.

Lỗi giữ khuôn hiện có `{"error": {code, message, details, request_id}}` (`nie_api/main.py:101-113`): quyền 403 `RIGHTS_DENIED`, xung đột version hoặc run 409, ngân sách 409 `BUDGET_EXHAUSTED`, validate 422.

Bảo mật API: bind `127.0.0.1`, một người dùng, không auth. [PROPOSAL] mọi `POST` yêu cầu `Content-Type: application/json` hoặc header riêng, vì `POST .../runs/cancel` hiện không có body nên gọi chéo site được nếu biết UUID (suy ra khi đọc mã, chưa khai thác thử).

`nie_core.source.cli` giữ lại nhưng gọi cùng use case với API, nên cùng đi qua cổng quyền.

## 8. Test

1. Parametrize vòng viết chương trên cả hai strategy với mock provider.
2. Mỗi dòng trong bảng 4.1: không có grant, grant hết hạn, đã revoke, `RESEARCH_EXCEPTION`; assert không có HTTP call và run đúng trạng thái.
3. Draft có BLOCKER dưới `AUTO_GATED`: không có commit. Cùng draft sang `HUMAN_REVIEW`, dismiss được phép rồi approve: commit ghi `approval_mode=HUMAN`. `AUTO_GATED` thiếu standing approval: draft sang `HUMAN_REVIEW`. Dismiss finding `review.unavailable`: bị từ chối.
4. Hai request approve đồng thời cùng draft: đúng một commit.
5. Revoke giữa lúc đang viết: step kế tiếp `BLOCKED_RIGHTS`, không `CANCELLED`; ghi grant mới thì run về `QUEUED`.
6. Leakage canary (mục 4.4).
7. Body API cũ vẫn được chấp nhận.
8. Phân tích lại nguồn sau khi đã tạo branch continuation: context pack mới chứa assertion mới (INV-CONT-05).

## Mở/Chưa xác minh

- OD-01: approval mặc định của Original (khuyến nghị `AUTO_GATED` fail closed) và Continuation (`HUMAN`).
- OD-02: quyền đối với sách đã có trên đĩa; coi là `UNKNOWN` đến khi chủ sở hữu ghi grant.
- OD-03: provider nào được nhận loại dữ liệu nào, kể cả bản nháp chưa công bố. Gửi draft hoặc brief cần hành động đồng ý tường minh theo từng project (mục 4.1).
- OD-04: ngân sách; phân tích một bộ truyện dài bằng model `critic` chưa được ước lượng trên dữ liệu thật.
- OD-08: thời điểm chuyển UI sang React.
- OD-11: benchmark đầu tiên theo profile tiên hiệp tiếng Việt; lõi phải chạy theo `genre_profile` (hiện gắn cứng, `writing/prompts.py:12,50`).
- Chưa xác minh: chưa có sách nào được dùng để thử; chất lượng của các pass phân tích, coverage và độ chính xác boundary chỉ đo được khi triển khai. Integration test hiện có của app chưa được chạy.
