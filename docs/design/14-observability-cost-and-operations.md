# 14. Observability, chi phí và vận hành

Tài liệu này quyết định: PostgreSQL là kho trace và metric (không thêm hệ thống observability), mọi chi phí đi qua ledger và budget nhiều tầng, vận hành trên một máy Windows 16 GB với backup sang đĩa thứ hai.
Các con số chi phí, SLO và bộ nhớ là ước lượng cần đo; script backup/restore là đề xuất, **chưa chạy**.
Liên quan: `08-model-gateway-and-decision-interface.md` (ledger, reserve SQL, giá), `12-workflow-state-machines.md`, `13-security-rights-and-data-flow.md` (nội dung được log).

## 1. Trace model

```mermaid
flowchart LR
  PR["project_id"] --> RUN["workflow_runs.id"]
  RUN --> STEP["workflow_steps.id (step_key, attempt)"]
  STEP --> TASK["agent task envelope (artifact)"]
  TASK --> INV["model_invocations.id"]
  TASK --> DEC["decision_invocations.id"]
  INV --> EG["egress_events.id"]
  INV --> ART["artifacts.sha256"]
  ART --> DRAFT["drafts.id"]
  DRAFT --> FIND["findings.id"]
  DRAFT --> COMMIT["canon_commits (branch_id, seq)"]
  COMMIT --> REL["harness_releases.release_id"]
  RUN --> REL
```

- Không có bảng `agent_tasks`: `task_id = workflow_steps.id`; envelope và result lưu thành artifact [PROPOSAL].
- Tool call là code deterministic trong step; chỉ ghi log event, không có bảng riêng.
- `request_id` (API, header `X-Request-ID`, `apps/api/src/nie_api/main.py:75-85`) được ghi vào `audit_events` khi request tạo run.
- Không triển khai OpenTelemetry collector, Prometheus hay Grafana ở giai đoạn này.

## 2. Structured log

Một dòng JSON trên stdout. Hiện có `ts, level, logger, msg, request_id, project_id, job_id, run_id` và field `extra` được redact (`packages/nie_core/logging.py:71-94`). `job_id` bỏ, thay bằng `step_id`.

| Field | Kiểu | Khi nào |
|---|---|---|
| `ts`, `level`, `logger`, `event` | string | luôn (`event` là mã ổn định, ví dụ `model.settled`) |
| `runtime` | `PRODUCTION\|EXPERIMENT\|EVALUATION` | luôn |
| `request_id` | string | trong request API |
| `project_id`, `run_id`, `step_id`, `step_key`, `lease_epoch`, `release_id` | id | trong worker |
| `invocation_id`, `attempt_no`, `provider`, `model`, `role` | | lệnh gọi model |
| `tokens_in_hit`, `tokens_in_miss`, `tokens_out`, `cost_usd`, `latency_ms` | số | khi settle |
| `status`, `error_code`, `error_detail_code` | enum | khi kết thúc/lỗi |
| `bytes`, `sha256` | | artifact |

Event tối thiểu: `run.claimed`, `run.state_changed`, `run.lease_lost`, `step.started`, `step.finished`, `egress.denied`, `budget.reserved`, `budget.blocked`, `model.settled`, `model.outcome_unknown`, `canon.committed`, `release.channel_changed`, `backup.finished`. Danh sách cấm ở `13-security-rights-and-data-flow.md`, mục 12.

## 3. Metric bằng SQL view

View chỉ đọc trên schema ở `04-domain-and-data-model.md`. Ba database `nie`, `nie_exp`, `nie_eval` dùng cùng schema Alembic (ma trận bảng ↔ database ở 04), nên view chạy được trong từng database; số liệu production đọc ở `nie`, gồm cả `promotions` và `rollback_events`. `items_json` giả định là mảng `{id, tier, tokens}` [ASSUMPTION].

