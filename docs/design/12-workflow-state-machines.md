# 12 — Workflow và state machine

Tài liệu này chốt: mọi state machine (run, step, draft, candidate và các máy phụ) kèm bảng chuyển trạng thái, catalogue step cho run viết, phân tích nguồn và thí nghiệm, idempotency, lease/fencing, retry theo error code, pause/cancel, concurrency và khôi phục sau crash.
Workflow chạy trên PostgreSQL (ADR-017): `workflow_runs` + `workflow_steps` + lease có `lease_epoch`; không Temporal, Celery, LangGraph, Redis.
Cột và ràng buộc: `04-domain-and-data-model.md`. Giao thức commit: `06-narrative-memory-and-canon.md`. Retry transport, slot, ngân sách: `08-model-gateway-and-decision-interface.md`.

Hiện trạng phải thay [VERIFIED, `Documents\novel-intelligence-engine`]: heartbeat làm tươi mọi run `running` của worker, kể cả run không còn được thực thi (`workers/src/nie_worker/main.py:55-67`), nên run mồ côi kẹt mãi (`main.py:133-138`); `worker_id` = hostname-pid (`main.py:30-31`); không fencing (`packages/nie_core/writing/runner.py:79-125`); checkpoint chỉ ở mức scene draft (`packages/nie_core/writing/engine.py:464-475`).

## 1. Bất biến

| ID | Bất biến |
|---|---|
| WF-1 | Trạng thái terminal của run (`SUCCEEDED`, `PARTIAL`, `FAILED`, `CANCELLED`) không bao giờ đổi. Làm tiếp = run mới có `resumed_from_run_id` |
| WF-2 | Mọi ghi domain do worker thực hiện đều nằm trong transaction đã kiểm `lease_epoch` (mục 12) |
| WF-3 | Không giữ transaction DB trong lúc gọi model hoặc chờ người |
| WF-4 | Step `SUCCEEDED` không chạy lại; kết quả đọc từ artifact |
| WF-5 | Mỗi branch có tối đa một run chưa terminal |
| WF-6 | Bước tiếp theo được suy ra từ trạng thái trong DB, không từ bộ nhớ tiến trình |
| WF-7 | Mọi chuyển trạng thái là `UPDATE ... WHERE status = :from`; 0 dòng = xung đột, đọc lại rồi quyết |
| WF-8 | Draft chỉ `ACCEPTED` trong transaction commit canon |

## 2. `workflow_runs`

```mermaid
stateDiagram-v2
    [*] --> CREATED
    CREATED --> QUEUED
    CREATED --> BLOCKED_RIGHTS
    CREATED --> CANCELLED
    QUEUED --> RUNNING
    QUEUED --> PAUSED
    QUEUED --> CANCELLED
    RUNNING --> QUEUED
    RUNNING --> PAUSED
    RUNNING --> WAITING_FOR_INPUT
    RUNNING --> REVIEW_REQUIRED
    RUNNING --> BLOCKED_BUDGET
    RUNNING --> BLOCKED_RIGHTS
    PAUSED --> QUEUED
    WAITING_FOR_INPUT --> QUEUED
    REVIEW_REQUIRED --> QUEUED
    BLOCKED_BUDGET --> QUEUED
    BLOCKED_RIGHTS --> QUEUED
    RUNNING --> SUCCEEDED
    RUNNING --> PARTIAL
    RUNNING --> FAILED
    RUNNING --> CANCELLED
    PAUSED --> CANCELLED
    WAITING_FOR_INPUT --> CANCELLED
    WAITING_FOR_INPUT --> PARTIAL
    REVIEW_REQUIRED --> CANCELLED
    REVIEW_REQUIRED --> PARTIAL
    BLOCKED_BUDGET --> CANCELLED
    QUEUED --> BLOCKED_RIGHTS
    PAUSED --> BLOCKED_RIGHTS
    WAITING_FOR_INPUT --> BLOCKED_RIGHTS
    REVIEW_REQUIRED --> BLOCKED_RIGHTS
    BLOCKED_BUDGET --> BLOCKED_RIGHTS
    BLOCKED_RIGHTS --> CANCELLED
    SUCCEEDED --> [*]
    PARTIAL --> [*]
    FAILED --> [*]
    CANCELLED --> [*]
```

| From | Event | Guard | To | Side effects |
|---|---|---|---|---|
| — | tạo run | branch thuộc project; `kind` hợp lệ; release không bị đánh dấu `DRIFTED` chưa được chủ dự án xác nhận | `CREATED` | ghim `release_id`: channel `canary` chỉ khi `release_channels.scope_branch_id` = branch của run, còn lại `stable`; tạo `budget_accounts` scope `RUN` |
| `CREATED` | enqueue | đủ ops quyền; không run active trên branch; ngân sách còn > 0 | `QUEUED` | |
| `CREATED` | enqueue | thiếu quyền | `BLOCKED_RIGHTS` | `error_code=RIGHTS_DENIED` |
| `QUEUED` | claim | `not_before <= now()` | `RUNNING` | `lease_epoch+1`, `lease_owner`, `lease_expires_at`, `started_at` |
| `RUNNING` | claim lại (lease hết hạn) | `lease_expires_at < now()` | `RUNNING` | `lease_epoch+1`, `takeovers+1`; reset step và invocation mồ côi (mục 12.4) |
| `RUNNING` | worker dừng êm | SIGTERM | `QUEUED` | bỏ lease; step đang dở về `PENDING` |
| `RUNNING` | pause | `pause_requested`, ở ranh giới step | `PAUSED` | bỏ lease |
| `RUNNING` | lỗi transient đã hết retry | `PROVIDER_TIMEOUT`/`RATE_LIMIT` | `PAUSED` | `error_code`; người dùng resume |
| `RUNNING` | cần người quyết | blocker, thiếu thông tin, thiếu ngữ cảnh | `WAITING_FOR_INPUT` | `wait_reason`; bỏ lease |
| `RUNNING` | cần duyệt | draft đi đường `HUMAN` mà không bị chặn (policy `HUMAN`, hoặc `AUTO_GATED` thiếu standing approval), hoặc plan/bible chờ duyệt | `REVIEW_REQUIRED` | `wait_reason`; bỏ lease |
| `RUNNING` | hết ngân sách | một account trong chuỗi không đủ tiền (khác trần một lệnh gọi, mục 13) | `BLOCKED_BUDGET` | `error_code=BUDGET_EXHAUSTED` |
| `RUNNING` | mất quyền | `require_ops` hoặc egress DENY | `BLOCKED_RIGHTS` | draft đang mở → `BLOCKED_RIGHTS` |
| `RUNNING` | hết step, mọi đơn vị xong | | `SUCCEEDED` | `finished_at` |
| `RUNNING` | kết thúc thiếu đơn vị | ≥ 1 đơn vị đã commit hoặc có coverage gap | `PARTIAL` | `error_detail` liệt kê phần thiếu |
| `RUNNING` | lỗi không phục hồi | 0 đơn vị commit; hoặc `takeovers > 3` không có step nào xong ở giữa | `FAILED` | `error_code` |
| `RUNNING` | cancel | `cancel_requested` | `CANCELLED` | draft đang mở → `ABANDONED` |
| `PAUSED` | resume | | `QUEUED` | xoá `pause_requested`, `error_code`; `step.attempt` tăng khi step chạy lại |
| `WAITING_FOR_INPUT` | input đã nhận | điều kiện của `wait_reason` đã thoả | `QUEUED` | |
| `REVIEW_REQUIRED` | approval | có dòng `approvals` khớp `subject_sha256` (draft: cả `delta_sha256`) | `QUEUED` | |
| `WAITING_FOR_INPUT`, `REVIEW_REQUIRED` | dừng ở đây | ≥ 1 đơn vị đã commit | `PARTIAL` | draft đang mở → `ABANDONED` |
| `BLOCKED_BUDGET` | nâng trần hoặc kỳ mới | reserve khả thi | `QUEUED` | `audit_events` |
| mọi trạng thái chưa terminal | owner revoke grant | run cần quyền đó (`13-security-rights-and-data-flow.md`) | `BLOCKED_RIGHTS` (không bao giờ `CANCELLED`: cấp grant mới là chạy tiếp được) | API cập nhật; nếu đang `RUNNING` thì bỏ lease và `lease_epoch+1`; draft đang mở → `BLOCKED_RIGHTS` |
| `BLOCKED_RIGHTS` | ghi grant | ops đủ | `QUEUED` | |
| mọi trạng thái chờ, `QUEUED`, `CREATED` | cancel | | `CANCELLED` | chương đã commit giữ nguyên |

