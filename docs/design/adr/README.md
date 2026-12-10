# Chỉ mục ADR

Gom ba tập quyết định: APP ADR-001..012, PACK ADR-001..006 và ADR mới 013..021 của thiết kế này.
ADR mới đánh số từ 013 để không trùng; không file ADR cũ nào bị sửa. Việc chấp nhận một OD theo khuyến nghị (uỷ quyền trong chat ngày 2026-12-10, `../16-open-decisions.md`) không đổi trạng thái ADR.
Cột "Sau khi duyệt" chỉ có hiệu lực khi chủ dự án duyệt ADR tương ứng; cho tới lúc đó ADR mới ở trạng thái Proposed.

Ký hiệu: **Còn hiệu lực** (giữ nguyên quyết định); **Bổ sung/sửa** (amended: phần lõi giữ, một số điểm đổi); **Bị thay** (superseded, toàn bộ hoặc một phần).

## 1. ADR mới (Proposed, 2026-12-10)

| ADR | Quyết định | OD liên quan |
|---|---|---|
| [013](ADR-013-evolve-app-in-place.md) | Tiến hoá APP tại chỗ, modular monolith | OD-10 |
| [014](ADR-014-one-canon-core.md) | Một canon core cho hai chế độ | |
| [015](ADR-015-approval-policy-per-branch.md) | Phê duyệt theo branch, fail-closed | OD-01 |
| [016](ADR-016-rights-grants-and-egress-gate.md) | Rights grant + điểm chặn egress | OD-02, OD-03 |
| [017](ADR-017-postgres-workflow-no-redis.md) | Workflow trên PostgreSQL, bỏ Redis | OD-07 |
| [018](ADR-018-harness-release-manifest.md) | Release manifest theo content hash | |
| [019](ADR-019-configuration-only-evolution.md) | Evolution chỉ đổi cấu hình | OD-04, OD-13 |
| [020](ADR-020-decision-interface-providers.md) | Decision interface `rules`/`llm_json`/`jev` | OD-06 |
| [021](ADR-021-evidence-by-verified-quote-span.md) | Evidence bằng quote span đã xác minh | |

## 2. APP ADR (`APP\docs\adr`, đang "Accepted" 2026-12-06)

| ADR | Chủ đề | Sau khi duyệt | Ghi chú |
|---|---|---|---|
| 001 | Modular monolith | Bổ sung/sửa (013) | Thêm biên module cưỡng chế bằng test; code vendor chuyển từ `llm` sang `gateway` |
| 002 | PostgreSQL + pgvector | Còn hiệu lực | Embedding hoãn (OD-09); search là FTS + `pg_trgm`, thêm `unaccent` |
| 003 | Đồ thị quan hệ | Bổ sung/sửa (014) | Vẫn không dùng graph DB; quan hệ biểu diễn bằng assertion và bảng event |
| 004 | API-first | Bổ sung/sửa (016, 020) | Port tách theo năng lực; thêm cổng egress; adapter Anthropic và opt-in nêu trong ADR chưa từng được cài |
| 005 | Source revision bất biến | Còn hiệu lực | Bổ sung quyền (016) và passage cho evidence (021) |
| 006 | Canon có evidence | Bổ sung/sửa (014, 021) | Một enum status → `origin` + `epistemic_status` + `lifecycle` |
| 007 | Bitemporal, tri thức nhân vật | Bổ sung/sửa (014) | Trục giao dịch dùng commit `seq`; thêm `revealed_position`; `does_not_know` không còn là stance (không có hàng = không biết) |
| 008 | Job bền, resume | Bổ sung/sửa (017, 018) | Step, lease epoch, fingerprint theo release |
| 009 | Draft tách khỏi canon | Còn hiệu lực (nguyên tắc) | Phần quy tắc phê duyệt do ADR-015 quyết định |
| 010 | State machine + queue PostgreSQL | Bổ sung/sửa (017) | Bỏ Redis; thêm trạng thái và fencing |
| 011 | Viết tự chủ, canon sinh | **Bị thay một phần** (014, 015) | Thay: hai loại dự án, `FULL` mặc định. Giữ: commit nguyên tử, gate cứng hơn điểm số, retcon bằng branch, không bắt chước văn phong, không tự xuất bản |
| 012 | Gate tự động, budget cứng | **Bị thay một phần** (015) | Thay: không bao giờ chờ người, nhận chương lỗi kèm cờ. Giữ: budget guard (thành giữ chỗ nguyên tử), secrets, tự phục hồi |

Lưu ý: mục lục ADR trong `APP\docs\architecture\ARCHITECTURE.md` thiếu ADR-012.

## 3. PACK ADR (`PACK\docs\adr`, "Proposed")

| ADR | Chủ đề | Trạng thái | Cụ thể hoá bởi |
|---|---|---|---|
| PACK-001 | Hai chế độ, core chung | Còn hiệu lực | 014 |
| PACK-002 | Evolution cô lập | Còn hiệu lực | 019 |
| PACK-003 | Port model/decision trung lập | Còn hiệu lực | 016, 020 |
| PACK-004 | Canon theo branch, có evidence | Còn hiệu lực | 014, 021 |
| PACK-005 | Bằng chứng người đọc cho claim văn chương | Còn hiệu lực | `../11-evaluation-and-human-benchmark.md` |
| PACK-006 | Modular monolith trước | Còn hiệu lực | 013 |

Sáu ADR của PACK thiếu ngày, bối cảnh, phương án và điều kiện xem lại; các ADR 013-021 bổ sung phần đó.

## Mở/Chưa xác minh

- Toàn bộ ADR 013-021 chờ chủ dự án duyệt việc triển khai. OD-01..OD-13 đã chấp nhận theo khuyến nghị; grant cho sách (OD-02), consent gửi draft/brief theo project (OD-03), chi tiền thật (OD-04) và provider mới (OD-05, OD-06) vẫn cần xác nhận riêng (`../16-open-decisions.md`).
- OD-10 (phương án B): bản nháp đã nằm trong `APP\docs\design` [VERIFIED: `git ls-files`, 2026-12-10]; cần chép lại bản đã sửa.
- Chưa rà lại từng câu của APP ADR-002, 003, 005 với hành vi code (chỉ đọc ADR và code liên quan lỗi D1-D10).
