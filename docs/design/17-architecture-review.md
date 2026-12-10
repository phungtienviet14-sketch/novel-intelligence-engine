# 17 — Phản biện kiến trúc (Phase C)

Tài liệu này ghi kết quả phản biện đối kháng bản thiết kế, trả lời đủ checklist của PACK (`docs/17`), và nói rõ phần nào đã sửa, phần nào còn rủi ro. Kết luận ngắn: **thiết kế đủ để bắt đầu P1**; các phase từ P2 trở đi cần chạy thử DDL và migration trên database scratch trước khi tin.

## 1. Cách làm và giới hạn

- Bốn reviewer độc lập, chỉ đọc, mỗi người một góc: đối chiếu đề bài; nhất quán giữa các tài liệu; khả thi dữ liệu và migration; phá các cam kết an toàn và đánh giá.
- Bốn người sửa, mỗi người một nhóm file, theo cùng một bộ quyết định cho các điểm liên quan nhiều tài liệu.
- Sau sửa, kiểm tra lại bằng tìm kiếm tên cũ, đọc lại đường commit canon, parse JSON Schema, đếm code fence và link nội bộ (mục 9).
- **Giới hạn:** bản đã sửa **chưa được một reviewer độc lập đọc lại toàn bộ**. Không DDL, SQL, Mermaid hay script nào được thực thi hoặc render. Verdict "sau sửa" bên dưới là đánh giá trên văn bản thiết kế, không phải trên hệ thống chạy được.

## 2. Tổng hợp phát hiện

| Góc phản biện | BLOCKER | HIGH | MEDIUM | LOW |
|---|---|---|---|---|
| Đối chiếu đề bài (C) | 1 | 8 | 6 | 3 |
| Nhất quán (N) | 1 | 11 | 11 | 2 |
| Khả thi (F) | 2 | 8 | 6 | 3 |
| An toàn và đánh giá (S) | 1 | 8 | 5 | 2 |
| **Tổng 78** | **5** | **35** | **28** | **10** |

Nhiều phát hiện trùng gốc giữa các góc. Năm BLOCKER thuộc bốn vấn đề.

## 3. Blocker nghiêm trọng (đã sửa trong tài liệu)

| Id | Vấn đề | Kịch bản hỏng | Cách sửa |
|---|---|---|---|
| C01, N01 | Nhánh `AUTO_GATED` không commit được draft đã qua người duyệt | Chủ dự án bỏ qua một BLOCKER sai rồi duyệt; commit vẫn từ chối, nhánh kẹt | Đường commit chọn theo **trạng thái draft**; commit từ `HUMAN_REVIEW` ghi `HUMAN` kèm người duyệt (`06` mục 5, ADR-015) |
| F01 | Migration `0006` tham chiếu bảng chỉ tạo ở `0007`, và khoá "một run hoạt động" biến mất ở P2 | `alembic upgrade` lỗi; bỏ FK thì bấm đúp tạo hai run cùng viết, trả tiền hai lần | Tạo `canon_branches` tối thiểu ngay ở `0006` (`04` mục 8) |
| F02 | Assertion `PROPOSED` ghi trước commit không trỏ được tới thực thể mới | Hoặc lỗi FK, hoặc nhân vật của draft bị reject rò vào context | Toàn bộ delta nằm trong artifact tới lúc commit (`06`, `12`) |
| S01 | Cổng egress không hoạt động cho lệnh gọi experiment/eval | Trial đầu tiên bị từ chối quyền, hoặc người sửa nới grant tuỳ tiện và phá cách ly | Project synthetic có rights grant thật cho mỗi dataset; grant đầy đủ trong `09` |

## 4. Checklist của PACK

"Ban đầu" là verdict của reviewer trên bản chưa sửa. "Sau sửa" là đánh giá hiện tại trên văn bản.

### 4.1 Product boundaries

| Câu hỏi | Ban đầu | Sau sửa | Bằng chứng | Khắc phục còn lại |
|---|---|---|---|---|
| Đúng hai chế độ viết hướng người dùng? | PASS | PASS | `05` mục 1; ADR-014 | — |
| Evolution là nội bộ và tách khỏi viết? | PASS | PASS | ADR-019; `03` (entrypoint riêng) | Kiểm bằng import-linter ở P2 |
| Hai chế độ dùng chung hạ tầng mà không chung canon sai chỗ? | RISK | PASS | `04`, `06`: tên thực thể chỉ còn là alias theo nhánh và vị trí lộ | Test canary ở P3 |