```sql
CREATE VIEW v_run_summary AS
SELECT r.id AS run_id, r.project_id, p.mode, r.branch_id, r.kind, r.status, r.error_code,
       r.release_id, r.lease_epoch, r.resumed_from_run_id,
       r.started_at - r.created_at  AS queue_wait,
       r.finished_at - r.started_at AS duration,
       s.steps, s.failed_steps, s.retried_steps,
       c.calls, c.cost_usd, c.tokens_in, c.tokens_out
FROM workflow_runs r
JOIN writing_projects p ON p.id = r.project_id
LEFT JOIN LATERAL (
  SELECT count(*) AS steps,
         count(*) FILTER (WHERE status IN ('FAILED_RETRYABLE','FAILED_FINAL')) AS failed_steps,
         count(*) FILTER (WHERE attempt > 1) AS retried_steps
  FROM workflow_steps WHERE run_id = r.id) s ON true
LEFT JOIN LATERAL (
  SELECT count(*) AS calls, sum(i.cost_usd) AS cost_usd,
         sum(i.tokens_in_hit + i.tokens_in_miss) AS tokens_in, sum(i.tokens_out) AS tokens_out
  FROM model_invocations i JOIN workflow_steps ws ON ws.id = i.step_id
  WHERE ws.run_id = r.id) c ON true;

CREATE VIEW v_job_outcomes_daily AS
SELECT date_trunc('day', finished_at) AS day, kind, status, count(*) AS runs
FROM workflow_runs WHERE finished_at IS NOT NULL GROUP BY 1,2,3;

CREATE VIEW v_provider_health AS
SELECT date_trunc('day', created_at) AS day, provider, model_requested,
       count(*) AS calls,
       count(*) FILTER (WHERE error_code = 'RATE_LIMIT')       AS rate_limited,
       count(*) FILTER (WHERE error_code = 'PROVIDER_TIMEOUT') AS timeouts,
       count(*) FILTER (WHERE status = 'OUTCOME_UNKNOWN')      AS outcome_unknown,
       count(*) FILTER (WHERE attempt_no > 1)                  AS retries,
       percentile_cont(0.5)  WITHIN GROUP (ORDER BY latency_ms) AS p50_ms,
       percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms) AS p95_ms
FROM model_invocations GROUP BY 1,2,3;

CREATE VIEW v_model_versions AS
SELECT release_id, role, model_requested, model_returned,
       min(created_at) AS first_seen, max(created_at) AS last_seen, count(*) AS calls
FROM model_invocations WHERE status = 'OK' GROUP BY 1,2,3,4;

CREATE VIEW v_cost_daily AS
SELECT date_trunc('day', i.created_at) AS day, i.project_id, p.mode, i.role, i.provider,
       i.model_requested, count(*) AS calls, sum(i.cost_usd) AS cost_usd,
       sum(i.tokens_in_hit)::numeric
         / NULLIF(sum(i.tokens_in_hit + i.tokens_in_miss), 0) AS cache_hit_ratio,
       sum(i.cost_usd) FILTER (WHERE i.status <> 'OK') AS wasted_usd
FROM model_invocations i JOIN writing_projects p ON p.id = i.project_id
GROUP BY 1,2,3,4,5,6;

-- Tử số gồm cả draft bị loại, retry và review: đây là chi phí thật của một chương được nhận.
CREATE VIEW v_cost_per_accepted_chapter AS
WITH cost AS (
  SELECT project_id, date_trunc('month', created_at) AS month, release_id, sum(cost_usd) AS usd
  FROM model_invocations GROUP BY 1,2,3),
acc AS (
  SELECT b.project_id, date_trunc('month', c.created_at) AS month, c.release_id,
         count(*) AS chapters
  FROM canon_commits c JOIN canon_branches b ON b.id = c.branch_id
  WHERE c.kind = 'CHAPTER' GROUP BY 1,2,3)
SELECT cost.project_id, cost.month, cost.release_id, cost.usd, acc.chapters,
       cost.usd / NULLIF(acc.chapters, 0) AS usd_per_accepted_chapter
FROM cost
LEFT JOIN acc ON acc.project_id = cost.project_id AND acc.month = cost.month
             AND acc.release_id IS NOT DISTINCT FROM cost.release_id;

CREATE VIEW v_context_size AS
SELECT cp.branch_id, cp.id AS context_pack_id, item->>'tier' AS tier,
       sum((item->>'tokens')::int) AS tokens, count(*) AS items
FROM context_packs cp, jsonb_array_elements(cp.items_json) AS item
GROUP BY 1,2,3;

CREATE VIEW v_quality_by_release AS
SELECT d.project_id, d.release_id,
       count(*) AS drafts,
       count(*) FILTER (WHERE d.status = 'ACCEPTED') AS accepted,
       count(*) FILTER (WHERE d.status = 'REJECTED') AS rejected,
       count(*) FILTER (WHERE d.attempt > 1) AS revisions,
       sum(f.blockers) AS blocker_findings, sum(f.majors) AS major_findings
FROM drafts d
LEFT JOIN LATERAL (
  SELECT count(*) FILTER (WHERE severity = 'BLOCKER') AS blockers,
         count(*) FILTER (WHERE severity = 'MAJOR') AS majors
  FROM findings WHERE draft_id = d.id AND status <> 'DISMISSED_BY_USER') f ON true
GROUP BY 1,2;

CREATE VIEW v_budget_status AS
SELECT id, scope, project_id, parent_account_id, period, period_start, limit_usd, reserved_usd, spent_usd,
       limit_usd - reserved_usd - spent_usd AS available_usd,
       (reserved_usd + spent_usd) / NULLIF(limit_usd, 0) AS used_ratio
FROM budget_accounts;

CREATE VIEW v_stuck_work AS
SELECT 'run_lease_expired' AS problem, id::text AS ref, lease_expires_at AS since
FROM workflow_runs WHERE status = 'RUNNING' AND lease_expires_at < now()
UNION ALL
SELECT 'reservation_stale', id::text, created_at
FROM model_invocations WHERE status = 'RESERVED' AND created_at < now() - interval '10 minutes'
UNION ALL
SELECT 'slot_stale', slot_no::text, lease_expires_at  -- llm_slots chỉ dùng khi exp-worker chạy (15)
FROM llm_slots WHERE holder IS NOT NULL AND lease_expires_at < now()
UNION ALL
SELECT 'run_queued_long', id::text, created_at
FROM workflow_runs WHERE status = 'QUEUED' AND created_at < now() - interval '15 minutes';
```