`wait_reason` [PROPOSAL]: với `REVIEW_REQUIRED`: `DRAFT_APPROVAL` (một phê duyệt cho cả draft lẫn canon delta), `PLAN_APPROVAL`, `BIBLE_APPROVAL`; với `WAITING_FOR_INPUT`: `QUALITY_BLOCKED`, `NEEDS_USER_INPUT`, `RETRIEVAL_INSUFFICIENT`, `CHOICE_REQUIRED`.

Draft bị chặn đưa run sang `WAITING_FOR_INPUT` (`QUALITY_BLOCKED`). Run **không** tự viết chương kế tiếp.

"Run đang hoạt động" = mọi trạng thái chưa terminal (index `uq_run_active_branch`): run đang chờ duyệt vẫn giữ branch.

## 3. `workflow_steps`

```mermaid
stateDiagram-v2
    [*] --> PENDING
    PENDING --> RUNNING
    PENDING --> SKIPPED
    RUNNING --> SUCCEEDED
    RUNNING --> FAILED_RETRYABLE
    RUNNING --> FAILED_FINAL
    RUNNING --> PENDING
    FAILED_RETRYABLE --> RUNNING
    FAILED_RETRYABLE --> FAILED_FINAL
    SUCCEEDED --> [*]
    FAILED_FINAL --> [*]
    SKIPPED --> [*]
```

| From | Event | Guard | To | Side effects |
|---|---|---|---|---|
| — | lập step | `idempotency_key` chưa có | `PENDING` | `attempt=1` |
| `PENDING` | start | fence OK; quyền OK; không cancel/pause | `RUNNING` | `started_at`, `lease_epoch` |
| `PENDING` | tái dùng | step `SUCCEEDED` cùng `(step_key, input_sha256)` trong chuỗi `resumed_from_run_id` | `SKIPPED` | `reused_from_step_id`, copy `output_artifact_sha256` |
| `RUNNING` | xong | fence OK; output đã lưu artifact | `SUCCEEDED` | `finished_at`; reset `workflow_runs.takeovers` |
| `RUNNING` | lỗi transient hết retry, hoặc chờ người sửa cấu hình | | `FAILED_RETRYABLE` | `error_code` |
| `RUNNING` | lỗi không retry | | `FAILED_FINAL` | `error_code`; finding nếu là reviewer/extractor |
| `RUNNING` | takeover, shutdown, hết ngân sách, mất quyền | | `PENDING` | `takeovers+1` nếu takeover |
| `FAILED_RETRYABLE` | resume | | `RUNNING` | `attempt+1` |
| `FAILED_RETRYABLE` | run kết thúc | | `FAILED_FINAL` | |

## 4. `drafts`

Mỗi dòng `drafts` là **một phiên bản nội dung bất biến**. Vòng sửa tạo dòng con (`parent_draft_id`, `attempt+1`); dòng cha chuyển `ABANDONED` (`status_reason='SUPERSEDED_BY_REVISION'`) trong cùng transaction. Nhìn theo dòng dõi, đó là `REVISION_REQUIRED → REVISED → REVIEWING`.

```mermaid
stateDiagram-v2
    [*] --> PLANNED
    PLANNED --> CONTEXT_READY
    CONTEXT_READY --> DRAFTING
    DRAFTING --> DRAFTED
    DRAFTED --> REVIEWING
    REVIEWING --> REVISION_REQUIRED
    REVIEWING --> QUALITY_BLOCKED
    REVIEWING --> HUMAN_REVIEW
    REVIEWING --> ACCEPTED
    REVISION_REQUIRED --> REVISED
    REVISED --> REVIEWING
    QUALITY_BLOCKED --> HUMAN_REVIEW
    HUMAN_REVIEW --> ACCEPTED
    HUMAN_REVIEW --> HUMAN_REVIEW
    HUMAN_REVIEW --> REVISION_REQUIRED
    HUMAN_REVIEW --> REJECTED
    HUMAN_REVIEW --> ABANDONED
    HUMAN_REVIEW --> BLOCKED_RIGHTS
    ACCEPTED --> [*]
    REJECTED --> [*]
    ABANDONED --> [*]
    BLOCKED_RIGHTS --> [*]
```

