# 15 — Roadmap triển khai

Roadmap cho **một lập trình viên**, tiến hoá tại chỗ ứng dụng đã có ở `Documents\novel-intelligence-engine` (ADR-013). Thứ tự ưu tiên là **bịt rủi ro trước, thêm khả năng sau**: các lỗi đang tồn tại (D1–D10, xem `01-discovery-report.md`) được sửa trước khi xây lõi mới. Thời lượng là ước lượng [ASSUMPTION], không phải cam kết.

Chỉ bắt đầu một phase khi: (1) bạn đã duyệt thiết kế, (2) các quyết định "cần trước" của phase đó trong `16-open-decisions.md` đã có câu trả lời, (3) exit criteria của phase trước đã được chạy và quan sát thấy đạt.

## 1. Tổng quan

| Phase | Nội dung | Ước lượng | Cần quyết trước | Ứng với PACK |
|---|---|---|---|---|
| P0 | Baseline: commit, remote riêng, backup | 0,5 tuần | OD-10 | Phase 0 |
| P1 | Sửa lỗi an toàn trên code hiện tại | 1–2 tuần | OD-01, OD-02, OD-03 | (mới) |
| P2 | Traceability: gateway port, ledger, release manifest | 2 tuần | OD-07 | Phase 1 |
| P3 | Canon và knowledge | 3–4 tuần | OD-11 | Phase 2 |
| P4 | Hai chế độ viết trên lõi mới, UI duyệt | 3–4 tuần | OD-08 | Phase 3 |
| P5 | Hệ chất lượng và baseline | 2–3 tuần | OD-04, OD-05, OD-12 | Phase 4 |
| P6 | Evolution chỉ-cấu-hình | 3 tuần | OD-13 | Phase 5 |
| P7 | Nâng cao: Jev shadow, retrieval, topology, đề xuất code | mở | OD-06, OD-09 | Phase 6 |

```mermaid
flowchart LR
  P0["P0 Baseline"] --> P1["P1 An toàn"]
  P1 --> P2["P2 Traceability"]
  P2 --> P3["P3 Canon/Knowledge"]
  P3 --> P4["P4 Hai chế độ viết"]
  P2 --> P5["P5 Chất lượng"]
  P4 --> P5
  P5 --> P6["P6 Evolution config"]
  P6 --> P7["P7 Nâng cao"]
```

## 2. P0 — Baseline (không đổi hành vi)

Lý do: repo ứng dụng **chưa có commit nào** [VERIFIED: `git log` báo nhánh `main` chưa có commit]. Mọi sửa đổi trước khi có commit đầu tiên đều không thể hoàn tác.

1. Rà `git status`, xác nhận `.env` và `data/` bị ignore; kiểm tra ảnh trong `docs/images` có chụp nội dung sách có bản quyền hay không trước khi đưa lên bất cứ remote nào.
2. Commit baseline, tạo remote **private**, push.
3. Backup `data/originals` và volume PostgreSQL (nếu đã có dữ liệu) sang ổ khác; thử khôi phục một lần.
4. Chạy lại unit test, ghi kết quả; khởi động Docker và chạy integration test **trên database scratch** để có baseline (đợt khảo sát này chưa chạy).
5. Copy `design/` vào `docs/design/` của app repo, ADR đánh số từ 013 (OD-10).

**Exit:** có commit và remote; bản ghi kết quả unit + integration test; restore thử thành công.
**Rollback:** không cần (không đổi hành vi).

## 3. P1 — Sửa lỗi an toàn (phase tiếp theo tối thiểu và an toàn)

Làm trên cấu trúc hiện tại, chưa refactor module. Mỗi mục viết test trước, một commit riêng.