### 4.2 Narrative integrity

| Câu hỏi | Ban đầu | Sau sửa | Bằng chứng | Khắc phục còn lại |
|---|---|---|---|---|
| Mọi claim nguồn quan trọng truy được evidence? | PASS | PASS | ADR-021; `06` mục 3, nay cả events, knowledge, thread | Fact legacy được miễn tới khi phân tích lại |
| Tách event time, knowledge time, record time, thứ tự kể? | PASS | PASS | `04`, `06` | — |
| Ngăn rò thông tin chương tương lai? | RISK | **RISK** | `06` mục 6, bộ canary | Không chặn được kiến thức model đã học khi huấn luyện; phải nói rõ trong báo cáo continuation |
| Draft hoặc nội dung bị reject không vào canon? | PASS | PASS | `06` mục 4–5; một `CommitService` | Test CAN-1…CAN-9 |
| Edition và bản dịch tách riêng? | RISK | PASS | `project_sources`, `passage_alignments` (`04`) | Alignment làm thủ công ở P4 |
| Mâu thuẫn được để ngỏ, không ép giải? | PASS | PASS | `06` mục 8; `canon_conflicts` | — |

### 4.3 Model architecture

| Câu hỏi | Ban đầu | Sau sửa | Bằng chứng | Khắc phục còn lại |
|---|---|---|---|---|
| Thay provider không đổi domain? | PASS | PASS | `08`; hợp đồng import-linter | — |
| Generation, embedding, rerank, decision là interface riêng? | PASS | PASS | `08` mục 3 | Embedding, rerank chỉ khai báo |
| Jev tuỳ chọn, cách ly sau contract trung lập? | PASS | PASS | `08` mục 13; ADR-020 | — |
| Phân biệt hợp lệ schema, confidence, sự thật? | PASS | PASS | `08` mục 10 | — |
| Ưu tiên kiểm tra tất định khi phù hợp? | PASS | PASS | `11` mục 2; ADR-021 | — |

### 4.4 Evolution safety

| Câu hỏi | Ban đầu | Sau sửa | Bằng chứng | Khắc phục còn lại |
|---|---|---|---|---|
| Production cách ly khỏi candidate? | RISK | **RISK** | Ba database, năm role (`04` mục 4.10, `09`) | Cùng một máy và một server PostgreSQL: cách ly logic, không phải vật lý |
| Candidate không truy cập được secret, dữ liệu production, holdout? | RISK | **RISK** | Chỉ đổi cấu hình; không `CONNECT` vào `nie` | Grant SQL chưa từng chạy; test role ở G0 |
| Candidate không đổi được evaluator hay benchmark của chính nó? | RISK | PASS | Trial chỉ được chấm bằng suite; reviewer/extractor ngoài allowlist | Test âm tính ở P6 |
| Manifest candidate bất biến? | PASS | PASS | ADR-018, ADR-019 | Golden-hash test |
| Gate đo được, rollback thực hiện được? | RISK | **RISK** | `10` mục gate; cột canary; `promotions` ở `nie` | Diễn tập rollback ở P6 |
| Thay đổi rủi ro cao cần phê duyệt? | PASS | PASS | `10` change level, G7 | — |

### 4.5 Evaluation integrity

| Câu hỏi | Ban đầu | Sau sửa | Bằng chứng | Khắc phục còn lại |
|---|---|---|---|---|
| Có benchmark đóng băng và holdout ẩn? | PASS | PASS | `10` mục 8; `04` | **Corpus chưa được soạn** |
| Người đọc bị làm mù về candidate? | PASS | PASS | `11` giao thức pairwise mù | — |
| Đo bias và drift của evaluator? | PASS | PASS | `11` hiệu chỉnh judge; `10` drift | — |
| Metric đa chiều? | PASS | PASS | `11` | — |
| Báo cáo cỡ mẫu và độ bất định? | PASS | PASS | `11`, `10` cluster bootstrap | — |
| Tối ưu điểm proxy không làm hại người đọc? | RISK | **RISK** | Chấm bằng suite cố định; G6 ghi rõ là phán đoán của chủ dự án nếu không đủ mẫu | Mẫu nhỏ không phát hiện được thụt lùi vừa phải |

