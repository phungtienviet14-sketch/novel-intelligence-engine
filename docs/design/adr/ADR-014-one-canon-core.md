# ADR-014: Một canon core cho cả hai chế độ viết

Original Creation và Novel Continuation dùng chung một mô hình: dự án có `mode`, canon chia theo branch, mỗi thay đổi là một commit append-only.
Tên bảng hiện có được giữ; chuyển đổi theo expand → backfill → retire.
Source canon không bao giờ bị continuation sửa.

**Status:** Proposed
**Date:** 2026-12-10

## Bối cảnh

- APP tách `novel_projects` (nguồn) và `writing_projects` (viết); canon sinh ra và fact từ nguồn cùng nằm trong `canon_facts`, khoá theo `project_id`, không branch, không evidence (`packages/nie_core/db/models/writing.py:137-163`; `source/study.py:341-350`).
- PACK yêu cầu canon theo branch, evidence, tri thức nhân vật theo thời gian.

## Phương án đã xét

| Phương án | Đánh giá |
|---|---|
| A. Giữ hai mô hình, thêm bảng riêng cho continuation | Hai đường commit, hai bộ retrieval, dễ lệch |
| B. **Một core: `canon_branches` + `canon_commits` + assertions** | **Chọn** |
| C. Event sourcing toàn phần, state dựng lại từ event | Chi phí projection và debug quá cao cho một người |
| D. Schema DB riêng cho mỗi mode | Không giải quyết branch trong một mode |

## Quyết định

1. `writing_projects.mode` ∈ `ORIGINAL_CREATION` | `NOVEL_CONTINUATION`. `novel_projects` là corpus của tác phẩm nguồn, không đổi tên.
2. `canon_branches.kind` ∈ `SOURCE` | `ORIGINAL` | `CONTINUATION`; branch con có `parent_branch_id`, `fork_commit_seq`, `boundary_position`.
3. Mọi thay đổi canon là một `canon_commits` (`IMPORT`, `CHAPTER`, `CORRECTION`, `RETCON`, `DECISION`), duy nhất theo `(branch_id, seq)`.
4. Nội dung canon: `entities`, `assertions`, `events`, `knowledge_states`, `threads`; mâu thuẫn ở `canon_conflicts`. Tên entity là các hàng `entity_aliases` có phạm vi nhánh và vị trí tiết lộ, không phải một cột; gộp/tách là `entity_merges`. Sửa chữ chương đã commit là `chapter_revisions` kèm commit `CORRECTION`.
5. Phân loại của PACK biểu diễn bằng ba trục `origin`, `epistemic_status`, `lifecycle` thay vì một enum.
6. Snapshot là cặp `(branch_id, seq)`: hàng có `added_commit.seq <= S` và (`retracted` null hoặc `seq > S`), cộng branch cha tới `fork_commit_seq` giới hạn `revealed_position <= boundary_position`. Branch cha `SOURCE` là ngoại lệ: đọc các commit `IMPORT`/`CORRECTION` tới head của nó (ghi `source_seq` vào context pack), vẫn chặn bởi boundary, để phân tích lại nguồn không bị mất. Hàng mang revision không còn grant bị loại.
7. Bảng cũ nghỉ hưu sau backfill: `canon_facts` → `assertions`, `canon_threads` → `threads`, `llm_usage` → `model_invocations`, `writing_runs` → `workflow_runs`, `scene_drafts` → `drafts`.

Định nghĩa cột và migration: `../04-domain-and-data-model.md`; ngữ nghĩa bộ nhớ: `../06-narrative-memory-and-canon.md`.

## Bất biến

1. `canon_commits` và các hàng canon chỉ được thêm; sửa là hàng mới hoặc đánh dấu retract, không `DELETE`, không đổi nội dung.
2. Chỉ `canon.CommitService` ghi.
3. Commit khoá hàng branch và kiểm `head_seq == drafts.based_on_seq`; lệch thì revalidate.
4. [PROPOSAL] Branch con **không cập nhật hàng của branch cha**. Việc sửa hoặc đóng một mục kế thừa được ghi bằng hàng mới trên branch con trỏ tới mục cũ (`supersedes_assertion_id`, `supersedes_thread_id`, `knowledge_states.supersedes_id`, và cột tương ứng cho alias, merge); hàm snapshot ẩn hàng bị supersede nhìn thấy được. Lý do: một cột `retracted_commit_id`/`closed_commit_id` trên hàng cha không thể mang giá trị riêng cho từng branch.
5. Assertion `origin = SOURCE` không bao giờ được tạo bởi commit trên branch `CONTINUATION` hoặc `ORIGINAL`.

## Hệ quả

- Một đường retrieval, một đường commit, một bộ test leakage.
- Phức tạp truy vấn tăng; hàm snapshot phải là một chỗ duy nhất.
- Backfill chuyển chương cũ thành commit `approval_mode = LEGACY_AUTO`; fact cũ không có evidence mang predicate `legacy.statement`, không được giả là đã kiểm. Hàng `ACCEPTED` (từ chương không gắn cờ) vào context ở tầng riêng với phần token cố định; hàng còn lại ở `PROPOSED` chờ chủ dự án (`04` mục 9, `06` mục 9).

## Test

- Hai branch continuation từ cùng boundary: commit trên A không xuất hiện trong snapshot B và không đổi snapshot SOURCE.
- Snapshot tại `seq = S` bất biến sau mọi commit về sau.
- Canary: một fact chỉ có ở sau boundary không bao giờ vào context pack.
- Phân tích lại nguồn sau khi fork: continuation thấy assertion mới trong giới hạn boundary.

## Điều kiện xem lại

Truy vấn snapshot vượt ngân sách độ trễ ở cỡ dữ liệu thật (cân nhắc materialized snapshot), hoặc cần merge giữa các branch.

## Thay thế

APP ADR-011 điểm 1 (hai loại dự án, canon sinh/nguồn ở nơi riêng — thay bằng branch và `origin`). Bổ sung APP ADR-006, ADR-007; hiện thực PACK ADR-001, ADR-004.

## Mở/Chưa xác minh

- Chưa biết dữ liệu thật trong DB nên chưa kiểm được backfill.
- OD-02: dự án continuation đang tồn tại bị khoá tới khi có grant (ADR-016).
- Cơ chế ghi đè hàng kế thừa ở bất biến 4 đã có cột trong `04` nhưng vẫn là đề xuất, cần duyệt trước P3.
