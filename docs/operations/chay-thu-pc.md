# Kịch bản viết thử NIE trên PC (cho phiên Claude Code trên PC của chủ truyện)

Thư mục dự án: `$env:USERPROFILE\Documents\novel-intelligence-engine` (thư mục clone repo trên PC)
Code: PR #10 (nhánh harness v2, commit `703e97b`) và PR #9 (tự cập nhật CD), repo `phungtienviet14-sketch/novel-intelligence-engine`. Khi cả hai đã vào `main`, đi đường A ở bước 0.
Chủ truyện đã đồng ý (13/12, "Duyệt tất cả"): sao lưu và nâng DB nie, viết thử 3–5 chương với trần 1 USD.

## Đọc trước: ba điều phải giữ

1. **Không in khoá API ra màn hình, log hay chat.** Chỉ kiểm có hay không (lệnh ở bước 1).
2. **Không bao giờ `docker compose down -v`** (xoá sạch DB). Không xoá thư mục `data\`.
3. **Ghi quyền gửi truyện (rights grant) là lời cam kết của chủ truyện.** Phiên này chỉ đưa lệnh cho chủ truyện, chủ truyện tự chạy hoặc tự bấm ở trang reader.

## Điểm phải hỏi chủ truyện trước khi tốn tiền: model nào viết

Khoá "Jev" (TypeSafe, `jev-1.14.0`) **không viết được văn**. Theo `docs/design/08-model-gateway-and-decision-interface.md` §13.4, Jev là model trả lời câu hỏi có/không, chọn một trong nhiều, chấm điểm; nó không phải model chat kiểu OpenAI và không sinh chữ. Nên phần viết chương phải dùng DeepSeek.

Đề xuất (mặc định sẵn trong code, không phải sửa gì):

| Bước | Model | Ghi chú |
|---|---|---|
| Đề tài, bible, dàn ý, kế hoạch, viết cảnh (2 bản), biên tập | `deepseek-flash` | rẻ |
| Chọn bản tốt hơn, chấm chương, trích dữ kiện, tóm tắt giai đoạn | `deepseek-v4-pro` | đắt gấp ~4, nhưng giám khảo phải khác model viết |

Ước tính (chạy bằng model giả trên cloud, cùng số token, chưa tính cache): 3 chương ≈ **0,10 USD giờ cao điểm, 0,05 USD giờ thấp điểm**; truyện dài khoảng 0,035 USD/chương ở cao điểm. Chữ thật thường dài hơn bản giả, nên tính gấp đôi cho an toàn: 3 chương ≤ 0,2 USD, 5 chương ≤ 0,35 USD.

Ví DeepSeek còn ít tiền và đang dùng chung với dự án web truyện. Đề xuất trần cho truyện thử: **0,5 USD**, viết 3 chương; nếu 3 chương tốn dưới 0,25 USD thì viết thêm tới chương 5.

**Đã đồng ý (13/12/2026 10:33 giờ VN, chủ truyện trả lời "Dùng DeepSeek"):** dùng DeepSeek, flash viết và v4-pro chấm, trần 0,5 USD, 3 chương giờ thấp điểm; thêm tới chương 5 chỉ khi 3 chương tốn dưới 0,25 USD. Câu hỏi đã được trả lời: "Viết thử 3 chương bằng DeepSeek (flash viết, v4-pro chấm), trần 0,5 USD — đồng ý không?" Jev có thể dùng sau, chỉ để chấm phụ (shadow), không cần cho lần thử này.

Giờ thấp điểm DeepSeek (giá một nửa), giờ Việt Nam: thứ Hai–thứ Sáu trước 08:00, 11:00–13:00, sau 17:00; thứ Bảy và Chủ nhật cả ngày. 13/12/2026 là Chủ nhật.

## Bước 0. Đưa code lên PC

Có hai cách. Chọn A nếu được.

**A. Qua CD (PR #9 của repo NIE), sạch nhất.** Cần PR #9 (CD) và PR #10 (harness v2) đã vào `main`. CD chỉ chạy trên PC sau khi đã cài một lần (`scripts/cd.ps1 install -BackupDir <thư mục sao lưu>`, xem `docs/operations/CD.md`). Hai nhánh không đụng file của nhau, merge không xung đột. Khi `main` có bản mới và CI xanh, CD kéo code và dừng ở `cho_duyet_migration` (0008 → 0020). Đi tiếp bước 1, rồi bước 3A.

**B. Chưa merge, thử ngay trên nhánh.** Nhược điểm: DB sẽ ở 0020, mà `main` hiện tại chỉ biết tới 0019, nên **không quay lại `main` được cho tới khi nhánh này được merge** (service `migrate` của bản cũ sẽ báo không tìm thấy revision 0020). Nếu CD đã cài, tạm dừng nó trước:

```powershell
cd $env:USERPROFILE\Documents\novel-intelligence-engine
pwsh -File .\scripts\cd.ps1 pause      # chỉ khi đã cài CD
git status                              # phải sạch; có file đang sửa thì dừng, hỏi chủ truyện
git fetch origin claude/project-thread-1stixh   # nhánh của PR #10
```

## Bước 1. Kiểm tra máy (không đổi gì)

```powershell
cd $env:USERPROFILE\Documents\novel-intelligence-engine
docker compose ps
docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "select version_num from alembic_version"'
# Khoá có đặt chưa (in True/False, KHÔNG in khoá):
Select-String -Path .env -Pattern '^NIE_LLM_API_KEY=\S' -Quiet
Select-String -Path .env -Pattern '^NIE_LLM_PROVIDER=mock' -Quiet   # phải là False khi chạy thật
docker compose exec -T api python -c "from nie_core.config import get_settings as g; s=g(); print(s.llm_base_url, s.llm_model_writer, s.llm_model_judge, s.llm_budget_usd)"
```

Nếu `NIE_LLM_API_KEY` chưa có mà `.env` chỉ có `DEEPSEEK_API_KEY`: nhờ chủ truyện tự thêm dòng `NIE_LLM_API_KEY=<khoá DeepSeek>` vào `.env` (phiên này không chép khoá). `NIE_LLM_BUDGET_USD` để nguyên (mặc định 5); trần thật của lần thử đặt theo từng truyện ở bước 5.

Ghi lại: phiên bản DB hiện tại (dự kiến `0008`), có khoá hay không.

## Bước 2. Sao lưu và kiểm bản sao lưu

Cần PowerShell 7.3+ (`pwsh -v`). Chọn ổ khác ổ chứa dự án nếu có (ví dụ `D:\nie-backup`).

```powershell
pwsh -File .\scripts\backup.ps1 -Destination D:\nie-backup
# lấy thư mục snapshot mới nhất rồi kiểm (không đụng DB thật):
$snap = Get-ChildItem D:\nie-backup\snapshots | Sort-Object Name | Select-Object -Last 1
pwsh -File .\scripts\restore-drill.ps1 -Snapshot $snap.FullName
```

Restore-drill phải báo thành công. Không thành công thì **dừng**, báo lại, không nâng DB.

(Đi đường A với CD: `approve-migration` cũng tự sao lưu trước khi nâng; bước 2 vẫn nên làm để có bản kiểm bằng restore-drill.)

## Bước 3. Nâng DB lên 0020 và chạy bản mới

**3A, qua CD** (sau khi nhánh đã vào `main` và CD báo `cho_duyet_migration ... -> 0020`):

```powershell
pwsh -File .\scripts\cd.ps1 status
pwsh -File .\scripts\cd.ps1 approve-migration
pwsh -File .\scripts\cd.ps1 run
pwsh -File .\scripts\cd.ps1 status      # mong đợi: da_cap_nhat
```

**3B, trên nhánh** (đã sao lưu ở bước 2):

```powershell
git checkout claude/project-thread-1stixh
docker compose up -d --build            # service migrate nâng DB 0008 -> 0020 rồi mới chạy api, worker
docker compose logs migrate --tail 30
```

Kiểm cho cả hai cách:

```powershell
docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "select version_num from alembic_version"'   # 0020
Invoke-RestMethod http://127.0.0.1:8000/api/v1/health/ready
docker compose ps                        # api, worker đang chạy
```

Migration 0020 chỉ thêm 3 cột có thể rỗng (`canon_threads.due_chapter`, `canon_threads.importance`, `writing_projects.archived_at`), không xoá hay đổi dữ liệu cũ. Truyện cũ mặc định thể loại tiên hiệp.

## Bước 4. Chạy thử miễn phí bằng model giả (không tốn tiền)

Chạy trong container riêng, provider giả, không đụng worker thật:

```powershell
docker compose run --rm -e NIE_LLM_PROVIDER=mock api python -m nie_core.trial new --title "Thử giả" --genre tien_hiep --idea "kiểm tra máy" --budget 1
# ghi lại mã truyện in ra, rồi:
docker compose run --rm -e NIE_LLM_PROVIDER=mock api python -m nie_core.trial run <mã-truyện> --chapters 3 --here
```

Phải in `Kết thúc: succeeded.` và đường dẫn báo cáo `data/trial/<mã>.md` (trên máy là `data\trial\<mã>.md`). Truyện giả này đánh dấu "dry run", không lẫn với truyện thật; có thể cất đi sau: `Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/v1/writing/projects/<mã>/archive`.

## Bước 5. Tạo truyện thử thật (chưa tốn tiền)

Chỉ làm sau khi chủ truyện đồng ý câu hỏi ở đầu file.

```powershell
docker compose exec -T api python -m nie_core.trial new --title "Thử nghiệm NIE" --genre tien_hiep --idea "<ý tưởng chủ truyện muốn, hoặc để trống>" --budget 0.5
```

Thể loại có: `tien_hiep`, `do_thi_he_thong`, `tong_tai_ngon_tinh`, `trong_sinh`, `huyen_huyen`. Hỏi chủ truyện muốn thể loại và ý tưởng nào; không có ý kiến thì dùng tiên hiệp.

## Bước 6. Chủ truyện ghi quyền gửi truyện tới DeepSeek

Mặc định NIE không gửi gì ra ngoài. Đưa chủ truyện lệnh này để **chủ truyện tự chạy** (hoặc tự bấm ở bảng quyền trên trang http://127.0.0.1:8000/reader):

```powershell
docker compose exec api python -m nie_core.rights_cli grant <mã-truyện> --provider api.deepseek.com --basis OWN_WORK --attest "Tôi là tác giả của truyện này"
docker compose exec api python -m nie_core.rights_cli status <mã-truyện>
```

## Bước 7. Viết thử 3 chương, có trần

```powershell
docker compose exec -T api python -m nie_core.trial run <mã-truyện> --chapters 3 --offpeak-only --timeout 3600
```

- Lệnh xếp lượt chạy cho `worker` (đúng đường chạy thật), chờ xong rồi lập báo cáo `data\trial\<mã>.md`.
- `--offpeak-only` từ chối chạy trong giờ cao điểm. Muốn chạy luôn trong giờ cao điểm thì bỏ cờ này (giá gấp đôi, vẫn trong trần).
- Trần 0,5 USD do code giữ: mỗi lần gọi đặt trước chi phí xấu nhất; hết trần thì lượt chạy dừng ở `budget_exhausted`, không gọi thêm.
- Lượt chạy dừng ở `waiting_for_input` nghĩa là một chương bị giữ lại (giám khảo thấy lỗi sau 2 lần sửa). Đó là kết quả để báo, **không** tự nhận chương đó.

Nếu 3 chương tốn dưới 0,25 USD (xem dòng "Tổng chi phí" trong báo cáo), viết tiếp tới chương 5:

```powershell
docker compose exec -T api python -m nie_core.trial run <mã-truyện> --chapters 5 --offpeak-only
```

## Bước 8. Đo và báo lại

```powershell
Get-Content data\trial\<mã>.md
Invoke-RestMethod http://127.0.0.1:8000/api/v1/writing/projects/<mã>/usage
Invoke-RestMethod http://127.0.0.1:8000/api/v1/writing/projects/<mã>          # avg_scores, overdue_threads
Invoke-WebRequest "http://127.0.0.1:8000/api/v1/writing/projects/<mã>/export?format=epub" -OutFile data\trial\<mã>.epub
```

Báo cáo gồm: chi phí theo từng bước và từng chương, tỉ lệ token trúng cache, điểm giám khảo 6 tiêu chí, số lần sửa cả chương và sửa riêng cảnh, chương bị giữ, tuyến truyện có hạn trả, dàn ý, và 1.500 chữ đầu của 3 chương đầu để đọc thử.

Gửi lại cho kênh (không kèm khoá, không kèm `.env`):

1. Phiên bản DB trước và sau, đường dẫn snapshot sao lưu, kết quả restore-drill.
2. Nội dung file báo cáo `data\trial\<mã>.md`.
3. Số tiền thật đã dùng (tổng trong báo cáo, so với trang usage của DeepSeek nếu chủ truyện xem được).
4. Nhận xét của chủ truyện sau khi đọc thử (nếu có).

## Nếu có sự cố

- Nâng DB lỗi: xem `docker compose logs migrate api --tail 100`; không tự khôi phục DB khi chưa hỏi chủ truyện. Cách khôi phục từ snapshot có trong phần khôi phục của `docs/operations/CD.md`, việc đó **ghi đè** DB.
- Lượt chạy `failed` với thông báo về quyền: chủ truyện chưa ghi quyền ở bước 6.
- Lượt chạy `failed` với "Chưa đặt NIE_LLM_API_KEY": xem bước 1.
- Đi đường B và muốn quay lại `main` trước khi merge: không được (DB đã ở 0020). Cách an toàn là merge nhánh, hoặc khôi phục snapshot bước 2.