### 4.6 Security and rights

| Câu hỏi | Ban đầu | Sau sửa | Bằng chứng | Khắc phục còn lại |
|---|---|---|---|---|
| Quyền chưa rõ thì mặc định cấm tạo phái sinh? | PASS | PASS | `13` mục 6; ADR-016 | **App hiện tại chưa có cổng này (D1)** |
| Luồng dữ liệu ra ngoài được công bố và cấu hình? | RISK | PASS | Consent theo project (`05`, `13`); task P1 trong `15` | Điều khoản lưu và huấn luyện của DeepSeek chưa xác minh |
| Văn bản import được coi là dữ liệu không tin cậy? | PASS | PASS | `08` segment `UNTRUSTED_DATA`; `13` | Test injection |
| Ranh giới project được thực thi ở retrieval và lưu trữ? | PASS | PASS | `04` FK ghép; `ProjectScope` | — |
| Secret không có trong log và file được track? | NOT VERIFIED | **NOT VERIFIED** | Đã quét mẫu trên file được commit (hai chỗ khớp: một giá trị giả trong test, một đoạn dữ liệu ảnh base64) | Log của app chưa được kiểm tra |

### 4.7 Operations

| Câu hỏi | Ban đầu | Sau sửa | Bằng chứng | Khắc phục còn lại |
|---|---|---|---|---|
| Job resume an toàn? | PASS | PASS (thiết kế) | `12`: fencing epoch, idempotency | Chưa thực thi |
| Retry có giới hạn và idempotent? | PASS | PASS | `08`: tối đa 4 lần theo `(step_id, call_key, step_attempt)` | — |
| Ngân sách được cưỡng chế? | RISK | **RISK** | Reserve nguyên tử qua hàm `SECURITY DEFINER` | Trần theo từng database, không toàn cục; đặt thêm trần phía provider |
| Stack vừa máy và một người vận hành? | RISK | **RISK** | `02`, `14` | Kế hoạch RAM chưa đo; thời lượng là ước lượng |
| Backup/restore được đặc tả và test trong roadmap? | FAIL | **RISK** | `14` mục 8: sao lưu toàn bộ artifact, ba database, kiểm hash sau restore | Script chưa chạy; restore drill là exit của P0 |

## 5. Rủi ro cao còn lại

| # | Rủi ro | Giảm thiểu |
|---|---|---|
| R1 | Thiết kế chưa được thực thi: DDL, migration, SQL claim/reserve/snapshot có thể sai | Mỗi phase bắt đầu bằng migration trên database scratch và test tương ứng |
| R2 | Quy mô lớn so với một người (nhiều bảng, ba database) | Danh sách hoãn trong `15`; mỗi bậc P3a/b/c vẫn viết được; bỏ P6 nếu chưa đủ dữ liệu |
| R3 | Chất lượng trích xuất tri thức tiếng Việt chưa đo | Đo tỉ lệ quote bị bác và coverage ngay từ P3b |
| R4 | Run tự động dừng nhiều do fail-closed | Theo dõi tỉ lệ `WAITING_FOR_INPUT`; chỉnh detector, không nới bất biến |
| R5 | Judge cùng họ model với writer | OD-05; ghi rõ trong mọi báo cáo |
| R6 | Dữ liệu gửi tới provider ngoài với điều khoản chưa xác minh | Consent theo project; không gửi `UNVERIFIED_SOURCE` |
| R7 | Rò kiến thức tham số của model về tác phẩm nổi tiếng | Nêu rõ và đo bằng canary; không có cách chặn |

## 6. Đánh đổi được chấp nhận

- Modular monolith và một PostgreSQL thay vì dịch vụ tách rời hay workflow engine.
- Giữ app hiện có và migration expand/contract, đổi lại phải sống với lớp tương thích trong vài release.
- Fail-closed có thể làm run tự động dừng chờ người.
- Evolution chỉ đổi cấu hình; không tự sửa code.
- Ba database cùng schema: thêm việc vận hành để đổi lấy cách ly experiment và holdout.
- Không vector search, không Jev cho tới khi có số đo.
- v1 căn chỉnh edition thủ công.
- Sửa chữ chương đã commit bằng `chapter_revisions`; đổi diễn biến thì mở nhánh.

