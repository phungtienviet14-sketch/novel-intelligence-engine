# Kế hoạch code P1: sửa lỗi an toàn

Đã được chủ dự án duyệt ngày 2026-12-10. Bối cảnh và phân tích lỗi D1–D10: [`../design/01-discovery-report.md`](../design/01-discovery-report.md). Roadmap đầy đủ P0–P7: [`../design/15-implementation-roadmap.md`](../design/15-implementation-roadmap.md).

## Phạm vi

Vá D1–D9 và phần log của D10 trên cấu trúc hiện tại. Không refactor module. Chỉ dùng provider mock (chi phí model 0 USD). Code làm trên nhánh `p1-safety`, mở PR vào `main`.

## Quy ước làm theo

| Loại | Mẫu trong code |
|---|---|
| Migration | `migrations/versions/000N_ten.py` |
| Lỗi | `NieError` có `code`, `http_status` (`packages/nie_core/errors.py:8-35`) |
| Ghi dữ liệu | `pg_insert ... on_conflict` (`writing/store.py:217-224`); `IntegrityError` thành `ConflictError` (`services/writing.py:174-180`) |
| Log | `logger.warning(..., extra={})`, `redact()` (`writing/runner.py`) |
| Test | database scratch tên `*_test`, truncate sau mỗi test (`tests/conftest.py`) |

## Các bước (mỗi bước một commit, viết test trước)

| Bước | Việc | File chính | Kiểm chứng |
|---|---|---|---|
| 0 | Cảnh báo trong README; Docker; mốc test; backup | không sửa code | Ghi số test đạt/trượt |
| 1 | Migration `0005` và model: quyền, ngân sách, ledger, cột mới | `db/models/`, migration | upgrade và downgrade trên database scratch |
| 2 | D1: cổng quyền, CLI ghi/thu hồi grant, consent khi tạo project | `llm/budget.py`, `llm/openai_compat.py`, `services/writing.py`, CLI | không grant thì 0 request; thu hồi giữa hai lần thử thì dừng |
| 3 | D2, D3: chương lỗi không vào canon; judge hỏng thì chặn | `writing/engine.py`, `runner.py`, `store.py`, router | `chapters`, `canon_*` không đổi; không tạo được run thứ hai |
| 4 | D4, D7: heartbeat đúng run, `lease_epoch` | `nie_worker/main.py`, `runner.py` | worker cũ ghi muộn bị từ chối |
| 5 | D6: đặt trước ngân sách nguyên tử | `llm/budget.py` | hai luồng song song không vượt trần |
| 6 | D8: chương EPUB theo quyển và vị trí | `source/epub.py`, `importer.py`, `study.py`, `store.py` | EPUB giả 2 quyển giữ đủ chương |
| 7 | D9, D10: tách dry run, `hide_parameters`, sửa tài liệu | `services/writing.py`, `db/session.py` | mock trên project thật bị từ chối |

Lệnh kiểm tra: `uv run ruff check .`, `uv run mypy`, `uv run pytest`.

## Lưu ý từ việc đọc code

1. Runner thử lại mọi `Exception` (`writing/runner.py`), nên "giữ chương" phải là tín hiệu riêng.
2. Bản nháp cảnh chỉ bị xoá khi commit (`writing/store.py`): thao tác viết lại phải xoá nó.
3. Judge hỏng không đưa vào vòng sửa văn, chỉ chạy lại review.
4. Retry nằm trong client (`llm/openai_compat.py`): kiểm tra quyền phải chạy trước mỗi lần thử.
5. Loại chương gắn cờ cũ: ngoài fact, phải mở lại thread chương đó đã đóng.
6. Hai test trong `tests/integration/test_writing_engine.py` đang khẳng định hành vi lỗi và phải đổi.

## Khác với thiết kế

P1 đặt trước ngân sách bằng `UPDATE` có điều kiện trong Python. Hàm `SECURITY DEFINER` và role database mô tả ở `docs/design/04` chuyển sang P2, vì app hiện vẫn là chủ database.

## Rủi ro

| Mức | Rủi ro | Xử lý |
|---|---|---|
| Cao | Đổi khoá chính `source_chapters` | backup trước; thử trên database scratch |
| Cao | Mặc định cấm chặn cả truyện của chính chủ dự án | CLI grant ra cùng bước 2 |
| Trung bình | Integration test chưa từng chạy trên máy này | bước 0; lỗi có sẵn được báo trước khi sửa |
| Trung bình | Run tự động dừng chờ duyệt nhiều hơn | chủ ý (OD-01) |