| From | Event | Guard | To | Side effects |
|---|---|---|---|---|
| — | tạo | không có draft chương mở cho `(branch, chapter)` | `PLANNED` | `based_on_seq` = `head_seq` |
| `PLANNED` | context pack đã lưu | | `CONTEXT_READY` | `context_pack_id` |
| `CONTEXT_READY` | bắt đầu sinh | quyền, ngân sách | `DRAFTING` | |
| `DRAFTING` | ghi văn bản | artifact lưu xong | `DRAFTED` | `artifact_sha256`; bị cắt (`length`) → thêm finding `BLOCKER` `format.truncated` |
| `DRAFTED` | bắt đầu review | | `REVIEWING` | findings `GATE`, `AI_JUDGE` |
| `REVIEWING` | còn `BLOCKER` | số vòng sửa tự động trong dòng dõi < 2 | `REVISION_REQUIRED` | lập revision brief |
| `REVIEWING` | còn `BLOCKER` | đã sửa tự động 2 lần | `QUALITY_BLOCKED` | |
| `QUALITY_BLOCKED` | trích delta + verify, rồi chuyển | | `HUMAN_REVIEW` | run → `WAITING_FOR_INPUT` |
| `REVIEWING` | không `BLOCKER`, delta qua verify | policy `HUMAN` | `HUMAN_REVIEW` | run → `REVIEW_REQUIRED` |
| `REVIEWING` | không `BLOCKER`, delta qua verify | `AUTO_GATED` nhưng **không** có standing approval còn hiệu lực | `HUMAN_REVIEW` | run → `REVIEW_REQUIRED` |
| `REVIEWING` | `BLOCKER` chỉ là hạ tầng (`review.unavailable`, `review.schema_invalid`) | sửa văn không giúp gì | `HUMAN_REVIEW` | run → `WAITING_FOR_INPUT` |
| `REVIEWING` | commit | `AUTO_GATED`, 0 `BLOCKER` mở, standing approval còn hiệu lực, delta qua bước 5 | `ACCEPTED` | commit canon, `approval_mode=AUTO_GATED` |
| `REVISION_REQUIRED` | có bản sửa | | cha `ABANDONED`, con `REVISED` | con mang `release_id`, `context_pack_id` mới nếu đổi |
| `REVISED` | review lại | chạy lại **toàn bộ** validator và reviewer | `REVIEWING` | |
| `HUMAN_REVIEW` | chạy lại reviewer/validator thuộc danh sách không dismiss được | | `HUMAN_REVIEW` | chạy thành công và không còn thấy → finding cũ `FIXED` |
| `HUMAN_REVIEW` | approve + commit | `approvals` `APPROVE` khớp hash draft **và** hash delta; 0 `BLOCKER` mở (đã sửa, hoặc dismiss có lý do nếu detector cho phép) | `ACCEPTED` | commit canon, `approval_mode=HUMAN` + `approved_by`, trên mọi branch |
| `HUMAN_REVIEW` | `REQUEST_CHANGES` [PROPOSAL] | | `REVISION_REQUIRED` | không tính vào giới hạn 2 |
| `HUMAN_REVIEW` | người dùng tự sửa văn | | cha `ABANDONED`, con `REVISED` (`author_kind=USER`) | review lại |
| `HUMAN_REVIEW` | `REJECT` | | `REJECTED` | delta artifact chỉ còn để audit (chưa có hàng canon nào) |
| bất kỳ chưa terminal | run bị huỷ hoặc bị thay | | `ABANDONED` | |
| bất kỳ chưa terminal | mất quyền | | `BLOCKED_RIGHTS` | |

Draft `SCENE` chỉ đi đến `DRAFTED` (checkpoint). Khi ghép chương, chúng chuyển `ABANDONED` với `status_reason='ASSEMBLED'`; chúng không bao giờ tự commit.

`BLOCKER` do bước verify (bước 5 của `06`) hoặc do revalidate lúc commit: draft chưa `ACCEPTED`. Đang `REVIEWING`: → `REVISION_REQUIRED` hoặc `QUALITY_BLOCKED`. Đang `HUMAN_REVIEW`: ở lại, run `WAITING_FOR_INPUT`. Standing approval bị thu hồi giữa `decide` và `commit`: commit từ chối, draft → `HUMAN_REVIEW`.

Đường commit theo **trạng thái draft** (`06` mục 5): `HUMAN_REVIEW` luôn cần người, kể cả trên nhánh `AUTO_GATED`. Draft vào `HUMAN_REVIEW` mà chưa có delta (ví dụ chương đang giữ được chuyển từ P1) phải chạy `extract` + `verify` trước khi duyệt. Finding của `review.unavailable`, `review.schema_invalid`, `V-BND-01`, `V-INJ-01` và detector an toàn/quyền không dismiss được; `CommitService` cưỡng chế.

## 5. `candidates`

```mermaid
stateDiagram-v2
    [*] --> PROPOSED
    PROPOSED --> MANIFEST_FROZEN
    MANIFEST_FROZEN --> SANDBOX_READY
    SANDBOX_READY --> RUNNING_EXPERIMENTS
    RUNNING_EXPERIMENTS --> EVALUATING
    EVALUATING --> GATE_PENDING
    GATE_PENDING --> APPROVED
    GATE_PENDING --> REJECTED
    GATE_PENDING --> REVISE_REQUESTED
    APPROVED --> CANARY
    CANARY --> PROMOTED
    CANARY --> ROLLED_BACK
    PROMOTED --> ROLLED_BACK
    PROPOSED --> FAILED
    PROPOSED --> CANCELLED
    REJECTED --> ARCHIVED
    REVISE_REQUESTED --> ARCHIVED
    PROMOTED --> ARCHIVED
    ROLLED_BACK --> ARCHIVED
    FAILED --> ARCHIVED
    CANCELLED --> ARCHIVED
    ARCHIVED --> [*]
```

(Cạnh `→ FAILED | CANCELLED` áp dụng cho mọi trạng thái chưa terminal; sơ đồ chỉ vẽ từ `PROPOSED`.)

| From | Event | Guard | To | Side effects |
|---|---|---|---|---|
| — | `CandidateBuilder` | patch chỉ chạm allowlist (không gồm template và model routing của reviewer/extractor: chỉ chủ dự án đổi, level 4) | `PROPOSED` | |
| `PROPOSED` | freeze | `release_id` tính được; experiment manifest đã hash | `MANIFEST_FROZEN` | dòng `harness_releases` bất biến (trong `nie_exp`) |
| `MANIFEST_FROZEN` | preflight | G0, G1 đạt | `SANDBOX_READY` | |
| `SANDBOX_READY` | start | ngân sách experiment đủ | `RUNNING_EXPERIMENTS` | run `EXPERIMENT` `QUEUED` |
| `RUNNING_EXPERIMENTS` | mọi trial terminal | | `EVALUATING` | |
| `EVALUATING` | tổng hợp xong | đủ mẫu theo manifest | `GATE_PENDING` | bảng gate |
| `GATE_PENDING` | quyết định | mọi gate mà `10` mục 11 đòi đều đạt, **gồm G7**; chỉ bỏ G7 khi OD-13 bật, change level 1 không đụng văn, và judge đã hiệu chỉnh | `APPROVED` | `gate_results`, `approvals`; `experiments.conclusion`, `decision` |
| `GATE_PENDING` | quyết định | gate trượt | `REJECTED` | |
| `GATE_PENDING` | quyết định | cần đổi candidate | `REVISE_REQUESTED` | bản sửa là candidate **mới** |
| `APPROVED` | đặt canary | `releases import` đã đưa release vào `nie`; branch chỉ định không có run active | `CANARY` | `release_channels.canary` với `scope_branch_id`, `canary_start_seq` |
| `CANARY` | đủ N=5 chương | không trigger rollback | `PROMOTED` | `stable` đổi; `promotions` (ở `nie`) |
| `CANARY`, `PROMOTED` | rollback | BLOCKER lớp mới, vi phạm canon, cost > 1.5x, hoặc chủ dự án | `ROLLED_BACK` | channel về `previous_release_id`; `rollback_events` (ở `nie`); run đang dùng release đó nhận `cancel_requested` |
| chưa terminal | lỗi / huỷ | | `FAILED` / `CANCELLED` | giữ experiment, score |
| terminal | dọn | | `ARCHIVED` | |