Metric chưa có view vì phụ thuộc cấu trúc ở tài liệu khác: reader preference, continuation intent, style drift, thread retention (`11-evaluation-and-human-benchmark.md`); pass/reject/promotion/rollback rate (`10-experiment-versioning-and-promotion.md`). Recovery success = tỉ lệ run có `lease_epoch > 1` hoặc `resumed_from_run_id` kết thúc `SUCCEEDED`, truy vấn từ `v_run_summary`.

## 4. SLO và cảnh báo

Một người dùng, một máy; không có cam kết uptime. [PROPOSAL, chỉnh sau khi đo].

| SLI | Mục tiêu | Đo bằng | Cảnh báo |
|---|---|---|---|
| Canon commit từ draft còn BLOCKER mở | 0 | truy vấn bất biến | chặn release |
| Chương accepted bị mất sau crash | 0 | restore/crash test | chặn release |
| `spent_usd > limit_usd` | 0 | `v_budget_status` | banner UI |
| Lệnh gọi provider ngoài (trừ `mock`) không có `egress_events` ALLOW | 0 | join invocation với egress | chặn release |
| Run mồ côi được nhận lại | ≤ lease TTL + 60 s | `v_stuck_work` | `doctor` |
| Lệnh gọi thành công sau retry | ≥ 98% theo ngày [ASSUMPTION] | `v_provider_health` | banner khi < 90% |
| `OUTCOME_UNKNOWN` | < 0.5% lệnh | `v_provider_health` | xem lại timeout |
| API đọc p95 | < 500 ms | log `ms` | không |
| Cancel có hiệu lực | trước lệnh gọi kế tiếp | test | không |
| Tuổi backup mới nhất | ≤ 24 giờ (RPO) | file manifest | banner UI |
| Restore drill | mỗi tháng, ≤ 2 giờ (RTO); 0 hash được tham chiếu mà thiếu file | biên bản | nhắc khi > 35 ngày |
| Thời gian một chương p95 | đo baseline ở P2; gate G4 so ≤ 1.3x | `v_run_summary` | không |

Cảnh báo chỉ hiện trong UI và `doctor`; không gửi ra ngoài.

## 5. Mô hình chi phí

Toàn bộ mục này là **ước lượng** từ giá niêm yết và lượng token giả định; ledger sẽ thay thế. Giá ở `08-model-gateway-and-decision-interface.md`, mục 7.

### 5.1 Công thức

```
cost(call)   = (t_hit * P_hit + t_miss * P_miss + t_out * P_out) / 1e6        # P peak = 2 x off-peak
cost(chapter)= Σ cost(draft calls) + r * cost(revision round) + Σ cost(review, extract)
cost per accepted chapter = tổng cost mọi chapter đã thử / số chapter ACCEPTED
                          ≈ cost(chapter) / (1 - b)     # b = tỉ lệ bị bỏ sau khi đã tốn tiền
```

`r` = số vòng sửa trung bình (tối đa 2).

### 5.2 Bảng tính một chương (pipeline hiện tại, khoảng 4 cảnh)

Giả định token theo contract: writer 160k in / 36k out (`deepseek-flash`), judge 47k in / 4k out (`deepseek-v4-pro`).

| Kịch bản | Writer USD | Judge USD | Thêm | Tổng off-peak | Tổng peak |
|---|---|---|---|---|---|
| A. Không sửa, cache hit 0% | 0.0456 | 0.0389 | 0 | **0.085** | **0.169** |
| B. Không sửa, cache hit 50% input | 0.0338 | 0.0240 | 0 | 0.058 | 0.116 |
| C. A + 1 vòng sửa (writer 12k/8k, judge 12k/2.5k) | 0.0522 | 0.0518 | 0 | 0.104 | 0.208 |
| D. Pipeline đích: A + Extractor (15k/3k) + LiteraryReviewer (12k/2k), cùng pro | 0.0456 | 0.0389 | 0.0277 | 0.112 | 0.224 |

Cách tính A: writer `160000*0.15 + 36000*0.60 = 45600` → 0.0456; judge `47000*0.66 + 4000*1.98 = 38940` → 0.0389.

### 5.3 Quy mô lớn hơn