## 7. Phương án đơn giản hơn đã cân nhắc

| Đề xuất | Quyết định |
|---|---|
| Gộp duyệt draft và duyệt canon delta thành một | **Nhận** |
| Giữ delta trong artifact, bỏ hàng `PROPOSED` trước commit | **Nhận** |
| Hoãn `temporal_relations`, `event_participants`, `narrative_summaries`, `llm_slots`, canary, React | **Nhận** (`15`) |
| Một database thay vì ba | Không: mất cách ly bằng quyền kết nối |
| Bỏ `PAUSED`, `BLOCKED_BUDGET`, `BLOCKED_RIGHTS` khỏi trạng thái run | Không: ba nguyên nhân cần cách tiếp tục khác nhau |
| Thay bộ đếm ngân sách bằng advisory lock cộng ledger | Không lúc này: xem lại nếu bộ đếm gây lỗi ở P2 |
| Bỏ bảng Evolution, so sánh A/B thủ công | Giữ làm đường lui: P6 chỉ làm khi đủ điều kiện trong `15` |

## 8. Thay đổi sau phản biện

| Nhóm | Thay đổi chính | Id |
|---|---|---|
| Canon và commit | Đường commit theo trạng thái draft; trích xuất và verify trước duyệt; delta ở artifact; danh sách finding không bỏ qua được; evidence cho events, knowledge, thread | C01, N01, F02, S06, S12 |
| Mô hình dữ liệu | Alias thay tên toàn cục, merge/split thực thể, `planning_artifacts`, `project_sources`, `chapter_revisions`, lineage nguồn và thu hồi, `detector_id` tách `taxonomy_code` | C03–C05, C14, F04, F07, N04, S05 |
| Migration và roadmap | Thứ tự `0005`/`0006`, giữ chương đang chờ, xử lý chương legacy gắn cờ, CLI ghi rights grant ở P1, P3 tách ba bậc | F01, F08, F09, F13, F14, N12, N13, C06 |
| Cách ly và Evolution | Ba database cùng schema, năm role, project synthetic, `releases import`, reviewer ngoài allowlist, lint holdout chạy trong `eval` | S01, S02, S07, S08, N02, N09, F10 |
| Release | Deploy code tự tạo release sau G0/G1; hash không gồm `parent_release_id`; threshold theo khoá đầy đủ | F06, N08, N22 |
| Quyền | Consent theo project, một quy tắc suy trạng thái quyền, revoke đưa run sang `BLOCKED_RIGHTS` | C07, C16, N05, N15 |
| Vận hành | Sao lưu toàn bộ artifact và ba database, kiểm hash khi restore, prune backup | C08, F15, S09, S10 |

Điều chỉnh thêm khi kiểm tra lại: khai báo hàm `budget_reserve`/`budget_settle` trong `04`; quyền của `nie_ctl` trên `nie`; thời điểm tạo draft cho chương đang giữ (P3a); ngoại lệ `legacy.statement` ở P3a; kho artifact tách theo database.

## 9. Kiểm tra đã chạy trên bản thiết kế

Chỉ là kiểm tra tĩnh trên văn bản: sáu JSON Schema parse được; code fence cân bằng; link tới file `.md` đánh số trong `design/` đều tồn tại; ngoài chính mục này, không còn tài liệu nào chứa các tên cũ `CANON_DELTA`, `canonical_name`, `review_unavailable`, `vi_tien_hiep`. Không có metaschema check (thư viện `jsonschema` chưa cài), không render Mermaid.

## 10. Quyết định cần chủ dự án

OD-01…OD-13 đã được chấp nhận theo khuyến nghị (`16-open-decisions.md`). Vẫn cần chủ dự án tự làm hoặc xác nhận khi tới lượt: ghi rights grant cho từng cuốn sách; đồng ý gửi dữ liệu của từng project tới provider; chi tiền thật cho thí nghiệm; thêm provider mới; bắt đầu viết code (P1).

## Mở/Chưa xác minh

- Bản đã sửa chưa qua một vòng phản biện độc lập thứ hai.
- Tất cả giá trị thời lượng, RAM, chi phí là ước lượng.
- Tên endpoint mới trong `05` và một số cột bổ sung là [PROPOSAL].
