# ADR-017: Workflow bền trên PostgreSQL với lease có fencing; bỏ Redis

Run và step được lưu trong PostgreSQL, giữ bằng lease có `lease_epoch`; mọi lần ghi của worker kiểm epoch.
Không thêm Temporal, Celery hay LangGraph; Redis bị loại, giới hạn đồng thời LLM dùng semaphore trong tiến trình, chuyển sang bảng `llm_slots` khi `exp-worker` chạy.
Mở rộng APP ADR-010.

**Status:** Proposed
**Date:** 2026-12-10

## Bối cảnh

- APP có `claim_run` bằng `FOR UPDATE SKIP LOCKED` (`writing/runner.py:40-69`), nhưng: heartbeat giữ sống run mồ côi (`workers/src/nie_worker/main.py:55-67`, D4); không fencing (`runner.py:79-125`, D7); không checkpoint theo bước ngoài scene draft.
- Redis chỉ được health check (`health.py:36-42`) nhưng readiness bắt buộc nó (`health.py:96`); semaphore trong ADR-010 chưa được viết.

## Phương án đã xét

PostgreSQL tự quản lý (chọn); Temporal; Celery/RQ/arq + Redis; LangGraph checkpointer. So sánh: `../02-repository-and-technology-decisions.md` mục T4, T5.

## Quyết định

1. `workflow_runs` (trạng thái, `lease_owner`, `lease_epoch`, `lease_expires_at`, `cancel_requested`, `release_id`, `budget_account_id`, `resumed_from_run_id`) và `workflow_steps` (`step_key`, `attempt`, `input_sha256`, `output_artifact_sha256`, `idempotency_key` unique).
2. Claim tăng `lease_epoch`. Heartbeat chỉ gia hạn **run đang thực thi**, theo `(run_id, lease_owner, lease_epoch)`.
3. Mọi ghi từ worker (step, draft, ledger, trạng thái, commit) có điều kiện epoch còn đúng; mất lease thì dừng, không ghi thêm. `workflow` hiện thực port `RunFence`/`StepCompletion` để `gateway` và `canon` kiểm epoch mà không import tầng trên.
4. Giới hạn đồng thời (hiện 2): semaphore trong tiến trình cho tới khi `exp-worker` chạy; sau đó `llm_slots(slot_no, holder, lease_expires_at)`, số hàng = giới hạn.
5. Trạng thái terminal không quay lại `RUNNING`; resume là run mới có `resumed_from_run_id`.
6. Chỉ `PROVIDER_TIMEOUT` và `RATE_LIMIT` được retry (backoff mũ, tối đa 4), tính theo `(step_id, call_key, step_attempt)`; `model_invocations.step_attempt` lưu lần chạy step.

Phác SQL:

```sql
-- claim slot
UPDATE llm_slots SET holder = :holder, lease_expires_at = now() + :ttl
WHERE slot_no = (SELECT slot_no FROM llm_slots
                 WHERE holder IS NULL OR lease_expires_at < now()
                 ORDER BY slot_no FOR UPDATE SKIP LOCKED LIMIT 1)
RETURNING slot_no;

-- guard for any worker write
SELECT 1 FROM workflow_runs
WHERE id = :run_id AND lease_owner = :me AND lease_epoch = :epoch AND status = 'RUNNING'
FOR SHARE;   -- 0 rows: raise LeaseLost, rollback
```

Máy trạng thái đầy đủ: `../12-workflow-state-machines.md`.

## Bất biến

1. Tại một thời điểm, chỉ epoch mới nhất của một run ghi được.
2. Một branch có tối đa một run "đang hoạt động" (partial unique index), kể cả run đang chờ người (`WAITING_FOR_INPUT`). Migration `0006` tạo `canon_branches` tối thiểu (một branch `main` mỗi project) nên khoá có hiệu lực từ P2.
3. Step đã `SUCCEEDED` không chạy lại cho cùng `idempotency_key`.
4. Lệnh gọi LLM không rõ kết quả được tính tiền theo số giữ chỗ (`OUTCOME_UNKNOWN`); side effect trong DB idempotent, còn chi phí vendor có thể lặp và được ghi nhận.

## Hệ quả

- Tự chịu trách nhiệm tính đúng của queue/lease.
- Bỏ một container và một dependency; đánh thức worker bằng poll (`worker_poll_seconds` hiện 2 s).
- Không thể đảm bảo exactly-once với vendor LLM vì API không có idempotency key đã xác minh.

## Test

- Kill worker giữa step; worker thứ hai nhận; worker cũ sống lại không ghi được gì.
- Handler lỗi khi DB mất: run được reclaim sau khi lease hết hạn (đúng kịch bản D4).
- Hai worker, 10 run, giới hạn slot 2 (khi bật `llm_slots`): không quá 2 call đồng thời.
- Bốn `RATE_LIMIT` làm run dừng, resume: step chạy lại với `step_attempt` mới và có đủ lượt.

## Điều kiện xem lại

Nhiều host; workflow cần fan-out/join động hoặc timer dài mà bảng step làm không gọn.

## Thay thế

APP ADR-010 phần Redis; mở rộng phần còn lại. Bổ sung APP ADR-008.

## Mở/Chưa xác minh

- OD-07: bỏ Redis.
- Định nghĩa "đang hoạt động" cho index ở bất biến 2: [PROPOSAL] mọi trạng thái không terminal, để run chờ duyệt vẫn giữ branch.
- Chưa tái hiện D4/D7 bằng thực thi.