| Hạng mục | Off-peak | Peak | Ghi chú |
|---|---|---|---|
| 100 chương, kịch bản A | ~8.5 | ~17 | |
| 100 chương, kịch bản D, `b = 0.1` | ~12.5 | ~25 | |
| Trần 5 USD hiện tại mua được | ~59 chương (A), ~44 (D) | ~29 (A) | chưa tính study sách |
| Experiment 40 case ghép cặp (80 lần sinh chương) | ~7 | ~14 | giả định 1 case = 1 chương theo A |
| Judge pairwise 40 cặp, 2 thứ tự (14k in / 0.5k out, pro) | ~0.8 | ~1.6 | |
| 200 quyết định Jev, 2k token mỗi cái | ~0.02 | không có giá peak | chi phí không phải rào cản của Jev |
| Study một cuốn sách dài | chưa ước lượng | | phụ thuộc số chương; có budget đọc riêng |

Hệ quả: trần 5 USD không nuôi được Evolution; cần ngân sách experiment/evaluation riêng (OD-04: 20 USD/tháng đã chấp nhận ở mức thiết kế, chưa chi; `16-open-decisions.md`). Experiment lên lịch ngoài peak (peak = 08:00-11:00 và 13:00-17:00 giờ Việt Nam, thứ Hai đến thứ Sáu). Lịch hoãn dùng `workflow_runs.not_before` (04).

## 6. Budget nhiều tầng

```mermaid
flowchart TD
  GP["GLOBAL_PRODUCTION (mặc định 5 USD)"] --> PJ["PROJECT"]
  PJ --> RN["RUN"]
  RN --> CALL["lệnh gọi: reserve worst case"]
  GE["GLOBAL_EXPERIMENT"] --> ERN["RUN experiment"]
  GV["GLOBAL_EVALUATION"] --> VRN["RUN evaluation"]
```

| Tầng | Chặn khi | Kết quả |
|---|---|---|
| Per call | reserve > `budget.max_cost_usd` của task envelope | step `FAILED_FINAL`, `error_code=BUDGET_EXHAUSTED`, `error_detail_code=PER_CALL_LIMIT`; trần theo vai trò đến từ release, muốn nâng phải có release mới |
| RUN / PROJECT / GLOBAL | `spent + reserved + reserve > limit` (tài khoản cạn) | run `BLOCKED_BUDGET` |
| Ngân sách đọc sách | tài khoản RUN riêng cho study (thay `READ_SHARE`/`read_budget_usd`, `source/study.py:296`) | study dừng, báo phần chưa đọc |

- Reservation nguyên tử và SQL: 08, mục 8.
- Cảnh báo ở 80% mỗi tầng. Tăng limit là thao tác của owner, ghi `audit_events`; candidate và agent không đổi được.
- `BLOCKED_BUDGET` không terminal: nâng limit rồi `QUEUED` lại.
- `nie_exp` và `nie_eval` là database riêng: `GLOBAL_EXPERIMENT` nằm ở `nie_exp`, `GLOBAL_EVALUATION` nằm ở `nie_eval`, không có transaction chung với production. Role `nie_exp` chỉ đổi bộ đếm ngân sách qua hàm reserve/settle `SECURITY DEFINER`, không `UPDATE` trực tiếp (`09-evolution-engine.md`).
- **Rủi ro đã chấp nhận:** slot LLM và trần ngân sách global là theo từng database, không có giới hạn chung xuyên database. Lớp chặn chung là key riêng, giới hạn phía provider, và không chạy experiment hay `eval` cùng lúc với run production nặng.
- Đối soát hằng tháng: tổng ledger so với bảng điều khiển provider (owner làm tay); lệch > 5% thì điều tra [PROPOSAL].

Giảm chi phí theo thứ tự: validator deterministic trước review LLM → context pack theo tier thay vì gửi cả sách → cache artifact phân tích theo `(revision, prompt_version, model)` → đặt phần prompt ổn định lên đầu để trúng cache provider → chỉ dùng model mạnh ở review/extract.

## 7. Reliability

| Pattern | Cấu hình |
|---|---|
| Timeout | connect 10 s, read 300 s (`config.py:79`), Jev 10 s |
| Retry | một tầng ở gateway, tối đa 4 lần mỗi `(step_id, call_key, step_attempt)`, chỉ `PROVIDER_TIMEOUT`/`RATE_LIMIT`; policy egress được kiểm lại trước mỗi lần thử |
| Circuit breaker | theo `(provider, model)`, 5 lỗi liên tiếp, half-open sau 60 s |
| Bulkhead | 2 lệnh gọi production, 1 experiment: semaphore trong process; chuyển sang `llm_slots` khi `exp-worker` chạy |
| Lease + fencing | `lease_epoch` kiểm ở mọi lần ghi; heartbeat chỉ cho run đang thực thi (sửa D4: `workers/src/nie_worker/main.py:55-67`) |
| Checkpoint | mỗi step có artifact output; resume bỏ qua step `SUCCEEDED` |
| Idempotency | `workflow_steps.idempotency_key`, `(step_id, call_key, attempt_no)`, unique constraint của commit |
| Degradation | provider lỗi: dừng ở checkpoint, giữ draft, không commit dở |

