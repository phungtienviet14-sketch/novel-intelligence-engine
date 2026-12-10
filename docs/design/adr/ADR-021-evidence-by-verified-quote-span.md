# ADR-021: Evidence là quote span được code xác minh

Mọi assertion, `knowledge_states`, event và việc mở/đóng thread do model trích phải kèm một đoạn trích mà code tìm thấy nguyên văn trong passage nguồn hoặc trong draft đã chốt hash.
Offset do code tính, không tin model.
Quote tồn tại là điều kiện cần, không chứng minh assertion đúng.

**Status:** Proposed
**Date:** 2026-12-10

## Bối cảnh

- Fact hiện là câu tự do kèm số chương, không span (`db/models/writing.py:137-148`, D5); fact mới lấy thẳng từ JSON của giám khảo (`writing/engine.py:494`).
- APP ADR-006 đã "Accepted" yêu cầu evidence span nhưng chưa cài đặt.
- Chế độ Continuation cần phân biệt điều nguồn nói và điều model suy ra.

## Phương án đã xét

| Phương án | Đánh giá |
|---|---|
| A. Không evidence | Hiện trạng; không audit được |
| B. Dẫn số chương (như storycanon) | Không kiểm được bằng code |
| C. Dẫn id passage | Model có thể gán đoạn không liên quan mà không bị phát hiện |
| D. **Quote span, code đối chiếu nguyên văn** | **Chọn** |
| E. Đối chiếu bằng embedding similarity | Không xác định, cần egress hoặc model local |

## Quyết định

1. Extractor trả `quote` + `passage_id` (hoặc draft); code tìm quote.
2. Chuẩn hoá hai phía như nhau: Unicode NFC, bỏ ký tự vô hình, gộp khoảng trắng. **Không** bỏ dấu, không so mờ.
3. `evidence_refs`: `target_type` (`ASSERTION`, `KNOWLEDGE_STATE`, `EVENT`, `THREAD_OPEN`, `THREAD_CLOSE`) và id đích tương ứng, `passage_id` hoặc `draft_id`, `char_start`, `char_end` (trên văn bản gốc, do code ánh xạ lại), `quote_sha256`, `verified_by_code`, `extractor_release_id`. Không cần lưu lại chữ của quote.
4. Quote không tìm thấy → mục đó bị loại khỏi delta, **không** lưu hàng `REJECTED`; ghi finding `INFO` (`extract.evidence_rejected`) và đếm trong coverage report để đo tỷ lệ bịa. Chỉ mục bị loại, không chặn cả draft. Không có vòng sửa quá một lần.
5. Quote xuất hiện nhiều lần → lấy vị trí gần `hint_start` nhất; không có hint thì loại vì mơ hồ [PROPOSAL].
6. [PROPOSAL] Độ dài quote 12-400 ký tự để tránh trích một từ khớp ngẫu nhiên và tránh chép đoạn dài.
7. `source_passages` mang `sha256`; passage bất biến theo revision.
8. Assertion `origin = USER` dựa trên quyết định của người (commit `DECISION`/`CORRECTION`), không cần quote. Bible và thiết lập ban đầu của dự án Original không có draft để trích: vào canon bằng commit `DECISION` với `origin = USER`, luôn cần chủ dự án duyệt (kể cả branch `AUTO_GATED`), được miễn evidence.
9. Miễn trừ duy nhất còn lại: `legacy.statement` do backfill tạo; code mới không được tạo predicate này.

Luồng trích xuất và commit: `../06-narrative-memory-and-canon.md`.

## Bất biến

1. Không có assertion `lifecycle = ACCEPTED`, `knowledge_states`, event hay thao tác mở/đóng thread do model trích mà thiếu ít nhất một `evidence_refs.verified_by_code = true`.
2. Evidence của assertion `origin = SOURCE` trỏ tới passage thuộc đúng `source_revision` của branch.
3. Evidence của assertion `origin = GENERATED` trỏ tới draft có `artifact_sha256` đúng bằng bản được commit.
4. Evidence không trỏ ra ngoài boundary của snapshot đang dùng.

## Hệ quả

- Tăng token output của Extractor và một phần assertion đúng bị loại vì model diễn đạt lại quote.
- Suy luận (`INFERRED`) vẫn cần quote làm chỗ dựa; kết luận từ nhiều đoạn cần nhiều ref.
- Không chặn được trích đúng chữ nhưng hiểu sai (phủ định, lời nói dối của nhân vật): cần reviewer, conflict và người duyệt.

## Test

- Quote bịa, quote đổi một chữ, quote khác dấu → bị loại.
- Văn bản NFD so với NFC → vẫn khớp và offset đúng.
- Property: `text[char_start:char_end]` sau chuẩn hoá băm ra đúng `quote_sha256`.

## Điều kiện xem lại

Tỷ lệ assertion đúng bị loại đo được quá cao, hoặc xuất hiện cách kiểm entailment đã được hiệu chỉnh.

## Thay thế

Cụ thể hoá APP ADR-006 và PACK ADR-004. Bốn status của ADR-006 được thay bằng `epistemic_status` + `lifecycle` (ADR-014).

## Mở/Chưa xác minh

- Chưa đo tỷ lệ khớp quote với model thật trên tiếng Việt và tiếng Trung.
- Sửa chữ một chương đã commit có thể làm quote cũ không còn trong bản mới: evidence vẫn trỏ draft cũ và được gắn cờ `extract.evidence_stale` (`06` mục 7).
- OD-11: phạm vi ngôn ngữ đầu tiên.