| # | Việc | Lỗi | File chính | Test chấp nhận |
|---|---|---|---|---|
| 1.1 | Bảng `rights_grants` và `egress_events`; kiểm tra quyền khi tạo continuation, khi enqueue run, và **ngay trước mỗi lần gọi model** trong lớp bọc `BudgetedLlm`. Migration `0005`. Project continuation cũ → `UNKNOWN` | D1 | `llm/budget.py`, `source/importer.py`, `services/writing.py`, migration mới | Project continuation không có grant: 0 request tới provider (kiểm bằng client giả đếm lời gọi) |
| 1.2 | Không commit chương còn blocking issue; giữ draft, run sang `WAITING_FOR_INPUT`. Thêm thao tác duyệt/viết lại tối thiểu | D2 | `writing/engine.py`, `writing/runner.py`, `writing/store.py`, router | Chương mâu thuẫn nặng: `chapters`, `canon_facts`, `canon_threads` không đổi |
| 1.3 | Judge fail-closed: JSON hỏng sau 1 lần sửa → blocking; severity so khớp theo tập đóng, giá trị lạ → blocking | D3 | `writing/engine.py:369-402` | Judge trả rác 2 lần → chương không được commit |
| 1.4 | Heartbeat chỉ cho run đang thực thi; thêm `lease_epoch`, mọi ghi trạng thái kèm điều kiện epoch | D4, D7 | `workers/src/nie_worker/main.py`, `writing/runner.py` | Giả lập `execute_run` ném lỗi: run được claim lại; worker cũ ghi muộn bị từ chối |
| 1.5 | Đặt trước ngân sách bằng một `UPDATE` có điều kiện; settle sau; timeout → ghi `OUTCOME_UNKNOWN` ở mức đã đặt | D6 | `llm/budget.py`, `llm/openai_compat.py` | 2 luồng gọi song song sát trần: tổng không vượt limit |
| 1.6 | Chương EPUB định danh theo (volume, chapter, position); import phát hiện trùng số thì báo lỗi, không bỏ chương | D8 | `source/epub.py`, `source/importer.py` | EPUB tổng hợp 2 quyển đánh số lại: giữ đủ chương |
| 1.7 | Dry run không ghi vào project thật (cờ `is_dry_run` trên project, mock chỉ chạy với project dry-run) | D9 | `services/writing.py`, `writing/runner.py` | Provider mock trên project thật → bị từ chối |
| 1.8 | `hide_parameters=True`; sửa README/ARCHITECTURE cho đúng hiện trạng | D1, D10 | `db/session.py`, docs | Lỗi DB giả lập không in nội dung chương vào log |

**Exit:** toàn bộ test cũ và mới xanh (unit + integration trên DB scratch); chạy tay một run mock trên project dry-run; xác nhận không có request ra ngoài khi thiếu grant.
**Rollback:** revert commit; `alembic downgrade` 0005 (bảng mới, không đụng dữ liệu cũ). Hành vi auto-commit chương lỗi **không** được khôi phục bằng cờ cấu hình.

Chi phí tiền cho P1: 0 USD (dùng mock).

Ghi chú tương thích: test hiện tại `test_writing_engine.py` đang khẳng định chương gắn cờ được commit; test đó phải đổi theo quyết định OD-01.

## 4. P2 — Traceability

1. Tách `gateway/` từ `llm/`: `GenerationProvider`, request có segment `INSTRUCTION`/`UNTRUSTED_DATA`, `finish_reason`, usage cache hit/miss, `model_returned` (`08-model-gateway-and-decision-interface.md`).
2. `model_invocations`, `artifacts`, `budget_accounts`, `llm_slots`; ngừng ghi `llm_usage` sau backfill.
3. Prompt chuyển ra `prompts/` có version; `harness_releases`, `release_channels`; mọi run gắn `release_id`.
4. `workflow_runs`/`workflow_steps` thay `writing_runs`; checkpoint theo từng lời gọi để resume không trả tiền lại.
5. Test import-linter; bỏ Redis nếu OD-07 đồng ý.

**Exit:** từ một chương bất kỳ truy ngược được release, prompt, context, request/response; kill worker giữa chương rồi khởi động lại: số lời gọi lặp ≤ 1; số container không tăng.

## 5. P3 — Canon và knowledge

1. `canon_branches`, `canon_commits`, `assertions`, `evidence_refs`, `entities`, `events`, `knowledge_states`, `threads`, `canon_conflicts`, `source_passages` (`04-domain-and-data-model.md`, `06-narrative-memory-and-canon.md`).
2. `CommitService` là đường ghi canon duy nhất; Extractor tách khỏi reviewer; quote phải khớp nguyên văn.
3. Context pack theo tầng, thay cửa sổ "120 fact mới nhất".
4. Backfill: `canon_facts` → `assertions` đánh dấu thiếu evidence, để bạn duyệt; giữ bảng cũ chỉ-đọc một release.