| Sự cố | Phát hiện | Hành vi | Phục hồi |
|---|---|---|---|
| Provider ngừng | breaker mở | run `PAUSED` kèm `PROVIDER_TIMEOUT`/`RATE_LIMIT` [PROPOSAL] | owner hoặc scheduler đưa về `QUEUED` |
| Worker chết giữa lệnh gọi | lease hết hạn | reaper: invocation `OUTCOME_UNKNOWN`, run được nhận lại với epoch mới | chạy lại step; có thể tốn tiền hai lần, được ghi rõ |
| Worker cũ sống lại | epoch lệch | mọi ghi bị từ chối, log `run.lease_lost` | không cần |
| DB restart | lỗi kết nối | worker dừng step, không đổi trạng thái bằng bộ nhớ đệm | lease hết hạn, nhận lại |
| Đĩa đầy | lỗi ghi artifact | step lỗi trước khi ghi hàng DB trỏ tới artifact | dọn, resume |
| Laptop sleep/hibernate | lease và request đứt | như worker chết | tắt sleep khi chạy batch (owner chỉnh) |
| Hết tiền ở provider | 402 | `NEEDS_USER_INPUT`, run `WAITING_FOR_INPUT` | owner nạp tiền |

Thứ tự ghi bắt buộc: artifact (ghi file tạm, flush, rename theo sha256) **rồi mới** commit hàng DB trỏ tới nó.

## 8. Backup và restore (đề xuất, chưa chạy)

Mục tiêu: RPO 24 giờ, RTO 2 giờ, đích là **đĩa vật lý thứ hai**. Điều kiện: Docker daemon đang chạy (lúc kiểm máy 2026-12-10 thì không chạy). Không bao giờ chạy `docker compose down -v`; volume `pgdata` (`docker-compose.yml:49-50`, `122-123`) là toàn bộ dữ liệu.

| Gồm | Không gồm |
|---|---|
| `pg_dump` của `nie`, `nie_exp`, `nie_eval` (database nào đã tồn tại): canon, releases, experiments, kết quả holdout, ledger, audit | `.env`, API key |
| `data/originals` | cache, index tái tạo được |
| **Toàn bộ** kho artifact content-addressed của từng database (production, experiment, eval), chép tăng dần, trừ hash đã purge | file tạm chưa rename |
| Code, `prompts/`, `configs/`: git remote riêng tư | file holdout ngoài DB (backup riêng, mã hóa, cùng quy trình) |

Role `nie_owner`, `nie_app`, `nie_exp`, `nie_ctl`, `nie_eval` là global của cluster, không nằm trong `pg_dump`: tạo lại bằng script trong repo với mật khẩu từ `.env`, không dump globals (chứa hash mật khẩu). Bật mã hóa đĩa backup (BitLocker) [PROPOSAL].

### 8.1 Backup hằng ngày

