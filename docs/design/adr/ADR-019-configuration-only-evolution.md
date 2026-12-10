# ADR-019: Evolution chỉ đổi cấu hình cho tới Phase 7

Candidate là một patch khai báo lên một release, do code tin cậy thi hành.
Candidate không chạy code, không đổi evaluator, benchmark, chính sách quyền/an toàn hay schema.
Promotion qua cổng đo được; auto-promote Level 1 mặc định tắt.

**Status:** Proposed
**Date:** 2026-12-10

## Bối cảnh

- APP chưa có benchmark, experiment hay version prompt.
- PACK ADR-002 yêu cầu Evolution cô lập và không sửa trực tiếp production.
- Máy đơn, một người: sandbox đủ mạnh cho code không tin cậy tốn công lớn.

## Phương án đã xét

| Phương án | Đánh giá |
|---|---|
| A. Agent tự sửa code trong worktree rồi benchmark | Bề mặt tấn công và công sandbox lớn; có thể sửa chính phép đo |
| B. **Patch khai báo theo allowlist** | **Chọn** |
| C. Chỉ chỉnh tay, không engine | Không đạt yêu cầu; không có thí nghiệm có kiểm soát |
| D. Framework tối ưu prompt tự động | Đường gọi model riêng; tối ưu theo điểm LLM dễ Goodhart |

## Quyết định

1. Allowlist patch: `prompt_bundle_sha256` (chỉ template planner, writer, editor, style), `workflow_params`, `retrieval_config`, `model_routing` (chỉ `Planner`, `Writer`, `Editor`; chỉ provider chủ dự án cho phép), `memory_policy_version`, ngưỡng `decision`. Trường khác bị validator từ chối. Template và routing của reviewer và extractor chỉ chủ dự án đổi (level 4).
2. Thí nghiệm chạy ở `exp-worker`: database `nie_exp`, role `nie_exp` (chỉ ghi kết quả thô), key và budget riêng, không mount `data/originals`. Gate và trạng thái candidate thuộc role `nie_ctl`. Holdout nằm ngoài repo và ngoài `nie_exp`, chấm bằng lệnh one-shot `eval` với role `nie_eval`; kiểm trùng holdout cũng chạy ở đó. Trial đạt hay không chỉ do detector và judge của suite, giống nhau cho hai arm.
3. `HypothesisDesigner` chỉ thấy tổng hợp pass/fail của holdout; tối đa 5 lần đánh giá mỗi phiên bản holdout; số experiment trên một phiên bản VALIDATION cũng bị giới hạn và ghi lại.
4. Cổng G0-G7 theo `../10-experiment-versioning-and-promotion.md`; owner duyệt với `change_level >= 2` và mọi thay đổi quyền, bảo mật, riêng tư, schema, benchmark. G6 là phán đoán của chủ dự án, không kèm tuyên bố chất lượng trừ khi khai trước margin non-inferiority và đủ cỡ mẫu.
5. Level 1 chỉ auto-promote khi chủ dự án bật.
6. Level 4 (code) không do engine tạo trước Phase 7; Phase 7 chỉ cho **đề xuất** patch cô lập để người review.

Vòng đời candidate và giao thức: `../09-evolution-engine.md`, `../10-experiment-versioning-and-promotion.md`.

## Bất biến

1. Không module nào import `evolution`; `evolution` không ghi database production. Đường duy nhất sang `nie` là `releases import` rồi đổi channel, do module `releases` thực hiện theo lệnh của chủ dự án.
2. Manifest candidate đóng băng (`MANIFEST_FROZEN`) trước khi chạy thí nghiệm đầu tiên.
3. Experiment manifest (suite, benchmark, tiêu chí dừng) do code và chủ dự án đặt, candidate không sửa được.
4. Holdout không đọc được bởi role `nie_exp`.

## Hệ quả

- Không khám phá được cải tiến đòi đổi code hay topology tự do; chấp nhận.
- Phần lớn giá trị ban đầu phụ thuộc chất lượng benchmark và ngân sách: 5 USD toàn cục không đủ; một thí nghiệm 40 ca khoảng 5-10 USD [ASSUMPTION từ giá niêm yết].
- Cỡ mẫu nhỏ chỉ chặn được hồi quy, không chứng minh được cải thiện.

## Test

- Patch chứa trường ngoài allowlist, kể cả template hoặc routing của reviewer/extractor, bị từ chối.
- Role `nie_exp` không đổi được gate, trạng thái candidate, verdict holdout hay số dư ngân sách.
- Từ `exp-worker`: đọc holdout, ghi DB production, mount originals đều thất bại.
- Rollback channel khôi phục release trước trong một lệnh.

## Điều kiện xem lại

Phase 6 cho thấy cấu hình đã bão hoà (không candidate nào qua cổng trong nhiều vòng), và đã có cô lập cấp container/VM cho code.

## Thay thế

Không thay ADR APP nào. Cụ thể hoá PACK ADR-002 và ADR-005.

## Mở/Chưa xác minh

- OD-04 (budget experiment/evaluation), OD-05 (model family thứ hai), OD-12 (panel người đọc), OD-13 (auto-promote Level 1).
- Mọi ngưỡng cổng là [PROPOSAL], chưa có baseline đo.
- Cô lập bằng role/database trên cùng PostgreSQL instance yếu hơn cô lập máy.