`candidates.status` chỉ do controller role `nie_ctl` đổi; `exp-worker` chỉ ghi kết quả thô. Terminal ở đây: `REJECTED`, `REVISE_REQUESTED`, `ROLLED_BACK`, `FAILED`, `CANCELLED`, và `PROMOTED` (còn một cạnh duy nhất tới `ROLLED_BACK`). Gate và quy trình: `10-experiment-versioning-and-promotion.md`.

## 6. Các state machine phụ

**Trạng thái quyền** (dẫn xuất `UNKNOWN`, `RESEARCH_ONLY`, `AUTHORIZED`, `REVOKED`, `EXPIRED`): sơ đồ và thứ tự ưu tiên ở `13-security-rights-and-data-flow.md`. Phần workflow: không lưu trạng thái, tính lại tại **mỗi** điểm enforcement; chỉ `AUTHORIZED` có `DERIVATIVE_GENERATION` cho phép sinh continuation. Revoke: API đưa run liên quan sang `BLOCKED_RIGHTS` ngay (mục 2). Hết hạn: step hoặc egress kế tiếp phát hiện.

**`assertions.lifecycle`**

| From | Event | Guard | To |
|---|---|---|---|
| — | phân tích nguồn chờ duyệt, backfill legacy | quote verify được (legacy được miễn) | `PROPOSED` |
| — | delta của draft sinh, import đã chấp nhận | trong transaction commit | `ACCEPTED` |
| `PROPOSED` | người duyệt, "acknowledge legacy chapter" | commit `IMPORT`/`CORRECTION` | `ACCEPTED` |
| `PROPOSED` | người từ chối, phân tích lại | | `REJECTED` |
| `ACCEPTED` | correction cùng nhánh | commit `CORRECTION`/`RETCON` | `SUPERSEDED` |

Không có đường từ `REJECTED` hay `SUPERSEDED` quay lại; muốn khôi phục thì thêm dòng mới.

**Các máy còn lại**

| Đối tượng | From → To | Event / guard | Side effects |
|---|---|---|---|
| `canon_branches` | `ACTIVE` → `FROZEN` | dữ liệu legacy chưa rà, thu hồi quyền, người dùng | commit bị từ chối, trừ `CORRECTION` "acknowledge legacy chapter" do người |
| | `FROZEN` → `ACTIVE` | mọi chương gắn cờ đã acknowledge, hoặc có grant | `audit_events` |
| | `ACTIVE`/`FROZEN` → `ARCHIVED` | người dùng; không run active | ẩn khỏi UI |
| `threads` | `OPEN` ↔ `DEFERRED` | commit | |
| | `OPEN`/`DEFERRED` → `CLOSED`/`DROPPED` | commit; `DROPPED` cần người duyệt | `closed_commit_id` |
| `canon_conflicts` | `OPEN` → `RESOLVED` | người chọn; commit `CORRECTION` | |
| | `OPEN` → `ACCEPTED_AMBIGUITY` | người quyết | context pack trình bày cả hai |
| `findings` | `OPEN` → `FIXED` | validator/reviewer chạy thành công trên bản con (hoặc chạy lại trên cùng draft) không còn thấy | |
| | `OPEN` → `DISMISSED_BY_USER` | lý do bắt buộc; detector không thuộc danh sách không dismiss được (mục 4) | |
| `model_invocations` | `RESERVED` → `OK`/`ERROR`/`OUTCOME_UNKNOWN` | settle hoặc reaper | ngân sách settle |
| | `OUTCOME_UNKNOWN` → `OK` | response về muộn | điều chỉnh `spent_usd` |
| `llm_slots` | trống → giữ → trống | acquire/release; hết hạn coi như trống | |
| `source_revisions.ingestion_status` | `pending` → `running` → `completed`/`failed`; `failed` → `running` | parse | giữ giá trị cũ của app |
| `chapter_plans` | `DRAFT` → `APPROVED` → `SUPERSEDED` | người hoặc standing approval; bản mới thay bản cũ | |
| `planning_artifacts` | `DRAFT` → `APPROVED`/`REJECTED`; `APPROVED` → `SUPERSEDED` | người duyệt; version mới | `approvals` |
| `experiments` [PROPOSAL] | `CREATED` → `RUNNING` → `COMPLETED`/`ABORTED` | trial đầu; đủ trial; huỷ hoặc hết ngân sách | manifest khoá từ `RUNNING` |
| `experiment_trials` [PROPOSAL] | `PENDING` → `SUCCEEDED`/`FAILED` | step trial | trial đã terminal không chạy lại để thay số |
| `reader_studies` [PROPOSAL] | `DRAFT` → `OPEN` → `CLOSED` | chủ dự án | protocol khoá từ `OPEN` |

`writing_projects.status` và `novel_projects.status` cũ trở thành giá trị hiển thị dẫn xuất từ run mới nhất; không code nào ra quyết định dựa trên chúng [PROPOSAL].

## 7. Run kind và catalogue step viết

`workflow_runs.kind` [PROPOSAL, danh sách chuẩn]: `STORY_SETUP`, `SOURCE_ANALYSIS`, `STRATEGY`, `PLAN_CHAPTERS`, `WRITE_CHAPTERS`, `EXPERIMENT`, `EVALUATION` (đo baseline, holdout; dùng từ P5, không cần Evolution). Run `EXPERIMENT`/`EVALUATION` thuộc project synthetic của phiên bản dataset (`04` mục 4.10). Chuỗi stage theo mode: `05-two-writing-modes.md`.

Quy ước `step_key`: `ch/{n}` = số chương, `d{a}` = attempt của draft, `s{i}` = cảnh. Mọi step đầu run và đầu mỗi lần claim chạy lại kiểm cancel, pause, quyền.

