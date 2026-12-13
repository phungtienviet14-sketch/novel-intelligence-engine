# Tự động cập nhật NIE trên máy Windows (CD)

Khi một thay đổi được merge vào `main` và CI xanh, máy của bạn tự kéo bản mới, build lại ảnh Docker, khởi động lại `api` và `worker`, kiểm `api` trả lời, và quay về bản cũ nếu có gì hỏng.

**Cơ sở dữ liệu không bao giờ được nâng mà chưa sao lưu, và mặc định không được nâng khi chưa có lời duyệt của bạn cho đúng phiên bản đó.**

## Cách hoạt động

Tác vụ Task Scheduler `nie-cd` chạy `scripts\cd.ps1 run` mỗi 10 phút (và một lần khi bạn đăng nhập). Mỗi vòng:

1. **NIE có đang chạy không?** `postgres` và `api` phải đang chạy. Docker Desktop tắt hoặc bạn đã `docker compose stop` thì vòng đó không làm gì (nếu cập nhật code lúc này, lần sau bạn tự `docker compose up` có thể nâng DB khi chưa sao lưu).
2. **Tạm dừng?** Có file `data\deploy\PAUSE` thì không làm gì.
3. **Thư mục có đang được sửa không?** Chỉ cập nhật khi thư mục ở nhánh `main` và không có file đã sửa mà chưa commit. Phiên Claude Code đang làm việc trên nhánh khác thì vòng đó bỏ qua, không đụng gì.
4. **Có bản mới, nối thẳng bản đang chạy (fast-forward), và CI của đúng commit đó đã xanh?** Phải có job `check` và mọi job đều xanh.
5. **Bản mới có cần nâng DB không?** So `alembic_version` trong DB với migration cuối của bản mới (đọc thẳng từ git, chưa đổi file nào).
   - Không cần: đi tiếp.
   - Cần, chưa duyệt: dừng ở đây, ghi `cho_duyet_migration` và đợi bạn chạy `approve-migration`.
   - Cần, đã duyệt (hoặc bạn bật `-AutoMigrate`): chạy `scripts\backup.ps1` vào nơi sao lưu bạn chọn. Sao lưu lỗi thì không đổi gì.
6. **Cập nhật:** `git merge --ff-only`, giữ ảnh đang chạy dưới tên `nie-app:cd-prev`, `docker compose build`, `docker compose up -d` (service `migrate` nâng DB nếu cần, rồi `api` và `worker` chạy bản mới). Bộ viết có 90 giây để dừng gọn; lượt đang viết dở tự chạy tiếp sau khi lên lại, như khi bạn tự tắt mở.
7. **Kiểm:** `http://127.0.0.1:8000/api/v1/health/ready` trả 200 trong 3 phút, `worker` đang chạy, và DB đúng phiên bản mong đợi.
8. **Hỏng:**
   - DB chưa đổi: quay code về commit cũ, gắn lại ảnh cũ, `docker compose up -d`. Bản hỏng được ghi lại để không thử lại; bản sửa mới hơn sẽ được nhận bình thường.
   - DB đã đổi: **không** tự lùi (code cũ có thể không chạy với lược đồ mới). CD dừng `worker` để không ghi thêm, tạo file `PAUSE`, ghi trạng thái `can_xem_tay` kèm đường dẫn bản sao lưu. Xem mục "Khi nâng DB hỏng".

