# 00 — Tóm tắt điều hành

**Đề xuất:** tiến hoá ứng dụng NIE đã có thành một modular monolith trên PostgreSQL, với một lõi canon chung cho hai chế độ viết và một Evolution Engine chỉ đổi cấu hình. Việc đầu tiên không phải xây tính năng mới mà là **bịt các lỗi an toàn đang tồn tại** (P1). Chưa có code production mới nào được viết trong đợt này.

## 1. Hiện trạng

Không phải làm từ đầu: đã có ứng dụng FastAPI + PostgreSQL + worker, viết truyện bằng DeepSeek, 125 unit test đạt (integration test chưa chạy). Trước đợt này nó chưa có commit nào; nay đã được commit và đẩy lên repo private.

Những lỗi phải sửa trước khi dùng tiếp (chi tiết và bằng chứng: `01-discovery-report.md`):

| Phạm vi | Lỗi |
|---|---|
| Quyền và dữ liệu | Không có cổng quyền: import một cuốn sách rồi chạy là nội dung được gửi tới model bên ngoài, dù README ghi là phải opt-in |
| Canon | Chương không đạt vẫn được ghi vào canon; judge trả dữ liệu hỏng thì được coi là đạt; canon là câu tự do, không có evidence |
| Độ bền | Run có thể kẹt `RUNNING` mãi; ngân sách kiểm trước ghi sau; không fencing giữa các worker |
| Nhập liệu | EPUB đánh số lại theo quyển bị mất chương; dry run mock ghi rác vào project thật |

**Cuốn sách đang có trên máy** được coi là chưa rõ quyền: không viết tiếp cho tới khi bạn ghi rights grant.

## 2. Kiến trúc đề xuất

```mermaid
flowchart TB
  UI["Web UI và CLI"] --> API["API: application services"]
  API --> DB[("PostgreSQL: nie")]
  W["Worker"] --> DB
  W --> CORE["writing, canon, retrieval, evaluation"]
  CORE --> GW["Model Gateway: rights, ngân sách, ledger"]
  GW --> LLM["Provider bên ngoài"]
  EXP["exp-worker (P6)"] --> DBE[("nie_exp")]
  EXP --> GW
```

| Chủ đề | Quyết định | Tài liệu |
|---|---|---|
| Cách tiến hoá | Sửa và mở rộng app hiện có; không viết lại, không fork repo ngoài | ADR-013, `02` |
| Hai chế độ viết | Một lõi, hai strategy; canon theo nhánh với commit chỉ-thêm | `05`, `06`, ADR-014 |
| Canon | Chỉ `CommitService` được ghi; trích xuất phải khớp nguyên văn; draft còn BLOCKER không vào canon | ADR-015, ADR-021 |
| Duyệt | Truyện mới: tự duyệt khi qua gate; viết tiếp: người duyệt | OD-01 |
| Quyền | Rights grant, mặc định cấm, một cổng egress duy nhất | `13`, ADR-016 |
| Workflow | Hàng đợi trên PostgreSQL có fencing; bỏ Redis | `12`, ADR-017 |
| Model | Port trung lập; Jev tuỳ chọn, hoãn tới P7 | `08`, ADR-020 |
| Evolution | Patch khai báo lên release bất biến; database và role riêng; gate và rollback | `09`, `10` |
| Đánh giá | Validator, AI judge mù, người đọc; không tuyên bố chất lượng nếu thiếu mẫu | `11` |

Đã loại: microservices, Temporal/Celery/LangGraph, graph hoặc vector database, agent tự sửa code production.

## 3. Đánh đổi và chi phí

- **An toàn đổi lấy tự động:** fail-closed khiến run có thể dừng chờ bạn.
- **Cách ly đổi lấy phức tạp:** ba database cùng schema cho production, thí nghiệm, holdout.
- **Công sức:** P0–P6 khoảng 20,5–24,5 tuần cho một người; P1–P2 (3–4 tuần) đã bịt các rủi ro lớn và cho truy vết. P6 có thể bỏ nếu chưa đủ dữ liệu.
- **Tiền** (ước lượng từ bảng giá, chưa đo): khoảng 0,08–0,09 USD/chương giờ thấp điểm; một thí nghiệm ghép cặp khoảng 5–10 USD, nên cần ngân sách thí nghiệm riêng (đề xuất 20 USD/tháng).
- **Thống kê:** chứng minh một cải thiện ở mức 60% cần khoảng 194 phán đoán độc lập. Một mình bạn đánh giá chỉ đủ để chặn thụt lùi rõ rệt.

## 4. Lộ trình

| Phase | Kết quả |
|---|---|
| P0 | Backup, restore drill, integration test (commit và remote đã xong) |
| **P1** | **Sửa lỗi an toàn: rights gate, không commit chương lỗi, fencing, ngân sách nguyên tử, EPUB, dry run** |
| P2 | Gateway, ledger, prompt có version, release manifest |
| P3a–c | Đường commit, rồi tri thức và evidence, rồi context pack |
| P4 | Hai chế độ viết và màn duyệt |
| P5 | Benchmark, evaluator, baseline |
| P6–P7 | Evolution chỉ cấu hình; nâng cao khi có số đo |

**Bước nhỏ nhất và an toàn tiếp theo:** phần còn lại của P0 rồi P1, toàn bộ dùng provider mock, chi phí model 0 USD.

## 5. Quyết định cần bạn

OD-01…OD-13 đã được chấp nhận theo khuyến nghị. Còn năm việc chỉ bạn làm được hoặc phải xác nhận khi tới lượt: quyền đối với từng cuốn sách; đồng ý gửi dữ liệu của từng project tới provider; chi tiền thật; thêm provider mới; cho phép bắt đầu viết code.

## 6. Mức độ tin được của bản thiết kế

Đã qua một vòng phản biện đối kháng (78 phát hiện, 5 BLOCKER) và đã sửa. Chưa có vòng phản biện thứ hai trên bản sửa; chưa DDL, SQL hay sơ đồ nào được chạy hoặc render. Xem `17-architecture-review.md`.

## Mở/Chưa xác minh

Điều khoản lưu và huấn luyện của DeepSeek cho nội dung API; chi phí, RAM và thời lượng thực tế; chất lượng trích xuất tri thức tiếng Việt.