### 7.1 `WRITE_CHAPTERS`

| `step_key` | Việc | Role | Output | Khi thất bại |
|---|---|---|---|---|
| `preflight` | quyền, ngân sách, branch `ACTIVE`; so build với manifest | code | báo cáo | build lệch manifest **không** fail run: ghi `workflow_runs.repro_level` và cảnh báo `RELEASE_BUILD_MISMATCH` |
| `ch/{n}/plan` | đảm bảo plan `APPROVED` (sinh batch nếu thiếu) | Planner | `chapter_plans` | `HUMAN`: chờ `PLAN_APPROVAL` |
| `ch/{n}/context/s{i}` | `build_context_pack` | code | `context_packs` | `RETRIEVAL_INSUFFICIENT` |
| `ch/{n}/s{i}/gen/{v}` | bản nháp cảnh, `v` = 1..`scene_candidates` | Writer | artifact | `SEMANTIC_INVALID`: loại ứng viên; hết ứng viên → finding |
| `ch/{n}/s{i}/pick` | so cặp mù, xáo thứ tự | LiteraryReviewer | chọn + lý do | judge hỏng: chọn theo luật tất định và ghi finding `MINOR` (review chương vẫn là chốt) |
| `ch/{n}/s{i}/edit` | biên tập cảnh | Editor | `drafts` `SCENE` | ngắn/cắt: giữ bản gốc |
| `ch/{n}/d{a}/assemble` | ghép chương, chốt hash | code | `drafts` `CHAPTER` `DRAFTED` | |
| `ch/{n}/d{a}/validate` | validator tất định | code | findings `GATE` | lỗi validator → `BLOCKER` |
| `ch/{n}/d{a}/review/continuity` | review | ContinuityReviewer | findings | `BLOCKER` `review.unavailable` (không chạy được) hoặc `review.schema_invalid` |
| `ch/{n}/d{a}/review/literary` | review | LiteraryReviewer | findings | như trên |
| `ch/{n}/d{a}/brief` | khi còn `BLOCKER` và còn vòng sửa: revision brief (`preserve`, `must_not_change`) | code | artifact | |
| `ch/{n}/d{a+1}/revise` | sửa theo brief → dòng con `REVISED` | Editor | draft con | quá ngắn/cắt → giữ cha, `QUALITY_BLOCKED` khi hết vòng |
| `ch/{n}/d{a}/extract` | canon delta gắn hash, cho draft đi tới quyết định | Extractor | delta artifact | `INVALID_SCHEMA` → `BLOCKER` `extract.schema_invalid` |
| `ch/{n}/d{a}/verify` | evidence + mâu thuẫn có kiểu | code | delta đã lọc (`drafts.delta_artifact_sha256`), findings; **không** ghi hàng canon | `BLOCKER` |
| `ch/{n}/d{a}/decide` | áp mục 4 | code | trạng thái draft | |
| `ch/{n}/d{a}/commit` | transaction canon | CommitService | `canon_commits` | `Stale` → verify lại |
| `finalize` | chốt `SUCCEEDED`/`PARTIAL` | code | | |

Số ứng viên, số vòng sửa, nhiệt độ là `workflow_params` của release. Phiên bản chuỗi step là `workflow_version`: run cũ không đổi chuỗi giữa chừng.

### 7.2 `STORY_SETUP`, `PLAN_CHAPTERS`, `STRATEGY`

| Kind | Step | Điểm dừng |
|---|---|---|
| `STORY_SETUP` | `intake` → `concepts` → `concept/choose` → `bible/draft` → `bible/validate` → `plot` → `bible/commit` | `CHOICE_REQUIRED` ở chọn concept; `BIBLE_APPROVAL` trước commit `DECISION` (luôn cần người, kể cả `AUTO_GATED`) |
| `PLAN_CHAPTERS` | `context` → `plan/{first}-{last}` → `plan/validate` | `PLAN_APPROVAL` nếu `HUMAN` |
| `STRATEGY` | `snapshot` → `strategies` → `choose` → `branch/create` → `decision/commit` | `CHOICE_REQUIRED` |

Output của các step này (concept, bible, plot, boundary snapshot, strategy, style profile, coverage) lưu ở `planning_artifacts`.

## 8. Catalogue step `SOURCE_ANALYSIS`

Khoá branch `SOURCE`. Cần ops `ANALYZE`, và `EXTERNAL_PROCESSING` cho provider được dùng, trên **mỗi** revision được phân tích. Một nhánh `SOURCE` nhận evidence từ mọi revision gắn ở `project_sources`; align đoạn giữa các ấn bản (`passage_alignments`) làm từ P4, có thể bằng tay.

| `step_key` | Việc | Gọi model? | Ghi chú |
|---|---|---|---|
| `preflight` | quyền, ngân sách đọc, boundary | không | |
| `parse` | đọc file gốc → `source_chapters` (nếu chưa) | không | lỗi trùng số chương → `NEEDS_USER_INPUT`, không bỏ chương |
| `segment` | `source_passages` | không | tất định |
| `batches` | chia cửa sổ; **không vắt qua boundary**; thứ tự: gần boundary, mở đầu, phần còn lại | không | cùng ý với `packages/nie_core/source/study.py:50-57` |
| `analyze/{pass}/{first}-{last}` | một pass trên một cửa sổ | Extractor | pass: structural, entity, event, state, knowledge, world_rule, thread, style, synthesis; khoá cache gồm pass, boundary, prompt bundle, model |
| `verify/{pass}/{first}-{last}` | kiểm evidence | không | quote bị loại đếm vào coverage |
| `resolve/{first}-{last}` | gợi ý gộp entity/alias | tuỳ chọn | mơ hồ → để người quyết, không gộp; gộp là commit `CORRECTION` |
| `commit/{pass}/{first}-{last}` | commit `IMPORT` | không | step `SUCCEEDED` trong cùng transaction |
| `conflicts` | dò xung đột | không | `canon_conflicts` |
| `digest/{level}/{first}-{last}` | tóm tắt chương, arc | Extractor | `narrative_summaries`, `horizon` = `last` |
| `bible` | story bible/style profile từ dữ liệu ≤ boundary | Planner | view dẫn xuất |
| `coverage` | báo cáo: đã đọc, bỏ qua, quote bị loại, xung đột | không | quyết `SUCCEEDED` hay `PARTIAL` |

Batch lỗi (content filter, JSON hỏng sau repair): `FAILED_FINAL`, ghi coverage gap, tiếp tục; 3 batch lỗi liên tiếp → dừng run (`packages/nie_core/source/study.py:44, 241-243`). Hết ngân sách đọc → `PARTIAL` kèm coverage, không giả vờ đã đọc.

## 9. Catalogue step `EXPERIMENT`