```powershell
# PROPOSED - chưa chạy. pwsh 7.3+
$ErrorActionPreference = 'Stop'
$App    = Join-Path $HOME 'Documents\novel-intelligence-engine'
$Root   = 'E:\nie-backup'                        # placeholder: đĩa thứ hai
$Stamp  = Get-Date -Format 'yyyyMMdd-HHmmss'
$Snap   = Join-Path $Root "daily\$Stamp"
# kho artifact theo database; tên thư mục exp/eval là giả định (09 mục 7.1: volume riêng)
$Stores = @{ nie = 'data\artifacts'; nie_exp = 'data\artifacts-exp'; nie_eval = 'data\artifacts-eval' }
New-Item -ItemType Directory -Force -Path $Snap | Out-Null
Set-Location $App

function Assert-NieExit([string]$What) {
    if ($LASTEXITCODE -ne 0) { throw "$What failed with exit code $LASTEXITCODE" }
}
function Invoke-NieSql([string]$Db, [string]$Sql) {
    $Sql | docker compose exec -T postgres sh -c ('psql -U "$POSTGRES_USER" -d {0} -At -v ON_ERROR_STOP=1' -f $Db)
    Assert-NieExit "psql $Db"
}

$databases = Invoke-NieSql 'postgres' "SELECT datname FROM pg_database WHERE datname IN ('nie','nie_exp','nie_eval')"
foreach ($db in $databases) {
    # dump trong container rồi cp: không đẩy dữ liệu nhị phân qua pipeline PowerShell
    docker compose exec -T postgres sh -c ('pg_dump -U "$POSTGRES_USER" -d {0} -Fc -f /tmp/{0}.dump' -f $db)
    Assert-NieExit "pg_dump $db"
    docker compose cp "postgres:/tmp/$db.dump" "$Snap\$db.dump"
    Assert-NieExit "copy $db"

    # hash còn sống (chạy SAU dump), dùng để biết blob nào còn phải giữ; bảng artifacts có từ P2
    if ((Invoke-NieSql $db "SELECT to_regclass('public.artifacts') IS NOT NULL") -eq 't') {
        Invoke-NieSql $db "SELECT sha256 FROM artifacts WHERE purged_at IS NULL" |
            Set-Content "$Snap\artifacts-$db.txt"
    }
    $store = Join-Path $App $Stores[$db]
    if (Test-Path $store) {
        # content-addressed nên file không đổi: lần sau robocopy chỉ chép file mới
        robocopy $store (Join-Path $Root "blobs\$db") /E /R:2 /W:5 /NFL /NDL
        if ($LASTEXITCODE -ge 8) { throw "robocopy $db failed: $LASTEXITCODE" }   # 0-7 là thành công
    }
}

$originals = Join-Path $App 'data\originals'
robocopy $originals (Join-Path $Root 'originals') /E /R:2 /W:5 /NFL /NDL
if ($LASTEXITCODE -ge 8) { throw "robocopy originals failed: $LASTEXITCODE" }
Get-ChildItem $originals -File -Recurse |
    ForEach-Object { [IO.Path]::GetRelativePath($originals, $_.FullName) } |
    Set-Content "$Snap\originals.txt"

Get-ChildItem $Snap -File | Get-FileHash -Algorithm SHA256 |
    Select-Object Hash, @{n='File'; e={Split-Path $_.Path -Leaf}} |
    ConvertTo-Json | Set-Content "$Snap\manifest.json"
```

- Thứ tự dump DB rồi mới copy file an toàn vì artifact bất biến và được ghi trước hàng DB. Ngoại lệ là purge do revoke: không chạy đồng thời với backup.
- Giữ 14 bản ngày và 8 bản tuần [PROPOSAL]. Việc xóa bản cũ là xóa vĩnh viễn: script dọn tách riêng, owner xem danh sách trước khi bật.
- Sau khi xoay vòng snapshot, dọn `blobs` và `originals` về đúng tập được các snapshot còn giữ tham chiếu (script dưới), để nội dung đã purge hoặc bị thu hồi không nằm lại mãi. Runbook purge được phép xóa ngay hash tương ứng trong `blobs`.
- Lịch: Task Scheduler (`Register-ScheduledTask`), owner đăng ký. Không đăng ký tự động.

```powershell
# PROPOSED - chưa chạy. Mặc định chỉ liệt kê; -Delete mới xóa
param([switch]$Delete)
$ErrorActionPreference = 'Stop'
$Root  = 'E:\nie-backup'
$snaps = Get-ChildItem "$Root\daily", "$Root\weekly" -Directory -ErrorAction SilentlyContinue
if (-not $snaps) { throw 'no retained snapshot' }

$stale = @(
    foreach ($db in 'nie', 'nie_exp', 'nie_eval') {
        $lists = $snaps | ForEach-Object { Join-Path $_.FullName "artifacts-$db.txt" } | Where-Object { Test-Path $_ }
        if (-not $lists) { continue }
        $keep = [Collections.Generic.HashSet[string]]::new([string[]]@(Get-Content $lists))
        if ($keep.Count -eq 0) { continue }          # danh sách rỗng thì không xóa gì
        Get-ChildItem "$Root\blobs\$db" -File -Recurse | Where-Object { -not $keep.Contains($_.BaseName) }
    }
    $lists = $snaps | ForEach-Object { Join-Path $_.FullName 'originals.txt' } | Where-Object { Test-Path $_ }
    if ($lists) {
        $keep = [Collections.Generic.HashSet[string]]::new([string[]]@(Get-Content $lists), [StringComparer]::OrdinalIgnoreCase)
        if ($keep.Count -gt 0) {
            Get-ChildItem "$Root\originals" -File -Recurse |
                Where-Object { -not $keep.Contains([IO.Path]::GetRelativePath("$Root\originals", $_.FullName)) }
        }
    }
)
$stale.FullName
if ($Delete -and $stale) { $stale | Remove-Item }
```

### 8.2 Restore drill hằng tháng (database tạm, không đụng dữ liệu thật)

