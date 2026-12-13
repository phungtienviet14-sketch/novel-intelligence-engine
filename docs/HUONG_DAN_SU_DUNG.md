# Hướng dẫn sử dụng NIE: viết truyện tiên hiệp tự động

Bạn tạo một truyện, ghi quyền gửi nội dung của nó (một lần), nhập số chương, bấm một nút. Hệ thống tự nghĩ cốt truyện, viết, tự chấm, tự sửa và lưu chương. Không bước nào chờ bạn duyệt.

> **Về ảnh chụp:** ảnh lấy từ một bản chạy thử với **dữ liệu minh họa viết tay**, không phải văn do DeepSeek viết. Các con số chi phí trong ảnh là số bịa để minh họa, **đừng dùng để ước tính**. Chương thật dài hơn nhiều (tối thiểu 1.500 từ).

## 1. Chuẩn bị một lần

Cần có Docker Desktop (đang mở) và một khóa API của DeepSeek còn số dư (tạo tại <https://platform.deepseek.com>).

Vào thư mục dự án (mọi lệnh bên dưới đều chạy trong thư mục này):

```powershell
cd C:\Users\phung\Documents\novel-intelligence-engine
```

Mở file cấu hình:

```powershell
notepad .env
```

Điền khóa vào dòng `NIE_LLM_API_KEY=` rồi lưu. Nếu chưa có dòng đó thì thêm vào.

**Đừng gửi khóa vào khung chat, đừng đưa file `.env` cho ai.**

| Dòng trong `.env` | Ý nghĩa | Mặc định |
|---|---|---|
| `NIE_LLM_API_KEY` | Khóa DeepSeek | trống |
| `NIE_LLM_BUDGET_USD` | Trần chi phí (USD) cho **tất cả truyện cộng lại**, tính dồn từ trước đến nay | `5` |
| `NIE_LLM_PROVIDER` | `openai_compat` = viết thật; `mock` = chạy thử miễn phí | `openai_compat` |
| `NIE_LLM_MODEL_WRITER` | Model viết | `deepseek-flash` |
| `NIE_LLM_MODEL_JUDGE` | Model chấm (nên khác model viết) | `deepseek-v4-pro` |

## 2. Khởi động

```powershell
docker compose up -d --build
```

Lần đầu tải và build lâu, các lần sau nhanh. Kiểm tra khóa đã được nhận chưa:

```powershell
(Invoke-RestMethod http://127.0.0.1:8000/api/v1/health).checks.models
```

| Kết quả | Nghĩa là |
|---|---|
| `ok` · `API key set, not verified until a run` | Đã có khóa. Khóa đúng hay sai chỉ biết khi chạy. |
| `not_configured` · `NIE_LLM_API_KEY is empty` | Chưa điền khóa, hoặc điền xong chưa chạy lại `docker compose up -d`. |
| `ok` · `mock provider…` | Đang ở chế độ chạy thử. |

**Mỗi lần sửa `.env` phải chạy lại:**

```powershell
docker compose up -d
```

## 3. Mở trang đọc và theo dõi

Mở trình duyệt vào <http://127.0.0.1:8000/reader>. Lần đầu trang còn trống:

![Màn hình đầu tiên, chưa có truyện](images/01-man-hinh-dau.png)

## 4. Tạo truyện

Bấm **+ Truyện mới**. Chỉ **Tên truyện** là bắt buộc, mục nào để trống thì AI tự quyết.

![Biểu mẫu tạo truyện mới](images/02-tao-truyen.png)

| Ô (từ trên xuống) | Nên viết gì |
|---|---|
| Tên truyện | Tên hiển thị |
| Ý tưởng gốc | 1–3 câu: tình huống mở đầu, điều khác lạ |
| Nhân vật chính | Tên, tuổi, thân phận, tính cách |
| Tông giọng | u ám, hài hước, lạnh lùng… |
| Điều muốn có | Thứ bạn thích đọc |
| Điều muốn tránh | Mô-típ bạn ghét |

Bấm **Tạo**. Hiện chưa có chức năng sửa hay xóa truyện sau khi tạo, nên hãy xem lại trước.

## 5. Cho hệ thống viết

### Ghi quyền gửi nội dung (một lần cho mỗi truyện)

Mặc định không nội dung nào được gửi ra ngoài máy. Trước lần viết thật đầu tiên của mỗi truyện, bạn phải xác nhận mình có quyền gửi nó cho nhà cung cấp AI. Chạy thử (`mock`) thì không cần.

**Cách dễ nhất, ngay trên trang đọc:** chọn truyện, tìm khối **Quyền gửi nội dung** ở cột trái.

- Truyện bạn tự sáng tác: tick **Tôi là tác giả truyện này**, chọn thời hạn, bấm **Cho phép gửi tới …**.
- Truyện viết tiếp từ sách đã nạp: chọn bạn được phép theo cách nào, ghi ai cho phép, bằng cách nào, ngày nào, và bằng chứng lưu ở đâu (bắt buộc với *giấy phép* và *cho phép bằng văn bản*), rồi tick lời cam đoan. Nếu không được người giữ bản quyền cho phép thì đừng điền.
- Muốn rút lại: bấm **Thu hồi quyền**.

**Cách khác, bằng lệnh:** dán khối sau vào PowerShell 7 (đổi tên truyện và lời xác nhận cho đúng):

```powershell
$base = "http://127.0.0.1:8000/api/v1/writing/projects"
$truyen = (Invoke-RestMethod $base) | Where-Object title -eq "Tên truyện của bạn"
$quyen = "$base/$($truyen.id)/rights"
$noiDung = @{
  basis       = "OWN_WORK"
  providers   = @("api.deepseek.com")
  attestation = "Tôi là tác giả của truyện này"
} | ConvertTo-Json
Invoke-RestMethod $quyen -Method Post -ContentType "application/json; charset=utf-8" -Body $noiDung
```

| Mục | Điền gì |
|---|---|
| `basis` | `OWN_WORK` (truyện của bạn), `LICENSE` (có giấy phép), `PUBLIC_DOMAIN` (đã thuộc về công chúng), `WRITTEN_PERMISSION` (được cho phép bằng văn bản). `RESEARCH_EXCEPTION` (ngoại lệ nghiên cứu) không được nhận vì quyền này cũng cho phép viết chương mới. Truyện viết tiếp từ sách đã nạp **không** được chọn `OWN_WORK` |
| `providers` | Tên máy chủ trong `NIE_LLM_BASE_URL`, không kèm `https://` hay đường dẫn. Mặc định `api.deepseek.com` |
| `attestation` | Lời xác nhận của bạn, ít nhất 10 ký tự không tính khoảng trắng |
| `evidence_ref` | Bắt buộc với `LICENSE` và `WRITTEN_PERMISSION`: tên tệp, thư hoặc đường dẫn nơi lưu bằng chứng |
| `expires_days` | Không bắt buộc: số ngày quyền còn hiệu lực (1–3650). Bỏ trống thì đến khi bạn thu hồi |

Xem các quyền đã ghi (`active` là còn hiệu lực) và thu hồi (dùng lại `$quyen` ở trên):

```powershell
Invoke-RestMethod $quyen
Invoke-RestMethod $quyen -Method Delete
```

Thu hồi chặn từ lệnh gọi AI kế tiếp; phần đã gửi đi thì không lấy lại được. Lượt đang viết sẽ chuyển sang **chờ bạn** chứ không mất: ghi lại quyền rồi bấm **Viết đến chương này** là viết tiếp. Trang web khác mở trong trình duyệt không thể ghi hay thu hồi quyền thay bạn.

### Chạy

1. Ô số ở mục **Chạy tự động** là **viết đến chương số mấy** (không phải viết thêm mấy chương).
2. Bấm **Viết đến chương này**.

![Vừa bấm viết, lượt chạy đang chờ](images/03-bam-viet.png)

**Lần đầu hãy nhập `1`.** Viết xong chương 1, xem dòng **Chi phí** và đọc thử, rồi mới quyết định viết tiếp. Chi phí mỗi chương chưa được đo bằng model thật.

Trong lúc viết, trạng thái là **đang viết**. Trang tự cập nhật mỗi 4 giây. Bạn đóng trình duyệt thì máy vẫn viết tiếp.

![Truyện đang được viết](images/06-dang-viet.png)

- Một chương cần nhiều lệnh gọi AI nên có thể mất nhiều phút. Chương chỉ hiện ra khi đã viết xong cả chương. Chương đầu lâu hơn vì còn dựng cốt truyện.
- Nhiều truyện cùng được đặt chạy thì sẽ viết lần lượt từng truyện.
- **Viết tiếp:** nhập số lớn hơn (ví dụ đã có 5 chương, nhập `10`) rồi bấm nút. Chương đã có được giữ nguyên.
- **Dừng:** bấm **Dừng lượt chạy**. Hệ thống dừng sau lệnh gọi AI đang dở.

## 6. Đọc truyện

Bấm vào một chương ở cột trái.

![Đọc chương 1](images/04-doc-chuong.png)

Cột trái cho biết:

- **Chi phí:** đã dùng / trần. Số này tính theo giá giờ cao điểm, không trừ giảm giá cache, nên thường cao hơn hóa đơn thật.
- **Nhật ký quyết định:** hệ thống đã chọn gì, sửa gì và vì sao.

Thấy lỗi chính tả hay câu gượng thì mở chương, bấm **Sửa chương** ở cuối, sửa rồi **Lưu**. Bản cũ vẫn được giữ. Chỉ nên sửa câu chữ: những sự kiện hệ thống đã ghi nhớ từ chương đó không đổi theo, nên nếu muốn đổi tình tiết thì bỏ chương và viết lại.

Dưới chương có mục **Bản cũ của chương**: bấm một bản để xem so với bản hiện tại. Đoạn chỉ có ở bản cũ hiện đỏ gạch ngang, đoạn chỉ có ở bản hiện tại hiện xanh; đoạn giống nhau không hiện.

Nút **Hồ sơ nhân vật** liệt kê những gì các chương đã nói về từng người, từng nơi, kèm câu trích trong chương. Nếu một người bị ghi thành hai mục (hai tên khác nhau), chọn **Gộp vào…** ở mục thừa. Khi viết chương mới, hồ sơ của những ai có trong dàn ý được đưa cho model. Mỗi chương tốn thêm một lượt gọi model giám khảo để lập hồ sơ.

**Chọn hướng truyện.** Khi tạo truyện, tick "Cho tôi chọn hướng truyện trước khi viết"; hoặc giữa chừng bấm **Xin hướng đi mới**. Truyện sẽ dừng trước chương kế tiếp, đưa ra 3 hướng. Chọn một hướng (có thể thêm ý của bạn) và truyện viết tiếp theo hướng đó. Việc này tốn thêm một lượt gọi model. Khi viết lại chương bị giữ, bạn có thể ghi điều muốn khác đi. Trong **Hồ sơ nhân vật**, bấm **Gỡ (ghi sai)** để bỏ một điều không đúng.

**Chấm so sánh mù và số liệu chất lượng.** Nút **Chấm so sánh mù** cho bạn đọc hai bản không có nhãn, ở thứ tự ngẫu nhiên, rồi chọn bản hay hơn. Muốn so sánh hai cách viết, tạo cặp bằng POST `/api/v1/writing/projects/<id>/study/pairs` (case_label, arm_a, arm_b, text_a, text_b). Các cặp cùng `case_label` được tính là một tình huống. Kết quả theo từng nhóm chỉ hiện khi không còn cặp nào chờ chấm; dưới 30 tình huống mỗi nhóm thì trang tự ghi rằng chưa kết luận được. Cùng trang có số liệu đọc từ sổ chi phí, không tốn thêm tiền.

## 7. Chương có cờ ⚑

Mỗi chương được kiểm tra tự động và sửa tối đa 2 lần. Nếu vẫn chưa đạt (hoặc giám khảo không trả lời được), hệ thống **không** đưa chương vào truyện: lượt chạy dừng ở trạng thái **chờ bạn**. Cột trái hiện lý do, những điều truyện sẽ ghi nhớ nếu bạn nhận chương, và các nút **Đọc bản nháp**, **Nhận chương này** (gắn cờ ⚑), **Viết lại chương**; muốn huỷ thì bấm **Dừng lượt chạy**. Nếu giám khảo không trả lời được thì chương **chưa được kiểm duyệt** nên không nhận được: thay vào đó có nút **Kiểm duyệt lại** (chạy lại giám khảo trên chính chương đó, không viết lại). Chương cuối đã nhận có thể bị loại lại; các sự kiện và mạch truyện của nó được hoàn tác. Cuối chương có mục **Cờ tự động** ghi lý do: dòng đỏ là lỗi nặng, dòng thường chỉ là nhắc nhở.

Khi bạn bấm **Nhận chương này**, sự kiện và mạch truyện của chương được dùng cho các chương sau như bình thường, vì bạn đã quyết. Chương có cờ ⚑ được viết từ trước mà chưa ai nhận thì vẫn nằm trong truyện (các chương sau đọc tóm tắt và đoạn cuối của nó), nhưng **sự kiện và mạch truyện** của nó không được đưa cho model; mở chương đó và bấm **Công nhận chương này** nếu bạn đồng ý với nội dung.

![Chương bị gắn cờ và lý do](images/05-chuong-co-co.png)

| Mã | Ý nghĩa |
|---|---|
| `contradiction` | Mâu thuẫn với điều đã xảy ra |
| `too_short` / `too_long` | Chương quá ngắn / quá dài |
| `missing_scenes` / `short_scene` | Thiếu cảnh / cảnh quá ngắn |
| `bad_ending` | Đoạn cuối bị cắt dở hoặc quá cụt |
| `weak_hook` | Kết chương chưa gài móc |
| `cliche_overuse` / `repetition` | Lạm dụng sáo ngữ / lặp cụm từ |
| `placeholder` / `meta_text` | Lẫn ghi chú hoặc lời dẫn của AI |
| `not_vietnamese` / `cjk_text` | Không phải tiếng Việt / lẫn chữ Hán |

Các ngưỡng kiểm tra chưa được hiệu chỉnh bằng văn thật. Nếu chương nào cũng bị cờ, hoặc văn dở mà không bị cờ, hãy giữ lại vài chương làm mẫu để chỉnh ngưỡng.

## 8. Khi gặp lỗi

Khi trạng thái là **lỗi**, lý do hiện màu đỏ ngay dưới dòng **Lượt chạy**.

![Lượt chạy lỗi vì chưa có khóa API](images/07-loi.png)

Sửa xong thì bấm **Viết đến chương này** lần nữa. Phần đã viết không mất.

| Hiện tượng | Cách xử lý |
|---|---|
| `Chưa đặt NIE_LLM_API_KEY` | Điền khóa vào `.env`, chạy `docker compose up -d` |
| `Chưa có quyền gửi nội dung truyện này tới ...` | Cho phép ở khối **Quyền gửi nội dung** trên trang đọc (mục 5), rồi bấm viết lại |
| Lỗi HTTP 401 | Khóa sai |
| Lỗi HTTP 402 | Tài khoản DeepSeek hết tiền, cần nạp thêm |
| Trạng thái **hết ngân sách** | Tăng `NIE_LLM_BUDGET_USD`, chạy `docker compose up -d`, bấm viết lại |
| Kẹt ở **đang chờ** | Có truyện khác đang viết, hoặc bộ viết chưa chạy: xem `docker compose ps` và nhật ký ở dưới |
| Trang không mở được | Mở Docker Desktop rồi chạy `docker compose up -d` |

Xem nhật ký của bộ viết:

```powershell
docker compose logs --tail 50 worker
```

Hệ thống có thể dừng vì hết ngân sách khi vẫn còn dư vài xu: nó từ chối lệnh gọi nào có nguy cơ vượt trần.

## 9. Chạy thử không tốn tiền

1. Trong `.env`, đặt `NIE_LLM_PROVIDER=mock`.
2. Chạy `docker compose up -d`.
3. Tạo một truyện **riêng** để thử và cho viết.

Chữ viết ra là vô nghĩa, nhưng mọi bước đều chạy thật và chi phí là 0.

Thử xong, đổi lại `NIE_LLM_PROVIDER=openai_compat`, chạy `docker compose up -d` và **tạo truyện mới**. Đừng viết tiếp truyện đã chạy thử, vì cốt truyện của nó là chữ vô nghĩa.

## 10. Lấy truyện ra file văn bản

Đổi `Tên truyện của bạn` cho đúng, rồi dán cả khối vào PowerShell 7. File được lưu ở thư mục Documents.

```powershell
$base = "http://127.0.0.1:8000/api/v1/writing/projects"
$truyen = (Invoke-RestMethod $base) | Where-Object title -eq "Tên truyện của bạn"
(Invoke-RestMethod "$base/$($truyen.id)/chapters") | ForEach-Object {
  $c = Invoke-RestMethod "$base/$($truyen.id)/chapters/$($_.number)"
  "Chương $($c.number): $($c.title)`n`n$($c.body)`n"
} | Set-Content -Encoding utf8 "$HOME\Documents\truyen.txt"
```

## 11. Tắt, mở lại và sao lưu

Tắt (dữ liệu vẫn còn):

```powershell
docker compose stop
```

Lệnh này có thể mất tới 90 giây để bộ viết dừng gọn. Mở lại bằng `docker compose up -d`; lượt đang viết dở sẽ tự chạy tiếp.

Sao lưu toàn bộ truyện, sách đã nạp và nội dung đã gửi cho AI. Chạy trong thư mục dự án; `D:\nie-backup` là nơi bạn muốn để bản sao, nên là ổ đĩa khác:

```powershell
.\scripts\backup.ps1 -Destination D:\nie-backup
```

Mỗi lần chạy tạo thêm một thư mục trong `D:\nie-backup\snapshots`. Tệp `.env` và khóa API không được chép.

Thỉnh thoảng thử xem bản sao còn khôi phục được không (dữ liệu thật không bị đụng tới). Lệnh này kiểm tra bản mới nhất:

```powershell
.\scripts\restore-drill.ps1 -Snapshot (Get-ChildItem D:\nie-backup\snapshots -Directory | Sort-Object Name | Select-Object -Last 1).FullName
```

**Cảnh báo:** đừng chạy `docker compose down -v`. Tùy chọn `-v` xóa sạch toàn bộ truyện đã viết.

## 12. Tự cập nhật bản mới

Cài một lần (cần PowerShell 7: `winget install --id Microsoft.PowerShell --source winget`):

```powershell
pwsh -File .\scripts\cd.ps1 install -BackupDir D:\nie-backup
```

Từ đó, mỗi khi `main` trên GitHub có bản mới đã qua kiểm tra, máy tự kéo về, build lại và khởi động lại trong khoảng 10 phút, và quay về bản cũ nếu bản mới không chạy. Khi bản mới cần nâng cơ sở dữ liệu, máy **dừng lại chờ bạn**: `pwsh -File .\scripts\cd.ps1 status` sẽ báo, và bạn duyệt bằng `pwsh -File .\scripts\cd.ps1 approve-migration` (máy sao lưu vào `D:\nie-backup` trước khi nâng). Chi tiết: `docs\operations\CD.md`.
