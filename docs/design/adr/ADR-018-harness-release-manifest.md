# ADR-018: Harness Release là manifest bất biến, định danh bằng content hash

Mọi cấu hình ảnh hưởng đầu ra được gom thành một manifest; `release_id` là sha256 của dạng canonical.
Channel `stable`, `canary`, `experiment` chỉ là con trỏ; rollback là di chuyển con trỏ.
Prompt chuyển từ chuỗi trong code ra file có version dưới `prompts/`.

**Status:** Proposed
**Date:** 2026-12-10

## Bối cảnh

- Prompt inline, không version (`writing/prompts.py`, `source/prompts.py`); cache study note khoá theo model nhưng không theo prompt (`db/models/source.py`).
- `llm_usage` không ghi prompt version, tham số, model trả về (D10).
- PACK yêu cầu mọi run tái lập được từ cấu hình có version.

## Phương án đã xét

| Phương án | Đánh giá |
|---|---|
| A. Chỉ ghi git commit | Không bao được cấu hình runtime, model, prompt đổi ngoài code |
| B. Bảng cấu hình sửa được | Mất lịch sử, run cũ không giải thích được |
| C. **Manifest bất biến băm nội dung + channel** | **Chọn** |
| D. Model/prompt registry bên ngoài | Thêm service, thêm luồng dữ liệu |

## Quyết định

1. `harness_releases(release_id, manifest_json, created_at)`; trường manifest: `code_commit`, `code_dirty`, `module_api_version`, `db_schema_head`, `prompt_bundle_sha256`, `workflow_version`, `workflow_params`, `agent_contract_version`, `model_routing {role: {provider, model, params}}`, `provider_profile_sha256`, `decision {provider, model, rubric_version, thresholds}` (`thresholds` là danh sách khóa theo task, câu hỏi, provider, model, rubric, ngôn ngữ, kèm `calibration_profile`), `retrieval_config`, `memory_policy_version`, `extraction_schema_version`, `genre_profile_version`, `rights_policy_version`, `safety_policy_version`, `parent_release_id`, `change_level` 1..4, `created_at`.
2. Version bộ đánh giá và benchmark nằm trong **experiment manifest**, không nằm trong release, để candidate không sửa được.
3. `release_channels(channel, release_id, previous_release_id, scope_branch_id, canary_start_seq, changed_by, changed_at)`; `canary` bắt buộc có `scope_branch_id`. Release đóng băng trong `nie_exp` phải qua bước `releases import` (tính lại hash) vào `nie` trước khi mở canary.
4. Run ghim `release_id` lúc tạo; đổi channel không ảnh hưởng run đang chạy.
   Deploy code hoặc schema tự tạo release (cấu hình `stable` hiện tại cộng commit/schema của build) và chuyển `stable` sau G0/G1; G2-G7 dành cho candidate của Evolution. Build lệch manifest thì ghi `repro_level` và cảnh báo, không làm run fail.
5. Mức tái lập ghi theo run: `EXACT`, `CONFIG_REPLAY`, `EVIDENCE_REPLAY`. Lệnh gọi LLM tối đa là `CONFIG_REPLAY`.
6. `model_returned` đổi so với lần trước → đánh dấu release `DRIFTED`, chạy lại regression.
7. [PROPOSAL] Canonical hoá: JSON UTF-8 NFC, khoá sắp xếp, không khoảng trắng; số là JSON number ở dạng thập phân ngắn nhất, không ký hiệu mũ, giá trị nguyên không có phần thập phân. Hash không gồm `release_id`, `created_at`, `parent_release_id`.
8. [PROPOSAL] Channel `stable` từ chối release có `code_dirty = true`.

Schema: `../specs/` (harness-release-manifest v2). Quy trình promotion: `../10-experiment-versioning-and-promotion.md`.

## Bất biến

1. Hàng `harness_releases` không `UPDATE`/`DELETE`; hash tính lại phải khớp `release_id`.
2. Prompt bundle được nạp theo hash từ `prompt_bundles`; file dưới `prompts/` chỉ là nguồn để cắt release mới. Nội dung nạp lệch hash thì từ chối khởi động run.
3. Mọi `model_invocations` có `release_id`.
4. Rollback không xoá release hay kết quả thí nghiệm.

## Hệ quả

- Mọi thay đổi cấu hình sản xuất phải tạo release (một lệnh CLI), kể cả sửa một dấu phẩy trong prompt. Deploy code là ngoại lệ tự động.
- Release không đảm bảo output giống nhau: vendor có thể đổi model sau alias.
- Artifact request/response mặc định giữ 90 ngày, nên `EVIDENCE_REPLAY` có hạn.

## Test

- Cùng nội dung manifest → cùng hash trên Windows và Linux (golden hash); khác `created_at` hoặc `parent_release_id` không đổi hash.
- Sửa file prompt mà không cắt release → run vẫn dùng bundle đã đóng băng.
- Deploy build mới → run không fail; rollback release cũ vẫn chạy, có cảnh báo.
- Chuyển channel rồi quay lại cho đúng release cũ.

## Điều kiện xem lại

Số trường manifest hoặc tần suất release làm so sánh bằng tay không khả thi.

## Thay thế

Bổ sung APP ADR-008 (fingerprint gồm prompt/schema/model profile) và ADR-009 điểm ghi version; không thay ADR nào.

## Mở/Chưa xác minh

- Chưa xác minh DeepSeek trả chuỗi model đủ chi tiết để phát hiện drift.