```powershell
# PROPOSED - chưa chạy
$ErrorActionPreference = 'Stop'
$Root = 'E:\nie-backup'
$Snap = "$Root\daily\<stamp>"
function Assert-NieExit([string]$What) {
    if ($LASTEXITCODE -ne 0) { throw "$What failed with exit code $LASTEXITCODE" }
}
function Invoke-NieSql([string]$Db, [string]$Sql) {
    $Sql | docker compose exec -T postgres sh -c ('psql -U "$POSTGRES_USER" -d {0} -At -v ON_ERROR_STOP=1' -f $Db)
    Assert-NieExit "psql $Db"
}

foreach ($dump in Get-ChildItem $Snap -Filter *.dump) {
    $src = $dump.BaseName
    $db  = "${src}_restore_check"
    docker compose cp $dump.FullName postgres:/tmp/restore.dump
    Assert-NieExit "copy $src"
    docker compose exec -T postgres sh -c ('createdb -U "$POSTGRES_USER" {0}' -f $db)
    Assert-NieExit "createdb $db"
    docker compose exec -T postgres sh -c ('pg_restore -U "$POSTGRES_USER" -d {0} --exit-on-error /tmp/restore.dump' -f $db)
    Assert-NieExit "pg_restore $db"

    # mọi hash được tham chiếu và chưa purge phải có file đúng hash
    if ((Invoke-NieSql $db "SELECT to_regclass('public.artifacts') IS NOT NULL") -eq 't') {
        $refs = Invoke-NieSql $db "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'public' AND column_name LIKE '%artifact_sha256'"
        $parts = @('SELECT sha256 AS sha FROM artifacts') +
            @($refs | ForEach-Object { $t, $c = $_ -split '\|'; "SELECT $c FROM $t WHERE $c IS NOT NULL" })
        $sql = "SELECT sha FROM ($($parts -join ' UNION ')) r WHERE sha NOT IN (SELECT sha256 FROM artifacts WHERE purged_at IS NOT NULL)"
        $bad = @(Invoke-NieSql $db $sql | Where-Object {
            $file = Join-Path $Root "blobs\$src\$_"
            -not (Test-Path $file) -or (Get-FileHash $file -Algorithm SHA256).Hash -ne $_
        })
        if ($bad) { throw "${src}: $($bad.Count) referenced artifact(s) missing or corrupt" }
    }
    # quy ước head_seq của nhánh fork phải khớp 04; kỳ vọng 0 hàng
    if ((Invoke-NieSql $db "SELECT to_regclass('public.canon_commits') IS NOT NULL") -eq 't') {
        $rows = Invoke-NieSql $db "SELECT b.id FROM canon_branches b LEFT JOIN canon_commits c ON c.branch_id = b.id GROUP BY b.id, b.head_seq HAVING b.head_seq <> coalesce(max(c.seq), b.fork_commit_seq, 0)"
        if ($rows) { throw "${src}: head_seq mismatch" }
    }
    docker compose exec -T postgres sh -c ('dropdb -U "$POSTGRES_USER" {0}' -f $db)
    Assert-NieExit "dropdb $db"
}
```

Kiểm thêm: số chương, số commit khớp bản ghi lúc backup; script tạo role chạy được trên cluster sạch và `nie_app` đăng nhập được. Nếu artifact được nén thì giải nén trước khi so hash. Ghi thời gian thực để so RTO.

### 8.3 Khôi phục thảm họa

1. Cài Docker Desktop, lấy code từ git remote, tạo `.env` mới (key mới nếu nghi lộ).
2. `docker compose up -d postgres`; chạy script tạo role `nie_owner`, `nie_app`, `nie_exp`, `nie_ctl`, `nie_eval` và các database.
3. `pg_restore` từng dump vào `nie`, `nie_exp`, `nie_eval` **rỗng**. Nếu database đã có dữ liệu, restore vào tên mới rồi đổi cấu hình; không ghi đè.
4. Copy `originals` vào `data/originals`, mỗi `blobs\<database>` về đúng kho của nó; không trộn các kho (`exp-worker` không được thấy artifact production hay holdout).
5. Áp lại các revoke xảy ra sau thời điểm backup (13, mục 13); cộng lại vào `holdout_evaluations` các lần `eval` chạy sau thời điểm backup.
6. `alembic upgrade head` cho từng database, kiểm `nie_app` đăng nhập được bằng chính chuỗi kết nối của `api`, chạy `doctor`, rồi mới bật `worker`.

Run đang dở trong dump sẽ có lease hết hạn: đưa về `PAUSED` trước khi bật worker để owner xem, tránh tự gọi lại provider [PROPOSAL].

## 9. Kế hoạch tài nguyên (16 GB)

Máy: i7-10610U 4C/8T, 15.6 GB RAM (4.8 GB trống lúc kiểm), không GPU rời, 169.7 GB trống trên C:. Số dưới là [ASSUMPTION], đo bằng `docker stats`.

| Thành phần | Trần đích | Compose hiện tại | Ghi chú |
|---|---|---|---|
| postgres | ≤ 2 GB | 2560m (`docker-compose.yml:52`) | `shared_buffers=512MB`, `max_connections=60` giữ nguyên |
| api | ≤ 0.8 GB | 768m (`:89`) | |
| worker | ≤ 1.5 GB | 2g (`:113`) | hạ xuống; parse EPUB lớn là đỉnh |
| exp-worker | ≤ 1 GB | chưa có | không chạy cùng production nặng |
| redis | 0 | 256m | bỏ (OD-07) |
| **Tổng container** | 4.3 GB (5.3 khi experiment) | 5.6 GB | cộng overhead Docker/WSL2 |

