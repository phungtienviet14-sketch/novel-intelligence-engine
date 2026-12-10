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
3. Lớp dữ liệu: `PUBLIC`, `OWNER_PRIVATE`, `UNPUBLISHED_DRAFT`, `LICENSED_SOURCE`, `UNVERIFIED_SOURCE`, `READER_PII`, `SECRET`. `SECRET`, `READER_PII`, `UNVERIFIED_SOURCE` không bao giờ rời máy; `LICENSED_SOURCE` chỉ khi grant `EXTERNAL_PROCESSING` nêu tên provider. Ánh xạ basis: `OWN_WORK` → `OWNER_PRIVATE`; `PUBLIC_DOMAIN` → `PUBLIC`; `LICENSE`, `WRITTEN_PERMISSION`, `RESEARCH_EXCEPTION` → `LICENSED_SOURCE`; `NONE` hoặc không có grant → `UNVERIFIED_SOURCE`.
4. Điểm kiểm: tạo continuation, enqueue run, đầu mỗi step, **egress ở gateway (quyết định cuối)**, commit, export. Ở gateway, policy được đánh giá lại sau khi giành slot và trước mỗi lần thử.
5. Mỗi quyết định egress ghi một `egress_events` (`ALLOW`/`DENY`, lý do, `policy_version`, `source_revision_ids`).
6. Migration: dự án có `source_revision_id` nhận trạng thái `UNKNOWN`, bị chặn tới khi chủ dự án ghi grant.
7. [PROPOSAL] Adapter của `DecisionProvider` (llm_json, jev) cũng phải đi qua cùng pipeline egress + budget + ledger của gateway; không có đường ra vendor thứ hai.
8. Quy tắc suy ra trạng thái nằm ở `../13-security-rights-and-data-flow.md` mục 6.1: `AUTHORIZED` đòi `DERIVATIVE_GENERATION`, grant chỉ có `ANALYZE` là `RESEARCH_ONLY`. `RESEARCH_EXCEPTION` không bao giờ cho `DERIVATIVE_GENERATION`.
9. Tạo project ở cả hai mode ghi grant nội dung project với provider đã công khai, sau bước đồng ý tường minh (OD-03). Grant này không bao sách import.
10. Lời gọi thí nghiệm và đánh giá cũng qua cùng gate: mỗi database experiment/benchmark có project synthetic cho mỗi phiên bản dataset với grant thật (`BENCHMARK_USE`, `EXTERNAL_PROCESSING`); `BENCHMARK_USE` được xét tại egress.

Thiết kế chi tiết, luồng dữ liệu, retention: `../13-security-rights-and-data-flow.md`.

## Bất biến

1. Không có byte nguồn nào rời máy nếu không có hàng `egress_events` `ALLOW` tương ứng được ghi trước lệnh gọi.
2. Mặc định `DENY`: thiếu `data_class`, thiếu `source_revision_ids` khi payload có nội dung nguồn, hoặc lỗi khi đánh giá policy đều là từ chối.
3. `data_class` của request là mức nghiêm nhất trong các segment; dữ liệu dẫn xuất từ nguồn (note, bible, summary) kế thừa lớp của nguồn [PROPOSAL].
4. Thu hồi có hiệu lực ngay ở lần thử kế tiếp; run chuyển `BLOCKED_RIGHTS`, không bao giờ `CANCELLED`. Dữ liệu có lineage tới revision không còn grant active bị loại khỏi retrieval.

## Hệ quả

- Dự án hiện có (continuation lẫn original) không gọi ra ngoài được sau P1 cho tới khi có grant; P1 giao kèm CLI `nie rights grant|revoke|status` và cờ đồng ý.
- Người dùng phải khai cơ sở quyền; hệ thống không xác minh được tính đúng của lời khai, chỉ ghi lại.
- Một số tác phẩm sẽ chỉ dùng được ở chế độ không gửi ra ngoài (thực tế: không phân tích bằng LLM).

## Test

- CLI import → run không có grant: không có HTTP call (mock transport đếm 0), run `BLOCKED_RIGHTS`.
- Provider không nằm trong `allowed_providers` bị từ chối.
- Thu hồi giữa run; hết hạn giữa run.
- Test tĩnh: không module nào ngoài adapter được phép import `httpx`, `requests`, `urllib.request`, `http.client` hay `socket` để gọi vendor (`../03-c4-architecture.md` mục 5).
- Ma trận egress, `RESEARCH_EXCEPTION`: có `EXTERNAL_PROCESSING` nêu provider thì phân tích được gửi; không nêu thì bị từ chối; sinh chương luôn bị từ chối.

## Điều kiện xem lại

Có model local đủ dùng; thêm provider có ZDR hợp đồng; hoặc cần nhiều người dùng (khi đó cần danh tính và kiểm soát truy cập).

## Thay thế

Sửa APP ADR-004 (lời hứa opt-in chưa được cài đặt). Bổ sung APP ADR-005, PACK ADR-003.

## Mở/Chưa xác minh

- OD-02: quyền của sách đã import.
- OD-03: provider nào được nhận lớp dữ liệu nào, kể cả `OWNER_PRIVATE`/`UNPUBLISHED_DRAFT` của dự án Original.
- Không đưa ra kết luận pháp lý; chủ dự án tự chịu trách nhiệm về cơ sở quyền.