Chạy trong `exp-worker`, DB `nie_exp`, role `nie_exp`. HOLDOUT **không** chạy ở đây (lệnh `eval` riêng, run `EVALUATION`, role `nie_eval`). `exp-worker` chỉ chèn trial thô; ngân sách chỉ đổi qua hàm reserve/settle `SECURITY DEFINER`. Gate và `candidates.status` do controller role `nie_ctl` tính và ghi sau khi đọc kết quả (cột cuối), không phải `exp-worker`.

| `step_key` | Việc | `candidates.status` (controller đặt) |
|---|---|---|
| `preflight` | manifest khớp hash; split cho phép; ngân sách `GLOBAL_EXPERIMENT` | |
| `gate/G0`, `gate/G1` | an toàn, hồi quy tất định | `SANDBOX_READY` |
| `trial/{case}/{arm}/{replicate}` | sinh output theo release của arm; case nhiều chương dùng branch tạm riêng mỗi trial | `RUNNING_EXPERIMENTS` |
| `check/{case}/{arm}/{replicate}` | validator, detector của suite | |
| `judge/{case}/{replicate}/{order}` | so cặp mù, cả hai thứ tự, **mọi** output dù bị chặn hay không | `EVALUATING` |
| `aggregate` | metric, khoảng tin cậy; tỷ lệ block của reviewer candidate báo riêng | |
| (controller) `gates` | G2–G6 vào `gate_results` (G5 đọc pass/fail của `eval`) | `GATE_PENDING` |

Trial thành công hay không chỉ do detector và judge của suite, giống hệt cho hai arm; finding của reviewer thuộc release không quyết thắng thua.

Thứ tự trial xen kẽ hai arm để không lệch theo giờ giá [PROPOSAL]. Hết ngân sách giữa chừng: experiment `ABORTED`, candidate `FAILED` (`BUDGET_EXHAUSTED`), không tính gate trên mẫu dở — đây là ngoại lệ so với `BLOCKED_BUDGET` vì so sánh ghép cặp bị lệch thời gian và provider [PROPOSAL; nếu manifest cho phép tạm dừng thì dùng `BLOCKED_BUDGET`].

## 10. Engine: chọn và chạy một step

```python
def drive(run: ClaimedRun) -> None:
    while True:
        match next_step(load_state(run.id)):          # hàm thuần theo (kind, workflow_version, DB)
            case Done(status):   return finish(run, status)
            case Wait(status, reason): return park(run, status, reason)
            case Step(key, inputs, fn):
                if run.flags().cancel: return finish(run, "CANCELLED")
                if run.flags().pause:  return park(run, "PAUSED", None)
                run_step(run, key, inputs, fn)

def run_step(run, key, inputs, fn):
    input_sha = sha256(canonical_json(inputs))
    idem = sha256(f"{run.id}\x1f{key}\x1f{input_sha}")
    with tx():
        fence(run)
        step = upsert_step(idem, run, key, input_sha)  # SELECT ... FOR UPDATE
        if step.status in ("SUCCEEDED", "SKIPPED"): return load(step.output_artifact_sha256)
        if prior := find_reusable(run.resumed_from_run_id, key, input_sha):
            return mark_skipped(step, prior)
        policy.require_ops(run.project_id, ops_for(key))   # điểm enforcement "step start"
        # gateway còn kiểm lại quyền sau khi giữ slot và trước mỗi lần thử
        mark_running(step, run.lease_epoch)
    out = fn(StepContext(run, step))                        # ngoài transaction
    with tx():
        fence(run)                                          # LeaseLost -> vứt kết quả
        mark_succeeded(step, artifacts.put(out))
    return out
```

Step có tác dụng domain (commit, ghi draft) gộp `mark_succeeded` vào **cùng** transaction với tác dụng đó, nên không có khe "đã ghi nhưng step chưa xong".

## 11. Idempotency

| Đối tượng | Khoá | Cưỡng chế bằng |
|---|---|---|
| Step | `sha256(run_id ‖ step_key ‖ input_sha256)` | `workflow_steps.idempotency_key UNIQUE` |
| `input_sha256` | canonical JSON của `release_id`, `workflow_version`, `snapshot_seq`, `context_pack.sha256`, hash output upstream, tham số, `retry_round` | |
| Request model | `(step_id, call_key)`; `call_key` là idempotency key của agent task (`07-agent-and-tool-contracts.md`); repair là `attempt_no` kế tiếp | UNIQUE `(step_id, call_key, attempt_no)`; đã có hàng `OK` và artifact còn thì đọc lại, không gọi (GW-08) |
| Settle | `WHERE id = :inv AND status = 'RESERVED'` | một lần |
| Draft | `(branch_id, chapter_number, unit, scene_index, attempt)` | UNIQUE |
| Commit chương | `draft_id` | `uq_commit_one_per_draft`, `chapters (branch_id, number)` |
| Sửa chữ, acknowledge legacy | `(chapter_id, commit_id)`; `expected_head_seq` | `chapter_revisions` UNIQUE; kiểm `head_seq` |
| Commit import | step trong cùng transaction + `uq_assert_live` | |
| Trial | `(experiment_id, arm, case_id, seed)` | UNIQUE |
| Enqueue | branch | `uq_run_active_branch` (bấm hai lần → 409) |

`retry_round` nằm trong `params_json`: khi người dùng bấm "thử lại" một step `FAILED_FINAL`, giá trị tăng, sinh step mới thay vì sửa lịch sử. Provider được giả định không hỗ trợ idempotency key [ASSUMPTION], nên một lời gọi mất response vẫn có thể bị tính tiền hai lần; ledger ghi cả hai.

## 12. Lease và fencing

Tham số [PROPOSAL], lấy từ cấu hình hiện có: `LEASE_TTL = 120 s` (`packages/nie_core/config.py:58`), heartbeat 10 s (`config.py:55`), poll 2 s (`config.py:57`), `STEP_MAX = 15 phút`.

`lease_owner = {hostname}:{pid}:{uuid sinh lúc khởi động}`: container khởi động lại cùng PID không thể giả làm chủ cũ.

### 12.1 Claim

```sql
WITH c AS (
  SELECT id, status AS old_status FROM workflow_runs
   WHERE (status = 'QUEUED' AND (not_before IS NULL OR not_before <= now()))
      OR (status = 'RUNNING' AND lease_expires_at < now())
   ORDER BY priority DESC, created_at
   FOR UPDATE SKIP LOCKED LIMIT 1)
UPDATE workflow_runs r
   SET status = 'RUNNING', lease_owner = :owner, lease_epoch = r.lease_epoch + 1,
       lease_expires_at = now() + make_interval(secs => :ttl),
       takeovers = r.takeovers + (c.old_status = 'RUNNING')::int,
       started_at = COALESCE(r.started_at, now()), not_before = NULL
  FROM c WHERE r.id = c.id
RETURNING r.id, r.lease_epoch, r.takeovers, r.kind;
```

