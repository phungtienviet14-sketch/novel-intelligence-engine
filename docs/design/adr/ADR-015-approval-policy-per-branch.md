# ADR-015: Chính sách phê duyệt theo branch, luôn fail-closed

Mỗi canon branch có `approval_policy` = `HUMAN` hoặc `AUTO_GATED`.
Ở cả hai, draft còn finding BLOCKER mở không bao giờ cập nhật canon; judge hoặc validator lỗi được tính là BLOCKER.
Mặc định: `NOVEL_CONTINUATION` → `HUMAN`; `ORIGINAL_CREATION` → `AUTO_GATED` (chờ OD-01).

**Status:** Proposed
**Date:** 2026-12-10

## Bối cảnh

- APP ADR-012 quyết định không bao giờ chờ người: hết 2 lần viết lại thì commit bản tốt nhất kèm cờ (`packages/nie_core/writing/engine.py:477-499`, D2).
- Judge trả JSON hỏng thì chương được coi là sạch (`engine.py:379-393`, D3).
- PACK: draft bị loại hoặc lỗi không được vào canon; canon commit cần phê duyệt theo cấu hình.
- Chủ dự án từng muốn viết tự động hoàn toàn (APP ADR-011, ADR-012).

## Phương án đã xét

| Phương án | Đánh giá |
|---|---|
| A. Luôn cần người duyệt | An toàn nhất; bỏ mất nhu cầu viết tự động |
| B. Giữ nguyên tự động + cờ | Canon nhiễm lỗi vĩnh viễn; trái PACK |
| C. **Chính sách theo branch, BLOCKER luôn chặn** | **Chọn** |
| D. Tự duyệt theo điểm/confidence | Điểm LLM chưa được hiệu chỉnh; trái PACK ADR-005 |

## Quyết định

1. `canon_branches.approval_policy`; `writing_projects.approval_policy_default` là giá trị khởi tạo.
2. `AUTO_GATED` chỉ có hiệu lực khi chủ dự án đã ghi một **phê duyệt thường trực** [PROPOSAL: hàng `approvals` với `subject_type = 'BRANCH_POLICY'`, thu hồi bằng hàng `REJECT` mới hơn]. Draft không có BLOCKER trên branch `AUTO_GATED` mà thiếu phê duyệt đó sang `HUMAN_REVIEW`.
3. Draft: sau 2 revision vẫn còn BLOCKER mở → `QUALITY_BLOCKED` → `HUMAN_REVIEW`; run chuyển `WAITING_FOR_INPUT` (reason `QUALITY_BLOCKED`) và không tự viết chương kế.
4. `canon_commits.approval_mode` ghi đúng thực tế: `HUMAN`, `AUTO_GATED`, `IMPORT`, `LEGACY_AUTO`. Đường commit chọn theo **trạng thái draft**: từ `HUMAN_REVIEW` cần một dòng `approvals` khớp hash và ghi `HUMAN` + `approved_by`, trên mọi branch; từ `REVIEWING` chỉ khi `AUTO_GATED` có phê duyệt thường trực, ghi `AUTO_GATED`.
5. Người dùng có thể `DISMISSED_BY_USER` một finding kèm `dismissed_reason`; đó là hành động của người, được audit, không có đường tự động. Ngoại lệ không dismiss được: `review.unavailable`, `review.schema_invalid`, `V-BND-01`, `V-INJ-01` và detector an toàn/quyền; chỉ gỡ bằng một lần chạy lại thành công, `CommitService` cưỡng chế.
6. Continuation chỉ sinh được khi quyền là `AUTHORIZED` (ADR-016); chính sách phê duyệt không thay cổng quyền.
7. Delta canon được trích và kiểm **trước** quyết định; một phê duyệt khoá cả hash draft lẫn hash delta, không có phê duyệt riêng cho delta.

## Bất biến

1. Không tồn tại `canon_commits` kind `CHAPTER` mà draft của nó còn finding `severity = BLOCKER, status = OPEN`.
2. Review không chạy được hoặc output không parse được tạo BLOCKER hạ tầng (`detector_id` `review.unavailable` hoặc `review.schema_invalid`, `taxonomy_code` NULL), không bao giờ tạo kết quả "đạt". Hết retry transport hoặc hết ngân sách thì run dừng (`PAUSED`, `BLOCKED_BUDGET`), cũng không tạo kết quả "đạt".
3. `ACCEPTED` trực tiếp (không qua `HUMAN_REVIEW`) chỉ khi `AUTO_GATED`, có phê duyệt thường trực còn hiệu lực và không có BLOCKER mở.
4. Draft bị loại hoặc cách ly không xuất hiện trong retrieval.

## Hệ quả

- Run tự động có thể dừng giữa chừng; UI phải có hàng đợi review ngay từ khi sửa D2 (P1: tối thiểu liệt kê, chấp nhận, loại, viết lại).
- Chương cũ đã commit kèm cờ vẫn còn: backfill thành `LEGACY_AUTO`, giữ cờ thành finding `OPEN` gắn vào chương, branch `FROZEN` tới khi chủ dự án "acknowledge legacy chapter" bằng commit `CORRECTION`; không tự sửa lịch sử [PROPOSAL].
- Tỷ lệ BLOCKER giả của judge quyết định mức tự động thực tế: phải đo.

## Test

- Judge trả rác → draft không đạt, không có commit.
- `AUTO_GATED` không có phê duyệt thường trực → hành xử như `HUMAN`.
- Chương bị chặn trên branch `AUTO_GATED`, người dismiss rồi duyệt → commit được, `approval_mode = HUMAN`.
- Dismiss `review.unavailable` → bị từ chối.
- Property test: mọi đường trong state machine tới commit đều đi qua kiểm bất biến 1 bên trong transaction commit.
- Test cũ `test_runs_out_of_rewrites_then_accepts_best_with_flags` được đổi thành khẳng định ngược lại.

## Điều kiện xem lại

Đo được tỷ lệ BLOCKER giả quá cao làm viết tự động không dùng được, hoặc nghiên cứu người đọc cho thấy cần đổi mặc định.

## Thay thế

APP ADR-012 điểm 1-2 (không bao giờ chờ người; nhận và gắn cờ); APP ADR-011 điểm 2 (`FULL` mặc định) và phần phê duyệt trong ADR-009 đã sửa bởi ADR-011. Giữ: commit nguyên tử, gate cứng, vòng sửa có giới hạn.

## Mở/Chưa xác minh

- OD-01: mặc định theo mode.
- Chưa có số liệu tỷ lệ chương bị chặn trên model thật.