- Với 4.8 GB trống như lúc kiểm, bật cả stack là sát giới hạn: đóng bớt ứng dụng, hoặc đặt `memory=6GB` trong `.wslconfig` (owner chỉnh) [PROPOSAL].
- CPU không phải nút thắt (việc nặng ở provider); concurrency LLM 2.
- Đĩa: artifact request/response khoảng 1 MB mỗi chương trước nén; 1.000 chương ~1 GB. Nén gzip [PROPOSAL]. Retention 90 ngày.
- Host có Python 3.14.6 còn image dùng 3.13 (`Dockerfile:1`): CI/test chạy trong cùng phiên bản với image để tránh lệch.

## 10. Vận hành local

| Việc | Lệnh | Ghi chú |
|---|---|---|
| Khởi động | `docker compose up -d --build` | UI `http://127.0.0.1:8000/reader` |
| Chỉ hạ tầng khi dev | `.\scripts\dev.ps1 infra` | hiện gồm redis (`scripts/dev.ps1:13`), sửa khi bỏ |
| Trạng thái | `docker compose ps`, `/api/v1/health` | |
| Log | `docker compose logs -f worker` | JSON đã redact |
| Dừng | `docker compose stop` | worker có 90 s để dừng ở checkpoint (`docker-compose.yml:109`) |
| Test, lint | `.\scripts\dev.ps1 test`, `lint` | |
| Nâng cấp | backup → `stop worker` → build (build arg `code_commit`, `db_schema_head`) → `alembic upgrade head` cho mọi database → smoke → bật worker | migration expand/contract; rollback = image cũ, không downgrade DB phá hủy. Deploy tự tạo release (cấu hình hiện tại + commit/schema) và chuyển `stable` sau G0/G1; lệch code/schema chỉ ghi `repro_level` và cảnh báo (`10`) |
| Kiểm sức khỏe | `nie doctor` [PROPOSAL, chưa có] | `v_stuck_work`, budget, tuổi backup, đĩa trống, `data_policy.verified_at` |

Định kỳ: hằng ngày xem run lỗi và chi phí; hằng tuần `doctor`, dung lượng `data/`; hằng tháng restore drill, đối soát chi phí, soát giá và điều khoản provider, cập nhật dependency qua `uv lock`.

## 11. Ý tưởng kiểm thử

| Id | Test |
|---|---|
| OPS-T01 | Mọi view tạo được trên schema sau migration và chạy trên dữ liệu rỗng |
| OPS-T02 | Seed ledger cố định: `v_cost_per_accepted_chapter` cho đúng số, tính cả draft bị loại |
| OPS-T03 | Kill worker giữa chương: nhận lại trong lease TTL + 60 s, không commit đôi |
| OPS-T04 | Tính cost ở biên giờ 00:59:59 / 01:00:00 UTC và cuối tuần |
| OPS-T05 | Test log: mỗi event bắt buộc có đủ id; không chứa canary text |
| OPS-T06 | Restore drill tự động trên fixture synthetic: đủ ba database, mọi hash được tham chiếu và chưa purge đều có file đúng hash; role (gồm `nie_app`) tạo lại được trên cluster sạch |
| OPS-T07 | Đầy đĩa giả khi ghi artifact: không có hàng DB trỏ tới file thiếu |
| OPS-T08 | Dọn backup: blob còn được snapshot giữ lại tham chiếu thì không bị xóa; hash đã purge biến mất sau khi snapshot cuối tham chiếu nó bị xoay vòng |
| OPS-T09 | Reserve vượt trần mỗi lệnh → step `FAILED_FINAL` kèm `PER_CALL_LIMIT`; tài khoản cạn → run `BLOCKED_BUDGET` |

## Mở/Chưa xác minh

- OD-04 (ngân sách experiment/evaluation), OD-07 (bỏ Redis), OD-08 (trang metric là trang tĩnh; React hoãn tới khi cần): đã chấp nhận theo khuyến nghị (`16-open-decisions.md`); chưa có khoản tiền nào được chi.
- Mọi số chi phí, token, bộ nhớ, dung lượng artifact và SLO chưa được đo.
- Script PowerShell chưa chạy; cần chạy thử trên fixture trước khi dựa vào. Đĩa backup thứ hai chưa được xác nhận là có.
- `holidays_ref` cho giá peak và cách provider tính request vắt qua biên giờ chưa xác minh.
- Đường dẫn kho artifact của `exp-worker` và `eval` trong script backup là giả định, phải khớp compose khi tạo.