### 12.2 Heartbeat

Luồng heartbeat chỉ gia hạn các `(run_id, epoch)` có trong **registry của run đang thực thi**; mục bị gỡ trên mọi đường thoát (kể cả exception), và ngừng gia hạn nếu không step nào tiến triển quá `STEP_MAX`.

```sql
UPDATE workflow_runs SET lease_expires_at = now() + make_interval(secs => :ttl)
 WHERE id = :run AND lease_owner = :owner AND lease_epoch = :epoch AND status = 'RUNNING'
RETURNING cancel_requested, pause_requested;
-- 0 dòng: LeaseLost -> đặt cờ abort cục bộ, không ghi gì thêm
```

### 12.3 Fence và thoát

```sql
-- đầu MỌI transaction ghi domain của worker
SELECT 1 FROM workflow_runs
 WHERE id = :run AND lease_epoch = :epoch AND lease_owner = :owner AND status = 'RUNNING'
   FOR SHARE;                          -- 0 dòng: raise LeaseLost, rollback
-- FOR SHARE chặn claimer (SKIP LOCKED bỏ qua dòng) tới khi transaction kết thúc

UPDATE workflow_runs
   SET status = :to, lease_owner = NULL, lease_expires_at = NULL, wait_reason = :reason,
       error_code = :code, error_detail = :detail, not_before = :not_before,
       finished_at = CASE WHEN :to IN ('SUCCEEDED','PARTIAL','FAILED','CANCELLED') THEN now() END
 WHERE id = :run AND lease_epoch = :epoch AND lease_owner = :owner AND status = 'RUNNING';
```

### 12.4 Dọn sau takeover

```sql
UPDATE workflow_steps SET status = 'PENDING', takeovers = takeovers + 1
 WHERE run_id = :run AND status = 'RUNNING' AND lease_epoch < :epoch;
-- invocation RESERVED của các step đó: settle OUTCOME_UNKNOWN ở mức reserved_usd
```

Settle ledger **không** bị fence: tiền đã tiêu phải được ghi kể cả khi worker đã mất lease. Gateway kiểm fence **trước khi** reserve, nên worker cũ không mở được lời gọi mới.

Slot LLM: SQL ở `08-model-gateway-and-decision-interface.md` mục 8.1; slot có TTL riêng nên crash không rò slot vĩnh viễn.

## 13. Lỗi và retry

Chỉ `PROVIDER_TIMEOUT` và `RATE_LIMIT` được retry; retry transport nằm **duy nhất** ở gateway (tối đa 4 lần thử cho một `(step_id, call_key, step_attempt)`, backoff mũ có jitter, tôn trọng `Retry-After`; chi tiết ở `08-model-gateway-and-decision-interface.md`). Workflow không tự retry. `model_invocations.step_attempt` = `workflow_steps.attempt`, nên resume bằng tay được 4 lần mới, còn `attempt_no` vẫn tăng tiếp. Quyền được kiểm lại sau khi giữ slot và trước mỗi lần thử.

| `error_code` | Gateway | Step | Run | Draft | Hết chờ bằng |
|---|---|---|---|---|---|
| `PROVIDER_TIMEOUT` | ≤ 4 lần thử; mỗi lần mất response settle `OUTCOME_UNKNOWN` | `FAILED_RETRYABLE` | `PAUSED` | giữ nguyên | người dùng resume |
| `RATE_LIMIT` | ≤ 4 lần thử | `FAILED_RETRYABLE` | `PAUSED` | giữ nguyên | resume |
| `INVALID_SCHEMA` | đúng 1 repair | `FAILED_FINAL` | review/extract: tiếp tục với `BLOCKER` (`review.schema_invalid`, `extract.schema_invalid`); plan/bible: `WAITING_FOR_INPUT`; batch phân tích: coverage gap | `BLOCKER` | retry round (chạy lại thành công); không dismiss được `review.*` |
| `SEMANTIC_INVALID` | không retry | `FAILED_FINAL` | như trên | cắt (`length`) → `BLOCKER` → vòng sửa có giới hạn | |
| `RETRIEVAL_INSUFFICIENT` | không gọi | `FAILED_RETRYABLE` | `WAITING_FOR_INPUT` | giữ `PLANNED` | unpin, tăng ngân sách token, phân tích thêm |
| `BUDGET_EXHAUSTED` (account hết tiền) | không gọi | `PENDING` | `BLOCKED_BUDGET` | giữ nguyên | nâng trần |
| `BUDGET_EXHAUSTED`, detail `PER_CALL_LIMIT` (một lệnh gọi vượt trần của task) | không gọi, không reserve | `FAILED_FINAL` | `PARTIAL` hoặc `FAILED` | `ABANDONED` | release hoặc task mới nâng trần; resume không giúp |
| `RIGHTS_DENIED` | không gọi; ghi `egress_events` DENY | `PENDING` | `BLOCKED_RIGHTS` | `BLOCKED_RIGHTS` (terminal; sau grant tạo draft mới) | grant |
| `NEEDS_USER_INPUT` | không retry | `FAILED_RETRYABLE` | `WAITING_FOR_INPUT` | giữ nguyên | người dùng cung cấp |
| `INTERNAL_DEFECT` | không retry | `FAILED_FINAL` | `FAILED` hoặc `PARTIAL` | `ABANDONED` | sửa code, run mới |

Lỗi DB tạm thời (mất kết nối, serialization) không thuộc 9 mã: transaction rollback, worker thử lại transaction tối đa 3 lần [PROPOSAL]; không được thì bỏ run khỏi registry để lease hết hạn và được claim lại.

## 14. Pause, cancel, resume

| Thao tác | Run đang `RUNNING` | Run không chạy |
|---|---|---|
| Pause | đặt `pause_requested`; worker dừng ở ranh giới step | `QUEUED` → `PAUSED` ngay |
| Cancel | đặt `cancel_requested`; worker thấy qua heartbeat hoặc ranh giới step | chuyển `CANCELLED` ngay |
| Cancel khi lease đã hết hạn | API chuyển thẳng `CANCELLED` và `lease_epoch+1` (fence worker zombie) | — |
| Resume | — | non-terminal: cùng run về `QUEUED`; terminal: tạo run mới có `resumed_from_run_id`, tái dùng step bằng `SKIPPED` |

```sql
UPDATE workflow_runs
   SET status = 'CANCELLED', cancel_requested = true, lease_epoch = lease_epoch + 1,
       lease_owner = NULL, lease_expires_at = NULL, finished_at = now()
 WHERE id = :run AND status = 'RUNNING' AND lease_expires_at < now();
```