Dữ liệu (volume `pgdata`, thư mục `data\`, `.env`) không nằm trong git nên không bị đụng khi cập nhật.

**Vì sao không dùng GitHub Actions self-hosted runner?** Repo công khai: runner trên máy nhà có thể bị PR của người lạ chạy code trên máy bạn, và phải giữ một tiến trình mở kết nối ra GitHub. Kiểu "máy tự kéo" không mở cổng nào, không cần lưu khoá nào trên GitHub, và chỉ lấy code đã vào `main` với CI xanh.

## Cài một lần

Cần PowerShell 7.3 trở lên (`pwsh -v`; chưa có thì `winget install --id Microsoft.PowerShell --source winget`) và Docker Desktop đang mở.

```powershell
cd C:\Users\phung\Documents\novel-intelligence-engine
git status                     # phải sạch; đang ở nhánh khác thì commit/đẩy việc dở rồi:
git checkout main
git pull --ff-only
pwsh -File .\scripts\cd.ps1 install -BackupDir D:\nie-backup
pwsh -File .\scripts\cd.ps1 run        # chạy vòng đầu ngay
pwsh -File .\scripts\cd.ps1 status
```

Chú ý: `git pull` ở bước trên **chỉ** đổi code, không đụng DB. Nhưng nếu sau đó bạn tự gõ `docker compose up -d --build`, service `migrate` sẽ nâng DB ngay (không sao lưu). Để CD lo phần đó.

`D:\nie-backup` là ví dụ; nên chọn ổ khác ổ chứa dự án. `-IntervalMinutes 15` nếu muốn thưa hơn.

## Duyệt nâng cơ sở dữ liệu

Khi `status` báo `cho_duyet_migration` (ví dụ `Cần duyệt nâng DB 0008 -> 0019`):

```powershell
pwsh -File .\scripts\cd.ps1 approve-migration              # đã đặt -BackupDir lúc cài
pwsh -File .\scripts\cd.ps1 run                            # làm ngay, không chờ vòng sau
```

Lời duyệt chỉ dùng cho đúng phiên bản đích đang chờ và bị xoá sau khi nâng xong. Bản sau có migration mới thì CD lại hỏi.

Muốn CD tự nâng mỗi lần (vẫn sao lưu trước): `pwsh -File .\scripts\cd.ps1 install -BackupDir D:\nie-backup -AutoMigrate`. Tắt lại: sửa `"auto_migrate": false` trong `data\deploy\config.json`.

## Dùng hằng ngày

```powershell
pwsh -File .\scripts\cd.ps1 status     # trạng thái, việc đang chờ bạn, 15 dòng log cuối
pwsh -File .\scripts\cd.ps1 pause      # tạm dừng (vd. trước khi tự sửa code trên main)
pwsh -File .\scripts\cd.ps1 resume     # bật lại, xoá danh sách bản hỏng
pwsh -File .\scripts\cd.ps1 uninstall  # gỡ tác vụ
```

Log: `data\deploy\cd.log`. Trạng thái: `data\deploy\state.json`. Cấu hình: `data\deploy\config.json`.

| Trạng thái | Nghĩa |
|---|---|
| `moi_nhat` | Đang chạy bản mới nhất |
| `da_cap_nhat` | Vừa cập nhật xong |
| `cho_ci` / `ci_do` | Bản mới chưa xong CI / CI đỏ |
| `cho_duyet_migration` | Bản mới cần nâng DB, đang chờ bạn duyệt |
| `thieu_noi_sao_luu` | Đã duyệt nhưng chưa đặt `-BackupDir` |
| `loi_sao_luu` | Sao lưu lỗi, chưa đổi gì; vòng sau thử lại |
| `nie_dang_tat` | Docker Desktop hoặc NIE đang tắt |
| `bo_qua` | Thư mục đang ở nhánh khác hoặc có file đang sửa |
| `loi_da_quay_ve` | Bản mới hỏng, đã quay về bản cũ |
| `cho_ban_sua` | Đang chờ bản mới hơn bản đã hỏng |
| `can_xem_tay` | DB đã nâng nhưng bản mới không lên; worker đã dừng, CD tạm dừng |
| `tam_dung` | Có file PAUSE |
| `loi` | Vòng CD tự nó lỗi (vd. mất mạng); vòng sau thử lại |

Một bản bị đánh dấu hỏng vì lỗi không phải của code (ví dụ mất mạng lúc `docker compose build`): chạy `resume` để CD thử lại.

## Khi nâng DB hỏng

`status` ghi đường dẫn bản sao lưu vừa tạo. Trước hết xem log: `docker compose logs migrate api --tail 100`. Thường là sửa code rồi merge bản sửa: CD sẽ không tự chạy tiếp vì đang `PAUSE`, nên sau khi bản sửa vào `main` thì chạy `resume` rồi `run`.

Chỉ khi cần trả DB về đúng lúc trước khi nâng (việc này **ghi đè** DB hiện tại; mọi chương viết sau lúc sao lưu sẽ mất):

```powershell
$snap = "D:\nie-backup\snapshots\<thư mục trong status>"
docker compose stop api worker
docker compose cp "$snap\nie.dump" postgres:/tmp/nie.dump
docker compose exec -T postgres sh -c 'dropdb -U "$POSTGRES_USER" "$POSTGRES_DB" && createdb -U "$POSTGRES_USER" "$POSTGRES_DB" && pg_restore --exit-on-error -U "$POSTGRES_USER" -d "$POSTGRES_DB" /tmp/nie.dump'
git reset --hard <commit cũ trong log>
docker image tag nie-app:cd-prev nie-app:local
docker compose up -d --no-build
```

Thử bản sao trước bằng `.\scripts\restore-drill.ps1 -Snapshot $snap` (không đụng DB thật).

## Giới hạn

- Máy tắt hoặc chưa đăng nhập thì không cập nhật; đăng nhập là có một vòng chạy ngay.
- GitHub cho máy chưa đăng nhập 60 lượt hỏi mỗi giờ; CD chỉ hỏi khi có commit mới. Có `GITHUB_TOKEN` trong biến môi trường thì CD dùng nó.
- CD không bật lượt viết nào và không gọi DeepSeek; nó chỉ khởi động lại các service đang có.
