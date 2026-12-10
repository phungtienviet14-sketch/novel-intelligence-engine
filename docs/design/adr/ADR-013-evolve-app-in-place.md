# ADR-013: Tiến hoá APP tại chỗ theo modular monolith

NIE phát triển tiếp trên repository đã có ở `Documents\novel-intelligence-engine`; không viết lại, không tạo app thứ hai, không fork upstream.
PACK được nhận làm yêu cầu; chỗ APP ADR-011 và ADR-012 trái PACK thì bị thay thế một phần.
Biên module được cưỡng chế bằng test import, không bằng quy ước.

**Status:** Proposed
**Date:** 2026-12-10

## Bối cảnh

- APP có khoảng 4,7-4,9 nghìn dòng Python, 125 unit test pass, 4 migration, một pipeline viết chạy được; lúc khảo sát chưa có commit và remote (`../01-discovery-report.md` mục 4), đến 2026-12-10 đã có commit và remote private.
- Có 10 lỗi nghiêm trọng D1-D10, tất cả sửa được cục bộ.
- PACK viết như thể chưa có code; `PACK\CLAUDE.md` yêu cầu không tạo app cạnh tranh.
- Một người phát triển, máy 16 GB, không GPU.

## Phương án đã xét

| Phương án | Kết quả |
|---|---|
| A. Tiến hoá tại chỗ, tách module dần | **Chọn** |
| B. Viết lại theo PACK | Loại: mất phần chạy được và test, không lỗi nào đòi viết lại |
| C. App mới song song, chuyển dữ liệu sau | Loại: hai nguồn canon, gấp đôi vận hành |
| D. Fork upstream | Loại: không repo nào đạt (`../02-repository-and-technology-decisions.md` mục 3) |
| E. Microservices từ đầu | Loại: không có nhu cầu scale hay cô lập đo được |

## Quyết định

1. Một repository, một package domain `nie_core`, các process `api`, `worker` từ một image; `exp-worker` và lệnh `eval` là biến thể cấu hình của cùng image.
2. Module đích: `platform`, `policy`, `gateway`, `decisions`; domain `projects`, `sources`, `knowledge`, `canon`, `retrieval`; `writing`, `agents`, `evaluation`, `workflow`, `releases`, `evolution`. Tầng dưới cần gọi tầng trên thì khai báo port, `application` hoặc `worker` tiêm hiện thực. Chi tiết: `../03-c4-architecture.md`.
3. Di chuyển module kiểu strangler: mỗi phase chuyển một khu vực, giữ test xanh, không đổi tên hàng loạt trong một commit.
4. P0 trước mọi thay đổi code: commit và push lên remote private (đã làm 2026-12-10), backup kèm restore drill và chạy integration test (chưa làm).

## Bất biến

1. Không module nào import `evolution`.
2. Chỉ adapter trong `gateway` và `decisions` gọi vendor model.
3. Chỉ `canon.CommitService` ghi bảng canon.
4. Module domain không import FastAPI; UI/API chỉ gọi application service.
5. Mọi truy vấn trên bảng theo dự án lọc `project_id`.

## Hệ quả

- Tích cực: giữ queue, commit nguyên tử, so cặp ẩn danh, EPUB reader; giao được sửa an toàn sớm (P1).
- Tiêu cực: mang nợ tên bảng; một thời gian tồn tại cả đường cũ và đường mới; backfill phải có kế hoạch (`../04-domain-and-data-model.md`).
- APP ADR-001 vẫn đúng và được bổ sung bằng cưỡng chế import-linter.

## Test

- Import-linter contract cho bất biến 1-4 chạy trong CI/`dev.ps1 lint`.
- Test kiến trúc: grep AST không có tên bảng canon trong câu ghi ngoài module `canon`.

## Điều kiện xem lại

Một module cần scale hoặc cô lập độc lập đo được; Phase 7 cho chạy code candidate (cần cô lập mạnh hơn); hoặc schema cũ buộc dual-write kéo dài quá một phase.

## Thay thế

Không thay trọn ADR nào. Nhận PACK ADR-006; thay thế một phần APP ADR-011 và ADR-012 (cụ thể ở ADR-014, ADR-015).

## Mở/Chưa xác minh

- OD-10: thiết kế được copy vào `APP\docs\design`, ADR đánh số từ 013 (khuyến nghị).
- Chưa chạy integration test của APP; baseline P0 phải chạy và ghi kết quả trước khi sửa.
