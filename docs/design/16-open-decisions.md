# 16 — Quyết định mở cần chủ dự án duyệt

Mỗi mục có các phương án, khuyến nghị và hệ quả. Cột "Cần trước" là phase không thể bắt đầu nếu chưa quyết.

> **Trạng thái 2026-12-10:** chủ dự án đã nói trong chat ngày 2026-12-10: làm theo khuyến nghị cho mọi câu hỏi, chỉ hỏi lại khi thực sự quan trọng. OD-01…OD-13 vì vậy được coi là **đã chấp nhận theo khuyến nghị**, và thiết kế trong `design/` áp dụng nguyên trạng. Uỷ quyền này **không** thay cho các việc chỉ chủ dự án làm được hoặc phải xác nhận riêng khi tới lượt:
> - ghi một rights grant cho một cuốn sách cụ thể (OD-02): quyền đối với tác phẩm là sự thật về pháp lý, không phải lựa chọn thiết kế, nên mặc định vẫn là `UNKNOWN`;
> - gửi draft và brief chưa xuất bản tới một provider (OD-03): cần một hành động đồng ý tường minh **theo từng project**, không suy ra từ uỷ quyền chung;
> - nạp tiền hoặc nâng trần chi tiêu thật (OD-04): 20 USD/tháng là giá trị thiết kế, chưa được chi;
> - bắt đầu gửi dữ liệu tới một provider mới (OD-05, OD-06);
> - triển khai code (P0 trở đi), chỉ bắt đầu khi chủ dự án yêu cầu.
>
> Chấp nhận một OD không đổi trạng thái ADR: ADR 013–021 vẫn **Proposed** cho tới khi chủ dự án duyệt việc triển khai.

| ID | Câu hỏi | Khuyến nghị | Cần trước |
|---|---|---|---|
| OD-01 | Chính sách duyệt canon mặc định | Original: `AUTO_GATED` fail-closed; Continuation: `HUMAN` | P1 |
| OD-02 | Quyền đối với cuốn sách đang có trên máy | `UNKNOWN` cho tới khi bạn ghi grant | P1 |
| OD-03 | Provider nào được nhận loại dữ liệu nào | Xem ma trận dưới; draft/brief cần consent theo từng project | P1 |
| OD-04 | Ngân sách thí nghiệm và đánh giá | 20 USD/tháng, tách khỏi sản xuất | P5 |
| OD-05 | Họ model thứ hai cho judge | Có, khi ngân sách cho phép | P5 |
| OD-06 | Dùng Jev không, khi nào | Hoãn tới P7, chỉ shadow | P7 |
| OD-07 | Bỏ Redis | Bỏ | P2 |
| OD-08 | Cách làm UI | Mở rộng trang tĩnh tới P4; React + Vite cho màn duyệt khi thực sự cần (hoãn được) | P4 |
| OD-09 | Embedding/vector | Hoãn | P7 |
| OD-10 | Nơi để tài liệu thiết kế | Copy vào `docs/design/` của app repo, ADR từ 013 | P0 |
| OD-11 | Phạm vi thể loại/ngôn ngữ đầu tiên cho benchmark | Profile tiên hiệp tiếng Việt trước, mọi thứ cấu hình theo profile | P3 |
| OD-12 | Hội đồng người đọc | Bạn + ≥ 8 tình nguyện trước mọi tuyên bố chất lượng | P5 |
| OD-13 | Tự động promote thay đổi Level 1 | Tắt | P6 |

## OD-01 — Chính sách duyệt canon

Xung đột: ứng dụng hiện tại tự viết hoàn toàn (APP ADR-011, ADR-012: không chờ người), PACK yêu cầu duyệt trước khi vào canon (docs/03, docs/11).

| Phương án | Hệ quả |
|---|---|
| A. `HUMAN` cho cả hai | An toàn nhất; mất khả năng viết liên tục không người |
| **B. Theo chế độ (khuyến nghị)** | Giữ trải nghiệm tự động cho truyện mới; viết tiếp tác phẩm có sẵn luôn có người duyệt |
| C. `AUTO_GATED` cho cả hai | Nhanh nhất; lỗi diễn giải nguyên tác có thể tích luỹ mà không ai thấy |

Ở cả ba phương án: draft còn finding `BLOCKER` không vào canon, và `AUTO_GATED` chỉ tự commit khi có phê duyệt đứng đã ghi nhận (chưa có thì draft sang `HUMAN_REVIEW`). Đây là điểm **khác hành vi hiện tại** và không có tuỳ chọn tắt. Hệ quả của B: run tự động có thể dừng ở `WAITING_FOR_INPUT` giữa chừng.

## OD-02 — Cuốn sách đã có trên máy

Sự thật: có một file EPUB nằm cạnh design pack, và `data/originals` của app có một file cùng kích thước 44.735.954 byte (không mở nội dung của cả hai). Không có bản ghi quyền nào, vì app chưa có khái niệm đó.

| Phương án | Hệ quả |
|---|---|
| **A. `UNKNOWN` (khuyến nghị)** | Không gửi ra ngoài, không phân tích bằng model ngoài, không viết tiếp |
| B. Bạn ghi grant với căn cứ cụ thể (sở hữu, giấy phép, cho phép bằng văn bản) | Mở các thao tác ghi trong grant. Việc bạn có file không phải là quyền |
| C. `RESEARCH_ONLY` nếu bạn xác nhận chỉ nghiên cứu | Phân tích được theo chính sách; vẫn không viết tiếp; gửi ra provider vẫn cần `EXTERNAL_PROCESSING` |

