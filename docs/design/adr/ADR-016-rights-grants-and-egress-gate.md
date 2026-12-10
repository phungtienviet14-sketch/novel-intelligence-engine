# ADR-016: Rights grant và một điểm chặn egress, mặc định từ chối

Quyền được ghi thành `rights_grants` có cơ sở, phạm vi thao tác, provider được phép, thời hạn và thu hồi.
Mọi dữ liệu rời máy phải đi qua kiểm tra egress trong Model Gateway; thiếu căn cứ thì từ chối.
Upload hay lời cam đoan của người dùng không phải bằng chứng sở hữu bản quyền.

**Status:** Proposed
**Date:** 2026-12-10

## Bối cảnh

- Không có cổng quyền: `source/cli.py:41-53` → `source/study.py:188,218` gửi toàn văn chương tới `https://api.deepseek.com` (D1).
- `external_content_allowed` được khai báo (`schemas/projects.py:21`) nhưng không code nào đọc, trong khi `README.md:66` nói truyền dữ liệu là opt-in.
- DeepSeek lưu dữ liệu tại PRC; retention và việc dùng nội dung API để train chưa xác minh.
- Sách đã import trên đĩa không có hồ sơ quyền.

## Phương án đã xét

| Phương án | Đánh giá |
|---|---|
| A. Dùng cờ `external_content_allowed` | Một boolean không nói được cơ sở, thao tác, provider, hạn, thu hồi |
| B. Kiểm quyền ở API | CLI và worker đi vòng (đúng đường lỗi D1) |
| C. **Grant + điểm chặn tại gateway (authoritative) + kiểm sớm ở các điểm vào** | **Chọn** |
| D. Chỉ cho model local | Phần cứng không đáp ứng |

## Quyết định

1. `rights_grants` với `basis`, `permitted_ops` (`INGEST`, `ANALYZE`, `EXTERNAL_PROCESSING`, `DERIVATIVE_GENERATION`, `EXPORT`, `BENCHMARK_USE`), `allowed_providers`, `attestation_text`, `evidence_ref`, `territory`, `effective_from`, `expires_at`, `revoked_at`.
2. Trạng thái dẫn xuất: `UNKNOWN`, `RESEARCH_ONLY`, `AUTHORIZED`, `REVOKED`, `EXPIRED`. Chỉ `AUTHORIZED` có `DERIVATIVE_GENERATION` mới cho sinh continuation.
3. Lớp dữ liệu: `PUBLIC`, `OWNER_PRIVATE`, `UNPUBLISHED_DRAFT`, `LICENSED_SOURCE`, `UNVERIFIED_SOURCE`, `READER_PII`, `SECRET`. `SECRET`, `READER_PII`, `UNVERIFIED_SOURCE` không bao giờ rời máy; `LICENSED_SOURCE` chỉ khi grant `EXTERNAL_PROCESSING` nêu tên provider.
4. Điểm kiểm: tạo continuation, enqueue run, đầu mỗi step, **egress ở gateway (quyết định cuối)**, commit, export.
5. Mỗi quyết định egress ghi một `egress_events` (`ALLOW`/`DENY`, lý do, `policy_version`, `source_revision_ids`).
6. Migration: dự án có `source_revision_id` nhận trạng thái `UNKNOWN`, bị chặn tới khi chủ dự án ghi grant.
7. [PROPOSAL] Adapter của `DecisionProvider` (llm_json, jev) cũng phải đi qua cùng pipeline egress + budget + ledger của gateway; không có đường ra vendor thứ hai.
8. [PROPOSAL] Quy tắc dẫn xuất, theo thứ tự: có grant bị `revoked_at` và không còn grant hiệu lực khác → `REVOKED`; mọi grant quá `expires_at` → `EXPIRED`; grant hiệu lực có `DERIVATIVE_GENERATION` và `basis != NONE` → `AUTHORIZED`; grant hiệu lực chỉ `ANALYZE` hoặc `basis = RESEARCH_EXCEPTION` → `RESEARCH_ONLY`; còn lại `UNKNOWN`. `RESEARCH_EXCEPTION` không bao giờ cho `DERIVATIVE_GENERATION`.

Thiết kế chi tiết, luồng dữ liệu, retention: `../13-security-rights-and-data-flow.md`.

## Bất biến

1. Không có byte nguồn nào rời máy nếu không có hàng `egress_events` `ALLOW` tương ứng được ghi trước lệnh gọi.
2. Mặc định `DENY`: thiếu `data_class`, thiếu `source_revision_ids` khi payload có nội dung nguồn, hoặc lỗi khi đánh giá policy đều là từ chối.
3. `data_class` của request là mức nghiêm nhất trong các segment; dữ liệu dẫn xuất từ nguồn (note, bible, summary) kế thừa lớp của nguồn [PROPOSAL].
4. Thu hồi có hiệu lực ngay ở bước kế tiếp; run chuyển `BLOCKED_RIGHTS`.

## Hệ quả

- Dự án continuation hiện có ngừng chạy sau P1 cho tới khi có grant.
- Người dùng phải khai cơ sở quyền; hệ thống không xác minh được tính đúng của lời khai, chỉ ghi lại.
- Một số tác phẩm sẽ chỉ dùng được ở chế độ không gửi ra ngoài (thực tế: không phân tích bằng LLM).

## Test

- CLI import → run không có grant: không có HTTP call (mock transport đếm 0), run `BLOCKED_RIGHTS`.
- Provider không nằm trong `allowed_providers` bị từ chối.
- Thu hồi giữa run; hết hạn giữa run.
- Test tĩnh: không module nào ngoài adapter được phép import `httpx` để gọi vendor.

## Điều kiện xem lại

Có model local đủ dùng; thêm provider có ZDR hợp đồng; hoặc cần nhiều người dùng (khi đó cần danh tính và kiểm soát truy cập).

## Thay thế

Sửa APP ADR-004 (lời hứa opt-in chưa được cài đặt). Bổ sung APP ADR-005, PACK ADR-003.

## Mở/Chưa xác minh

- OD-02: quyền của sách đã import.
- OD-03: provider nào được nhận lớp dữ liệu nào, kể cả `OWNER_PRIVATE`/`UNPUBLISHED_DRAFT` của dự án Original.
- Ánh xạ `basis` → `data_class` chưa được chốt [PROPOSAL cần duyệt: `OWN_WORK` → `OWNER_PRIVATE`, `PUBLIC_DOMAIN` → `PUBLIC`, `LICENSE`/`WRITTEN_PERMISSION` → `LICENSED_SOURCE`, còn lại → `UNVERIFIED_SOURCE`]. Hệ quả: nguồn chỉ có `RESEARCH_EXCEPTION` không được gửi ra ngoài.
- Không đưa ra kết luận pháp lý; chủ dự án tự chịu trách nhiệm về cơ sở quyền.