**Exit:** truy vấn một sự thật trả về evidence; bộ test canary không rò thông tin sau boundary; bất biến pinned còn nguyên sau 200 chương tổng hợp; số đếm backfill khớp.
**Rollback:** restore backup trước migration; bảng cũ chưa bị xoá.

## 6. P4 — Hai chế độ viết

1. Original: intake → concept alternatives → story bible → plot architecture → scene plan → draft (`05-two-writing-modes.md`).
2. Continuation: rights → ingestion/edition → phân tích nhiều pass → boundary snapshot → 2–4 hướng đi → bạn chọn → branch.
3. UI duyệt: diff, findings, accept/reject/request changes, sửa tri thức trích xuất, xem evidence (OD-08).

**Exit:** cả hai chế độ tạo được artifact duyệt được, truy vết được; test chéo nhánh không nhiễm canon; continuation không có grant bị chặn ở mọi điểm enforcement.

## 7. P5 — Chất lượng và baseline

Bộ benchmark (DEV 30 / VALIDATION 40 / HOLDOUT 30 + 12 case continuity cài lỗi, chỉ dùng văn bản có quyền), validator tất định, AI judge mù hai chiều, công cụ human study, hiệu chỉnh judge với nhãn của bạn (`11-evaluation-and-human-benchmark.md`).

**Exit:** baseline của release `stable` được đo và chạy lại được; độ đồng thuận judge–người được báo cáo; chi phí/chương đo từ ledger thay cho ước lượng ở `14-observability-cost-and-operations.md`.

Lưu ý khối lượng: soạn benchmark là công việc viết tay, thường lâu hơn phần code. Nếu thiếu thời gian, giảm còn DEV 15 / VALIDATION 20 / HOLDOUT 15 và **không** tuyên bố gì về chất lượng.

## 8. P6 — Evolution chỉ-cấu-hình

Taxonomy và findings → phân cụm bằng SQL → hypothesis → candidate là patch khai báo → `exp-worker` với role/DB riêng → gate G0–G7 → channel canary/stable → rollback (`09-evolution-engine.md`, `10-experiment-versioning-and-promotion.md`).

**Exit:** test chứng minh candidate không ghi được DB production, không đọc được holdout, không đổi được evaluator; một vòng đầy đủ promote hoặc reject, và một lần rollback diễn tập.

Điều kiện để P6 đáng làm: đã có ≥ 50 chương thật có findings và ngân sách thí nghiệm (OD-04). Nếu chưa, so sánh A/B thủ công bằng công cụ P5 là đủ.

## 9. P7 — Nâng cao (chỉ khi có số đo chỉ ra nhu cầu)

| Hạng mục | Điều kiện mở |
|---|---|
| Jev shadow | ≥ 200 case đã gán nhãn cho một task định tuyến/triage; OD-06 |
| Embedding/vector retrieval | `RETRIEVAL_FAILURE` chiếm phần đáng kể findings |
| Thí nghiệm topology agent | Findings cho thấy lỗi do thứ tự/vai trò, không do prompt |
| Đề xuất thay đổi code (Level 4) | Có sandbox worktree không mạng, không secret; bạn review mọi patch |
| Tách service | Có số đo cho thấy monolith không đáp ứng |

## 10. Ánh xạ acceptance criteria của PACK

| Tiêu chí (PACK docs/16) | Phase |
|---|---|
| Hai chế độ rõ ràng, có test | P4 |
| Rights status chặn derivative generation | P1 |
| Source canon và continuation canon không tự trộn | P3 |
| Knowledge và timeline theo boundary | P3 |
| Draft bị reject không đổi canon | P1 |
| Provider adapter thay được | P2 |
| Tắt Jev không đổi domain logic | P2 (port), P7 (adapter) |
| Mọi run ghi manifest và provenance | P2 |
| Candidate không ghi production/benchmark | P6 |
| Promotion rollback được | P6 |
| Có đánh giá người đọc trước mọi tuyên bố chất lượng | P5 |
| Backup/restore được test trước production | P0, lặp lại hằng tháng |

## Mở/Chưa xác minh

- Thời lượng chưa được kiểm chứng bằng dữ liệu tốc độ làm việc của bạn.
- Integration test của app chưa được chạy trong đợt khảo sát này (Docker daemon không chạy).