Cancel không ngắt lời gọi HTTP đang chờ (client đồng bộ [ASSUMPTION]); kết quả về sau đó được settle ledger rồi bỏ. Cancel không hoàn tác commit.

## 15. Concurrency

| Quy tắc | Cơ chế |
|---|---|
| Một run chưa terminal mỗi branch | `uq_run_active_branch` |
| Một draft chương mở mỗi `(branch, chapter)` | `uq_draft_open_chapter` |
| Commit tuần tự trên branch | khoá dòng `canon_branches`; kiểm `head_seq` với `drafts.based_on_seq` |
| Người sửa canon trong khi run chạy | correction cũng khoá branch, tăng `head_seq`; commit của run revalidate |
| Concurrency LLM toàn cục | semaphore trong process; bảng `llm_slots` (2 production, 1 experiment) khi `exp-worker` chạy |
| Ngân sách | reserve nguyên tử theo chuỗi account |
| Thứ tự khoá (tránh deadlock) | `workflow_runs` → `canon_branches` → `drafts`; giao dịch ngân sách tách riêng, khoá account theo `id` |
| Isolation level | `READ COMMITTED` + khoá dòng tường minh |
| Branch khác nhau | chạy song song được nếu đủ slot; một worker xử lý một run tại một thời điểm [PROPOSAL] |
| Phân tích batch song song | trong một run, tối đa số slot; ghi kết quả tuần tự dưới fence |

## 16. Khôi phục sau crash

| # | Sự cố | Điều xảy ra | Kết quả |
|---|---|---|---|
| R1 | Worker bị kill giữa lời gọi model | lease hết hạn; claim mới `epoch+1`; step về `PENDING`; invocation `RESERVED` → `OUTCOME_UNKNOWN` | step chạy lại, tối đa một lời gọi lặp |
| R2 | DB restart giữa step, worker còn sống (lỗi D4) | transaction fail; run bị gỡ khỏi registry; heartbeat không gia hạn nó nữa | lease hết hạn, được claim lại |
| R3 | Crash ngay sau `COMMIT` canon | step và draft đã cập nhật trong cùng transaction | `next_step` đi tiếp chương sau, không commit đôi |
| R4 | Worker bị treo rồi tỉnh sau khi bị thay (D7) | fence trả 0 dòng | `LeaseLost`, không ghi domain; chỉ settle ledger |
| R5 | `docker compose stop` (grace 90 s) | worker bỏ step dở, trả run về `QUEUED` | resume không mất step đã xong |
| R6 | Crash giữa reserve và settle | reaper: `RESERVED` quá `read_timeout + 120 s` → `OUTCOME_UNKNOWN` | ngân sách không rò |
| R7 | Crash sau khi ghi artifact, trước khi ghi step | artifact mồ côi (content-addressed, vô hại) | step chạy lại; GC theo retention |
| R8 | Step luôn làm worker chết (poison) | `takeovers` tăng | sau 3 lần: `FAILED` `INTERNAL_DEFECT` |
| R9 | Máy ngủ nhiều giờ | như R1; kiểm lại quyền, ngân sách, release khi claim | an toàn |

```mermaid
sequenceDiagram
  autonumber
  participant A as worker A
  participant DB as PostgreSQL
  participant B as worker B
  participant P as provider
  A->>DB: claim run, epoch 7
  A->>DB: fence, step RUNNING, reserve
  A->>P: generate
  Note over A: A bị treo, heartbeat ngừng
  B->>DB: claim lại sau khi lease hết hạn, epoch 8
  B->>DB: step về PENDING, invocation cũ OUTCOME_UNKNOWN
  B->>P: generate lại
  P-->>B: response
  B->>DB: fence epoch 8, step SUCCEEDED
  P-->>A: response muộn
  A->>DB: settle ledger, OUTCOME_UNKNOWN sang OK
  A->>DB: fence epoch 7
  DB-->>A: 0 dòng, LeaseLost, bỏ kết quả
```

## 17. Ý tưởng test

| Test | Kỳ vọng |
|---|---|
| Handler ném exception giữa step, worker không chết | run được claim lại sau TTL (test cũ phải để heartbeat thật sự chạy) |
| Hai worker, worker A dừng 3 lần TTL rồi chạy tiếp | A không ghi được draft/commit; không chương trùng |
| `kill -9` ở từng ranh giới step (fault injection) rồi chạy tiếp | kết quả canon giống run không lỗi; số lời gọi lặp ≤ 1 mỗi lần kill |
| Commit hai lần cùng `draft_id` | một commit |
| Provider giả trả 429 liên tục | đúng 4 lần thử, run `PAUSED` |
| Reviewer giả trả rác | `BLOCKER`; không commit ở cả hai policy |
| Nhánh `AUTO_GATED`, chương `QUALITY_BLOCKED`, chủ dự án dismiss rồi approve | commit được, `approval_mode=HUMAN`, có `approved_by` |
| `AUTO_GATED` không có standing approval, 0 `BLOCKER` | draft `HUMAN_REVIEW`, không commit tự động |
| Dismiss `review.unavailable` rồi approve | bị từ chối; chỉ commit sau khi chạy lại review thành công |
| Build lệch manifest; canary đặt cho nhánh A, tạo run ở nhánh B | run chạy với cảnh báo; run ở B dùng `stable` |
| Lệnh gọi vượt trần của task | step `FAILED_FINAL` `PER_CALL_LIMIT`, 0 request, run không `BLOCKED_BUDGET` |
| Revoke grant giữa chương | 0 request sau revoke; run `BLOCKED_RIGHTS` |
| Property test: chuỗi sự kiện ngẫu nhiên trên bảng chuyển trạng thái | không chuyển ngoài bảng; terminal không đổi |
| Hai `enqueue` đồng thời cùng branch | một thành công, một 409 |
| Resume run `FAILED` | step đã xong là `SKIPPED`, không trả tiền lại |

## Mở/Chưa xác minh

- OD-01: policy mặc định quyết định run dừng ở `REVIEW_REQUIRED` thường xuyên đến đâu.
- OD-04: trần ngân sách thí nghiệm quyết định experiment có chạy hết được không.
- OD-07: bỏ Redis; tài liệu này giả định đã bỏ.
- Chưa có OD: TTL, `STEP_MAX`, ngưỡng takeover 3, "max 4" hiểu là 4 lần thử tổng cộng (theo 08), `PAUSED` sau khi hết retry (không tự thử lại), và việc experiment hết ngân sách thì abort đều là [PROPOSAL].
- Chưa có OD: SQL claim/fence chưa chạy trên PostgreSQL; client HTTP đồng bộ không huỷ được giữa chừng và provider không có idempotency key là giả định chưa kiểm.
