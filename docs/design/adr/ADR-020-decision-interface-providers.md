# ADR-020: Decision interface với ba provider; NIE tự quyết định abstain

`DecisionProvider.decide(question, state) -> TypedDecision` có ba hiện thực: `rules`, `llm_json`, `jev`.
Jev tuỳ chọn, tắt mặc định, chạy shadow trước; không bao giờ quyết định canon, quyền hay chất lượng văn chương.
Ngưỡng, abstain và hành động là code của NIE.

**Status:** Proposed
**Date:** 2026-12-10

## Bối cảnh

- APP gọi judge bằng prompt tự do rồi parse JSON (`writing/engine.py:160-187`); judge fail-open (D3).
- Jev: API `POST https://api.typesafe.ai/v1/systemone`; không có abstain; `confidence` là độ tập trung phân phối, không phải P(đúng); vendor nêu yếu về số học, ngày tháng, phủ định, suy luận nhiều bước, prompt injection, thiên vị lựa chọn đầu; không có danh sách ngôn ngữ chính thức; early access từ 2026-09; host ở Mỹ (`../01-discovery-report.md` mục 11).

## Phương án đã xét

| Phương án | Đánh giá |
|---|---|
| A. Chỉ LLM với prompt JSON | Không đo/so được provider khác; domain dính prompt |
| B. Tích hợp thẳng SDK Jev | Khoá vendor, kiểu dữ liệu Jev lọt vào domain |
| C. **Port trung lập + `rules`/`llm_json`/`jev`** | **Chọn** |
| D. Classifier tự train | Chưa có dữ liệu gán nhãn |

## Quyết định

1. `TypedDecision` theo schema typed-decision v2: typing có điều kiện theo `outcome.type` (`choice`, `score`, `boolean`, `abstain`).
2. Tác vụ Jev được phép: triage/severity của finding, phân loại taxonomy, định tuyến escalation. **Không** được: phát hiện mâu thuẫn/timeline/số học, quyết định canon, đánh giá văn chương, quyền.
3. `rules` đi trước cho mọi điều kiện kiểm được chính xác.
4. Chính sách ngoài provider: ngưỡng nằm trong release manifest, khóa theo `(task, question_id, provider, model_version, rubric_version, language)`, dải abstain theo type, allowlist hành động, giới hạn chi phí. `abstain` (lý do theo enum của schema typed-decision v2) → provider mạnh hơn hoặc người. Ngưỡng không có `calibration_profile` chỉ dùng cho shadow.
5. Promote shadow → active theo từng tác vụ: ≥ 200 ca chủ dự án gán nhãn, macro-F1 ≥ phương án tốt nhất − 0,02, ECE ≤ 0,08, đo theo model version đã ghim [PROPOSAL].
6. Mỗi lần gọi ghi `decision_invocations` (có `shadow`, `label_json`).
7. Jev ghim `jev-1.14.0`, không dùng alias.
8. [PROPOSAL] Lệnh gọi ra vendor của decision provider đi qua cùng egress, budget, slot và ledger của gateway (ADR-016 quyết định 7).

Interface chi tiết: `../08-model-gateway-and-decision-interface.md`.

## Bất biến

1. Một `TypedDecision` không bao giờ tự gây side effect; code policy quyết định.
2. Shadow decision không đổi hành vi run.
3. Schema hợp lệ ≠ đúng; không ngưỡng nào được lấy từ tài liệu marketing.
4. Tắt `jev` không đổi code domain.
5. Với `choice`, xáo thứ tự lựa chọn và lưu thứ tự đã dùng để đo thiên vị vị trí [PROPOSAL].

## Hệ quả

- Thêm một lớp trừu tượng khi ban đầu chỉ có `rules` và `llm_json`.
- Gán nhãn 200 ca/tác vụ là công của chủ dự án; không có thì Jev không bao giờ active.
- Chi phí Jev nhỏ (0,042 USD/1M token vào) nhưng thêm một bên nhận dữ liệu.

## Test

- Contract test chung cho ba provider, gồm timeout, 429/529, output sai schema → `abstain` hoặc lỗi có mã, không phải "đạt".
- Tắt Jev: toàn bộ test writing vẫn qua.

## Điều kiện xem lại

Jev đổi API (SDK đã có thay đổi phá vỡ), đổi điều khoản dữ liệu, hoặc đo trên dữ liệu NIE không hơn `llm_json`.

## Thay thế

Cụ thể hoá PACK ADR-003 phần typed decision; bổ sung APP ADR-004.

## Mở/Chưa xác minh

- OD-06: hoãn Jev tới P7, chỉ shadow.
- Độ chính xác tiếng Việt mới chỉ có preprint bên thứ ba chưa kiểm.
- Rate limit và chứng nhận bảo mật của Jev chưa xác minh.