Tài liệu này không đưa ra tư vấn pháp lý; nếu định viết tiếp, hãy tự kiểm tra quyền.

## OD-03 — Dữ liệu và provider

| Loại dữ liệu | DeepSeek | Jev | Ghi chú |
|---|---|---|---|
| `PUBLIC`, `OWNER_PRIVATE` | cho phép | cho phép nếu bật | |
| `UNPUBLISHED_DRAFT` | **chỉ sau consent của từng project** (khuyến nghị: đồng ý, vì không có thì không viết được) | mặc định không | gồm cả brief của bạn; chưa consent thì `DENY` |
| `LICENSED_SOURCE` | chỉ khi grant nêu tên provider | như trái | |
| `UNVERIFIED_SOURCE`, `READER_PII`, `SECRET` | không | không | không có ngoại lệ |

Cách đồng ý: khi tạo project (cả hai chế độ), màn hoặc cờ consent hiển thị provider, vùng xử lý và loại nội dung, rồi mới ghi grant cho nội dung project nêu tên provider đó. Project đã có từ trước cũng phải ghi grant này trước lệnh gọi ngoài kế tiếp. Grant cho nội dung project không mở khóa sách import.

Cần biết trước khi quyết: DeepSeek xử lý và lưu dữ liệu tại Trung Quốc; thời hạn lưu và việc dùng nội dung API để huấn luyện **chưa xác minh được**. Jev đặt tại Mỹ, không có thời hạn lưu cố định. Nguồn: `08-model-gateway-and-decision-interface.md`, `13-security-rights-and-data-flow.md`.

## OD-04 — Ngân sách thí nghiệm

| Phương án | Hệ quả |
|---|---|
| A. Chung trần 5 USD | Một thí nghiệm ghép cặp 40 case (ước lượng 5–10 USD) đã chạm hoặc vượt trần; Evolution không chạy được |
| **B. 20 USD/tháng, tài khoản riêng (khuyến nghị)** | Khoảng 2–4 thí nghiệm/tháng; sản xuất không bị thí nghiệm ăn mất |
| C. Không thí nghiệm tự động | Dừng ở P5, so sánh thủ công |

Các con số là ước lượng từ bảng giá, chưa đo.

## OD-05 — Judge thứ hai

Một họ model vừa viết vừa chấm dễ thiên vị văn giống mình. Phương án: (A) chỉ DeepSeek, kết quả AI judge ghi rõ "cùng họ"; **(B) thêm một provider khác chỉ cho judge/holdout** (tốn thêm tiền và một luồng dữ liệu phải công bố); (C) model local nhỏ (khó đủ tốt để đánh giá văn trên máy 16 GB không GPU [ASSUMPTION]).

## OD-06 — Jev

(A) Không dùng; **(B) hoãn, thử shadow ở P7 trên bài toán triage (khuyến nghị)**; (C) tích hợp sớm. Jev rẻ nhưng mới (early access từ 09/2026), không có danh sách ngôn ngữ chính thức, và nhà cung cấp tự ghi nhận yếu ở suy luận ngày tháng, phủ định, nhiều bước và prompt injection. Port `DecisionProvider` có sẵn từ P2 nên hoãn không tốn gì.

## OD-07 — Redis

Redis hiện chỉ được dùng trong health check [VERIFIED: `packages/nie_core/health.py`]; semaphore dự kiến chưa tồn tại. **Bỏ** giảm một container và một thứ phải giám sát (giới hạn đồng thời dùng semaphore trong process, bảng `llm_slots` chỉ khi `exp-worker` chạy); giữ lại chỉ có lợi nếu sau này cần pub/sub hay cache lớn.

## OD-08 — UI

(A) Chỉ trang tĩnh; **(B) trang tĩnh tới P4, React + Vite khi màn duyệt thực sự cần (khuyến nghị)**; (C) React ngay từ P1. B tránh làm UI hai lần khi mô hình dữ liệu còn đổi.

## OD-09 — Embedding

**Hoãn.** Full-text + trigram + truy vấn theo entity đủ cho khởi đầu; mở lại khi `RETRIEVAL_FAILURE` có số liệu. Nếu mở: gửi passage ra embedding provider cũng phải qua rights gate.

## OD-10 — Nơi để tài liệu

(A) Giữ riêng trong thư mục design pack; **(B) copy vào `docs/design/` của app repo (khuyến nghị)** để tài liệu đi cùng code. Không giải nén PACK đè lên repo vì README và số ADR sẽ đụng nhau.

## OD-11 — Thể loại và ngôn ngữ

Code hiện hard-code tiên hiệp tiếng Việt, trái với yêu cầu không hard-code thể loại. **Chuyển thành `genre_profile`** (profile đầu tiên có id `xianxia_vi`), benchmark đầu tiên vẫn chỉ phủ một profile để đủ mẫu; thêm profile thứ hai trước khi tuyên bố hệ thống tổng quát.

## OD-12 — Người đọc

Không có người đọc thì không có tuyên bố về chất lượng văn (PACK ADR-005). Phát hiện một chênh lệch thật ở mức 65% cần khoảng 85 phán đoán độc lập, ở mức 60% cần khoảng 194. Chỉ một mình bạn đánh giá thì chỉ dùng được để chặn thụt lùi rõ rệt.

## OD-13 — Auto-promote Level 1

**Tắt.** Chỉ cân nhắc bật sau khi có ít nhất 3 lần promote thủ công không phải rollback.

## Mở/Chưa xác minh

- Điều khoản dữ liệu của DeepSeek cho nội dung API (thời hạn lưu, huấn luyện).
- Chi phí thực mỗi chương và mỗi thí nghiệm (đo bằng ledger từ P2).
