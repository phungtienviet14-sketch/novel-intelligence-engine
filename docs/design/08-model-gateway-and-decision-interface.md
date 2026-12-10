# 08. Model Gateway và Decision Interface

Tài liệu này quyết định: mọi lời gọi model đi qua một đường duy nhất (policy → slot → budget → call → settle → ledger), domain chỉ thấy port trung lập, DeepSeek là adapter sinh văn bản đầu tiên.
Quyết định có kiểu (typed decision) có ba provider thay được: `rules`, `llm_json`, `jev` (ADR-020; tắt mặc định, shadow trước). NIE tự tính abstention; không quyết định nào được ghi canon hay hạ mức BLOCKER.
Liên quan: `13-security-rights-and-data-flow.md` (egress), `14-observability-cost-and-operations.md` (chi phí, view), `07-agent-and-tool-contracts.md` (role), `04-domain-and-data-model.md` (schema).

## 1. Hiện trạng và đích

Đường dẫn tính từ `Documents\novel-intelligence-engine\packages\nie_core\`.

| Chủ đề | Hiện trạng [VERIFIED] | Đích |
|---|---|---|
| Port | `complete(model, messages, temperature, max_tokens)` trả text + 2 số token (`llm/types.py:37-53`) | `GenerationRequest` / `GenerationResult` đầy đủ |
| Model trả về | Ghi lại tên model đã yêu cầu, không phải tên provider trả (`llm/openai_compat.py:87`) | Lưu `model_returned` và `system_fingerprint` |
| `finish_reason` | Không đọc (`llm/openai_compat.py:74-82`) | Khác `stop` là lỗi, không nhận âm thầm |
| Usage thiếu | Tự ước lượng `len // 3` (`llm/openai_compat.py:83-86`) | Đánh dấu `usage_estimated`, tính theo mức đã reserve |
| Retry | 4 lần trong client (`llm/openai_compat.py:65-95`), runner thử lại cả chương 5 lần (`writing/runner.py:36-37`, `215-225`) | Một tầng retry cho mỗi loại lỗi |
| Budget | check → call → record, không reserve (`llm/budget.py:82-114`) | Reserve nguyên tử trước khi gọi (mục 8) |
| Giá | Hard-code giá peak, cache miss (`llm/pricing.py:14-19`) | Bảng giá trong provider profile |
| Tham số vendor | `thinking` gắn cứng; không tắt được việc gửi field vì `env_ignore_empty` (`llm/openai_compat.py:60-61`, `config.py:34`, `73-75`) | `thinking: enabled\|disabled\|omit` trong profile |
| Structured output | Gọi 2 lần, parse tự do, không validate schema (`writing/engine.py:160-187`) | JSON Schema, tối đa 1 repair, fail closed |
| Redis semaphore | Có trong kế hoạch, không có trong code (Redis chỉ cho health check) | `llm_slots` trong PostgreSQL (ADR-017) [OPEN OD-07] |

Giữ lại: `llm/mock.py` (mở rộng theo port mới), vòng lặp HTTP của `openai_compat.py` làm lõi adapter.

## 2. Phân lớp

```mermaid
flowchart TD
  D["writing, knowledge, evaluation, evolution"] --> G["gateway.ModelGateway"]
  D --> S["decisions.DecisionService"]
  S -->|"llm_json"| G
  S -->|"rules"| R["RulesDecisionProvider (local)"]
  S -->|"jev"| J["JevDecisionProvider"]
  J --> P["gateway.guarded_call"]
  G --> P
  P --> POL["policy: egress check"]
  P --> SL["llm_slots"]
  P --> BU["budget_accounts"]
  P --> LE["model_invocations, artifacts"]
  P --> A1["adapter: deepseek"]
  P --> A2["adapter: jev"]
  P --> A3["adapter: mock"]
  A1 --> V1["api.deepseek.com"]
  A2 --> V2["api.typesafe.ai"]
```

Quy tắc phụ thuộc (kiểm bằng import-linter):

1. Chỉ `gateway.adapters.*` và `decisions.adapters.*` được biết hostname hoặc định dạng wire của vendor.
2. `decisions` phụ thuộc `gateway` để dùng chung `guarded_call` [PROPOSAL; contract không cấm chiều này]. `gateway` không import `decisions`.
3. Domain không import adapter, SDK vendor hay thư viện mạng: `httpx`, `openai`, `anthropic`, `typesafe_sdk`, `requests`, `urllib.request`, `http.client`, `socket` đều nằm trong danh sách cấm ngoài adapter.
4. `evaluation` và `evolution` gọi cùng gateway, không có đường tắt.
5. `gateway` không import tầng trên (`releases`, `workflow`). Nó khai port `ReleaseRouteLookup` (`release_id` → `model_routing`, `decision`) và `RunFence` (cancel, lease của run); `application`/`worker` inject hiện thực.

## 3. Port interfaces

```python
class GenerationProvider(Protocol):
    def generate(self, request: GenerationRequest) -> GenerationResult: ...

class EmbeddingProvider(Protocol):          # khai báo, chưa triển khai (OD-09)
    def embed(self, request: EmbeddingRequest) -> EmbeddingResult: ...

class RerankerProvider(Protocol):           # khai báo, chưa triển khai
    def rerank(self, request: RerankRequest) -> RankedCandidates: ...

class DecisionProvider(Protocol):
    def decide(self, question: DecisionQuestion, state: DecisionState) -> TypedDecision: ...

# Nội bộ gateway: adapter chỉ dịch wire format. Không biết budget, quyền, retry, DB.
class ProviderAdapter(Protocol):
    provider_id: str
    is_local: bool                          # mock = True, không cần egress grant
    def capabilities(self, model: str) -> ModelCapabilities: ...
    def estimate_input_tokens(self, call: ProviderCall) -> int: ...   # cận trên
    def invoke(self, call: ProviderCall, *, timeout_s: float) -> RawResult: ...
    def normalize_error(self, exc: Exception) -> NieError: ...
```

`ModelGateway` hiện thực `GenerationProvider`; domain nhận nó qua dependency injection.

## 4. Kiểu request và result

```python
class SegmentKind(StrEnum):
    INSTRUCTION = "INSTRUCTION"             # do code/prompt bundle của NIE tạo
    UNTRUSTED_DATA = "UNTRUSTED_DATA"       # sách, import, brief dán vào, output của model

class DataClass(StrEnum):                   # định nghĩa: 13-security-rights-and-data-flow.md
    PUBLIC = auto(); OWNER_PRIVATE = auto(); UNPUBLISHED_DRAFT = auto(); LICENSED_SOURCE = auto()
    UNVERIFIED_SOURCE = auto(); READER_PII = auto(); SECRET = auto()

@dataclass(frozen=True)
class Segment:
    kind: SegmentKind
    message_role: Literal["system", "user", "assistant"]
    text: str
    data_class: DataClass
    source_ref: str | None = None           # passage_id, draft_id, artifact sha256

@dataclass(frozen=True)
class GenerationParams:
    max_tokens: int
    temperature: float | None = None        # vô hiệu khi thinking bật (DeepSeek)
    thinking: Literal["enabled", "disabled", "omit"] = "disabled"
    reasoning_effort: Literal["low", "high", "max"] | None = None

@dataclass(frozen=True)
class GenerationRequest:
    role: AgentRole                         # PLANNER..HYPOTHESIS_DESIGNER
    messages: tuple[Segment, ...]
    params: GenerationParams
    response_schema: str | None             # id JSON Schema trong prompt bundle
    data_class: DataClass                   # mức khai báo; gateway chỉ được nâng, không hạ
    source_revision_ids: tuple[UUID, ...]
    budget_account_id: UUID                 # lá của chuỗi budget
    idempotency_key: str                    # theo 07; lưu thành model_invocations.call_key
    release_id: str
    timeout_s: float
    project_id: UUID                        # NOT NULL; experiment/eval dùng project synthetic của dataset version
    step_id: UUID                           # 04: step_id NULL chỉ dành cho dòng legacy
    step_attempt: int                       # workflow_steps.attempt; phạm vi của trần retry (mục 9)
    max_cost_usd: Decimal                   # trần một lệnh gọi, từ budget.max_cost_usd của task (07)
    prompt_template_id: str = ""

@dataclass(frozen=True)
class Usage:
    tokens_in_hit: int
    tokens_in_miss: int
    tokens_out: int                         # gồm reasoning tokens nếu có
    estimated: bool                         # True khi provider không trả usage

@dataclass(frozen=True)
class GenerationResult:
    invocation_id: UUID
    text: str
    parsed: dict[str, Any] | None           # chỉ khác None khi đã qua schema
    finish_reason: str                      # chỉ trả về domain khi là "stop"
    usage: Usage
    cost_usd: Decimal
    model_returned: str
    latency_ms: int
    provider_request_id: str | None
```

`provider` và `model` không nằm trong request: gateway tra từ `model_routing[role]` của `release_id` (mục 12) qua port `ReleaseRouteLookup`. Domain không thể tự chọn vendor.

## 5. Pipeline của gateway

```mermaid
sequenceDiagram
  participant C as Caller
  participant G as ModelGateway
  participant P as policy
  participant DB as PostgreSQL
  participant A as Adapter
  C->>G: generate(request)
  G->>DB: lookup (step_id, call_key)
  G->>P: precheck egress (fail fast, before waiting for a slot)
  alt DENY
    P->>DB: insert egress_events DENY
    G-->>C: RIGHTS_DENIED
  end
  loop each attempt
    G->>DB: acquire llm_slot
    G->>P: check egress again (provider, classes, revisions, op)
    P->>DB: insert egress_events ALLOW or DENY
    alt DENY
      G->>DB: release llm_slot
      G-->>C: RIGHTS_DENIED
    end
    G->>DB: TX budget_reserve (budget chain + model_invocations RESERVED)
    G->>A: invoke (no DB transaction held)
    A-->>G: RawResult or error
    G->>DB: TX budget_settle, finalize invocation, store artifacts
    G->>DB: release llm_slot
  end
  G-->>C: GenerationResult or NieError
```

Policy được đánh giá lại **sau khi lấy được slot và trước mọi lần thử** (kể cả retry và repair), nên grant bị thu hồi trong lúc chờ slot hoặc backoff chặn đúng lần gửi kế tiếp. Với runtime `EXPERIMENT`/`EVALUATION`, lần kiểm này đòi thêm op `BENCHMARK_USE` trên project synthetic của dataset version (`13-security-rights-and-data-flow.md`).

Invariants:

- **GW-01** Không có byte nào rời máy nếu chưa có hàng `egress_events` ALLOW. Lỗi khi đánh giá policy = DENY.
- **GW-02** Hàng `model_invocations` ở trạng thái `RESERVED` được commit **trước** khi mở kết nối HTTP. Crash giữa chừng vẫn để lại dấu vết và tiền vẫn bị giữ.
- **GW-03** Không giữ DB transaction trong lúc chờ provider.
- **GW-04** Gateway không tin `source_revision_ids` của caller: hợp thêm mọi revision gắn với project (xem 13, mục 3).
- **GW-05** `finish_reason != "stop"` không bao giờ trả về domain như kết quả hợp lệ.
- **GW-06** Request/response artifact ghi vào `data/artifacts/<sha256>` (local). Header `Authorization` không bao giờ nằm trong artifact.
- **GW-07** Một lần thử = một hàng invocation (`attempt_no`), kể cả repair.
- **GW-08** `(step_id, call_key)` đã có hàng `OK` và artifact còn: trả lại kết quả cũ, không gọi lại. Mọi lệnh gọi, kể cả eval, judge, `HypothesisDesigner` và decision, đều thuộc một step của một run (run kind `EXPERIMENT` hoặc `EVALUATION` khi không phải production) và một project.

Cột ledger (`call_key`, `step_attempt`, `error_code`, `error_detail_code`, `usage_estimated`, `system_fingerprint`, `price_window`, `provider_request_id`, `settled_at`), unique `(step_id, call_key, attempt_no)` và danh sách cột được UPDATE: `04-domain-and-data-model.md` mục 4.8 và 5.

## 6. Provider profile

`configs/providers/<provider_id>.yaml`. Hash của file đi vào release manifest (`provider_profile_sha256`, theo `provider_id`). Không chứa secret; key đọc từ env theo runtime. Ví dụ chỉ dùng placeholder:

```yaml
provider_id: example-llm
adapter: openai_chat                 # openai_chat | jev_systemone | mock
base_url: https://api.example.invalid
api_key_env:
  PRODUCTION: NIE_PROD_EXAMPLE_API_KEY
  EXPERIMENT: NIE_EXP_EXAMPLE_API_KEY
  EVALUATION: NIE_EVAL_EXAMPLE_API_KEY
enabled: false                       # owner phải bật
models:
  "<model-id>":
    context_tokens: <int>
    max_output_tokens: <int>
    prices_usd_per_mtok:
      off_peak: { input_hit: <num>, input_miss: <num>, output: <num> }
      peak:     { input_hit: <num>, input_miss: <num>, output: <num> }
peak_windows:
  timezone: UTC
  weekdays: [mon, tue, wed, thu, fri]
  ranges: [["01:00", "04:00"], ["06:00", "10:00"]]
  holidays_ref: <file-or-null>       # null: coi ngày lễ là peak (bảo thủ)
capabilities:
  structured_output: json_object     # none | json_object | json_schema
  seed: false
  usage_cache_fields: true
limits:
  connect_timeout_s: 10
  read_timeout_s: 300
data_policy:
  region: "<country>"
  retention: "<text or NOT_VERIFIED>"
  trains_on_api_data: "<yes|no|NOT_VERIFIED>"
  verified_at: "YYYY-MM-DD"
  urls: ["<policy-url>"]
```

Profile thiếu giá cho một model: gateway từ chối lệnh gọi (giữ hành vi `llm/pricing.py:34-36`). Biến override `NIE_LLM_PRICE_IN/OUT` hiện áp cho mọi model kể cả judge (`llm/pricing.py:28-29`) và bị bỏ.

## 7. Adapter DeepSeek

Nguồn truy cập 2026-12-10: [pricing](https://api-docs.deepseek.com/quick_start/pricing), [chat completion](https://api-docs.deepseek.com/api/create-chat-completion), [error codes](https://api-docs.deepseek.com/quick_start/error_codes), [JSON mode](https://api-docs.deepseek.com/guides/json_mode), [KV cache](https://api-docs.deepseek.com/guides/kv_cache), [rate limit](https://api-docs.deepseek.com/quick_start/rate_limit). Chưa gọi thử API nào.

| Điểm | Quy định của adapter | Nhãn |
|---|---|---|
| Endpoint | `POST {base_url}/chat/completions`, `Authorization: Bearer` | [VERIFIED] code `llm/openai_compat.py:39`, `62` |
| Model | `deepseek-flash`, `deepseek-v4-pro`. Là alias di động: lưu `model` + `system_fingerprint` của response | [VERIFIED] docs; việc `model` trả về có kèm version hay không: chưa xác minh |
| Thinking | Mặc định **bật** phía provider, khi bật thì `temperature` vô tác dụng. Adapter luôn gửi tường minh `thinking: {"type": "disabled"}` trừ khi profile ghi khác | [VERIFIED] docs |
| `max_tokens` | Luôn gửi (mặc định phía provider 8K non-thinking, 64K thinking) | [VERIFIED] docs |
| Structured output | Chỉ `response_format: {"type":"json_object"}`, không có `json_schema`. Prompt phải chứa chữ "json" và một ví dụ; có thể trả toàn khoảng trắng | [VERIFIED] docs |
| Strict tool calls | Beta (`/beta`). Không dùng trong v1 | [PROPOSAL] |
| Seed | Không có tham số `seed` trong trang API → không có mức tái lập `EXACT` cho LLM | [VERIFIED] docs |
| `finish_reason` | `stop` OK; `length`, `content_filter`, `tool_calls`, `insufficient_system_resource`, `aborted` là lỗi | [VERIFIED] docs |
| Usage | `prompt_cache_hit_tokens` → `tokens_in_hit`; `prompt_cache_miss_tokens` → `tokens_in_miss`; `completion_tokens` → `tokens_out`; lưu thêm `completion_tokens_details.reasoning_tokens` | [VERIFIED] docs |
| Cache | Tự động theo prefix, best-effort. Prompt bundle đặt phần ổn định (system, invariants) lên đầu | [VERIFIED] docs / [PROPOSAL] |
| `user_id` | Gửi HMAC(local_salt, project_id), không chứa thông tin riêng; mục đích tách cache theo project | [PROPOSAL] |
| Giữ kết nối | Request chưa bắt đầu sau 10 phút bị đóng; parser bỏ qua dòng keep-alive | [VERIFIED] docs |
| Concurrency phía provider | 2500 (flash), 500 (pro); NIE dùng 2 nên không phải ràng buộc | [VERIFIED] docs |
| HTTP client | `follow_redirects=False`, TLS verify bật, host phải khớp profile | [PROPOSAL] |
| Làm sạch text | `clean_model_text` giữ nguyên nhưng chuyển ra khỏi adapter (hiện `llm/openai_compat.py:14`, `76` import từ `writing`, ngược chiều phụ thuộc) | [VERIFIED] |

Giá USD / 1M token, off-peak / peak [VERIFIED từ trang pricing; có thể đổi]:

| Model | Input cache hit | Input cache miss | Output |
|---|---|---|---|
| `deepseek-flash` | 0.003 / 0.006 | 0.15 / 0.30 | 0.60 / 1.20 |
| `deepseek-v4-pro` | 0.022 / 0.044 | 0.66 / 1.32 | 1.98 / 3.96 |

Peak: 01:00-04:00 và 06:00-10:00 UTC, thứ Hai đến thứ Sáu, trừ ngày lễ Trung Quốc (08:00-11:00 và 13:00-17:00 giờ Việt Nam). Provider tính giá theo mốc đầu hay cuối request: chưa xác minh; ledger dùng giờ bắt đầu [ASSUMPTION].

## 8. Concurrency slot và budget reservation

### 8.1 Slot toàn cục

```sql
-- lấy slot (transaction ngắn)
UPDATE llm_slots SET holder = :holder, lease_expires_at = now() + make_interval(secs => :ttl)
WHERE slot_no = (
  SELECT slot_no FROM llm_slots
  WHERE holder IS NULL OR lease_expires_at < now()
  ORDER BY slot_no
  FOR UPDATE SKIP LOCKED
  LIMIT 1)
RETURNING slot_no;
-- 0 hàng: chờ có jitter, vẫn kiểm tra cancel và lease của run (port RunFence)
-- trả slot: UPDATE llm_slots SET holder=NULL, lease_expires_at=NULL WHERE slot_no=:n AND holder=:holder;
```

`ttl = read_timeout_s + 60`. Số hàng = giới hạn concurrency (hiện 2, `config.py:48`). Hoãn được: khi chỉ có một worker process (trước khi `exp-worker` chạy), semaphore trong process là đủ (`15-implementation-roadmap.md`). `llm_slots` nằm trong từng database, nên `nie`, `nie_exp` và `nie_eval` có ba bảng riêng: "toàn cục" chỉ đúng trong một database. Cấu hình production 2, experiment 1, eval 1, và không chạy experiment hay eval nặng cùng lúc với production.

### 8.2 Ước lượng cận trên

```
est_in  = Σ (ceil(utf8_bytes(segment) / 2) + 16)
reserve = (est_in * P_in_miss_peak + max_tokens * P_out_peak) / 1e6
```

Luôn dùng giá peak và cache miss. Hệ số bytes/2 là [ASSUMPTION] cố ý cao cho tiếng Việt và tiếng Trung; hiệu chỉnh bằng tỉ lệ `actual / est` trong ledger. Nếu `actual > reserve` thì vẫn ghi đúng số thực và cảnh báo `ESTIMATE_EXCEEDED`.

### 8.3 Reserve, settle, reaper

Bảng `budget_accounts` định nghĩa ở `04-domain-and-data-model.md` mục 4.8; cột `parent_account_id` biểu diễn chuỗi RUN → PROJECT → GLOBAL_*, `period` và `period_start` phân kỳ.

Reserve và settle được đóng gói thành hàm `SECURITY DEFINER` `budget_reserve` và `budget_settle` (chủ hàm `nie_owner`, cố định `search_path`), có trong cả ba database vì dùng chung Alembic schema. Role runtime không `UPDATE` trực tiếp `budget_accounts` và không tự `INSERT` hàng ledger (grant ở `09-evolution-engine.md` mục 7.2): `budget_reserve` khóa chuỗi, kiểm trần và chèn hàng `RESERVED`; `budget_settle` chỉ settle đúng hàng đó, đúng một lần, với `cost >= 0`. SQL dưới đây là thân của hai hàm.

```sql
-- budget_reserve
BEGIN;
WITH RECURSIVE chain AS (
  SELECT id, parent_account_id FROM budget_accounts WHERE id = :leaf_id
  UNION ALL
  SELECT p.id, p.parent_account_id FROM budget_accounts p
  JOIN chain c ON p.id = c.parent_account_id)
SELECT b.id FROM budget_accounts b
WHERE b.id IN (SELECT id FROM chain)
ORDER BY b.id FOR UPDATE;                  -- khóa theo thứ tự cố định, tránh deadlock
-- :ids = kết quả trên
UPDATE budget_accounts SET reserved_usd = reserved_usd + :reserve
WHERE id = ANY(:ids)
  AND NOT EXISTS (SELECT 1 FROM budget_accounts x
                  WHERE x.id = ANY(:ids)
                    AND x.spent_usd + x.reserved_usd + :reserve > x.limit_usd)
RETURNING id;
-- rowcount <> số phần tử của :ids → ROLLBACK, BUDGET_EXHAUSTED
INSERT INTO model_invocations (id, step_id, step_attempt, call_key, attempt_no, status, reserved_usd,
       budget_account_id, egress_event_id /* , ... */)
VALUES (:inv, :step, :step_attempt, :call_key, :attempt, 'RESERVED', :reserve, :leaf_id, :egress /* , ... */);
COMMIT;

-- budget_settle (gateway ghi các cột kết quả khác khi hàng còn RESERVED, cùng transaction)
BEGIN;
UPDATE model_invocations
SET status = :status, cost_usd = :cost, settled_at = now() /* usage, model_returned, ... */
WHERE id = :inv AND status = 'RESERVED'
RETURNING reserved_usd;                    -- 0 hàng: reaper đã xử lý, đi nhánh reconcile muộn
-- khóa chuỗi theo cùng thứ tự như trên
UPDATE budget_accounts
SET reserved_usd = reserved_usd - :reserved, spent_usd = spent_usd + :cost
WHERE id = ANY(:ids);
COMMIT;
```

Quy tắc settle:

| Tình huống | `status` | `cost_usd` |
|---|---|---|
| Response hợp lệ có usage | `OK` | tính từ usage |
| 200 hợp lệ nhưng thiếu usage | `OK`, `usage_estimated = true` | = `reserved_usd` |
| 200 nhưng body hỏng, không đọc được | `ERROR` | = `reserved_usd` |
| Lỗi chắc chắn không tính tiền (không kết nối được, 400, 401, 402, 422, 429) | `ERROR` | 0 [ASSUMPTION: provider không tính phí các mã này] |
| Read timeout, mất kết nối sau khi gửi, 5xx | `OUTCOME_UNKNOWN` | = `reserved_usd` |
| Reaper: `RESERVED` quá `read_timeout_s + 120` | `OUTCOME_UNKNOWN` | = `reserved_usd` |

Trần một lệnh gọi: nếu `reserve > max_cost_usd` của task thì từ chối trước khi reserve, `BUDGET_EXHAUSTED` detail `PER_CALL_LIMIT`, step `FAILED_FINAL` (nâng trần cần release hoặc task mới, resume không giúp). Account trong chuỗi hết tiền là trường hợp khác: run `BLOCKED_BUDGET`.

Reconcile muộn (response về sau khi reaper đã settle): đổi sang `OK`, `spent_usd += cost - reserved_usd` trong cùng transaction [PROPOSAL].

- **BUD-01** `spent_usd + reserved_usd <= limit_usd` đúng sau mọi lần reserve, với mọi account trong chuỗi.
- **BUD-02** Mỗi hàng `RESERVED` được settle đúng một lần.
- **BUD-03** Không lệnh gọi provider nào thiếu `budget_account_id` (mock: giá 0, vẫn ghi ledger).

## 9. Chuẩn hóa lỗi, retry, circuit breaker

Chỉ dùng 9 error code của contract; chi tiết nằm ở `error_detail_code`.

| Nguồn lỗi | `error_code` | detail | Retry |
|---|---|---|---|
| Không kết nối, read timeout | `PROVIDER_TIMEOUT` | `CONNECT`, `READ` | có |
| HTTP 408, 500, 502, 504 | `PROVIDER_TIMEOUT` | `PROVIDER_5XX` | có |
| HTTP 429, 503, 529 | `RATE_LIMIT` | `OVERLOADED` cho 503/529 | có |
| `finish_reason=insufficient_system_resource` / `aborted` | `RATE_LIMIT` / `PROVIDER_TIMEOUT` | giữ giá trị gốc | có |
| 401, 403 | `NEEDS_USER_INPUT` | `BAD_CREDENTIAL` | không |
| 402 | `NEEDS_USER_INPUT` | `PROVIDER_BALANCE` (khác budget của NIE) | không |
| 400, 404, 413, 415, 422 | `INTERNAL_DEFECT` | HTTP status | không |
| JSON hỏng, rỗng, sai schema sau repair | `INVALID_SCHEMA` | | không |
| `finish_reason=length` | `SEMANTIC_INVALID` | `TRUNCATED` | không (đổi `max_tokens` là quyết định của workflow) |
| `finish_reason=content_filter` | `SEMANTIC_INVALID` | `CONTENT_FILTER` | không |
| Reserve thất bại vì account hết tiền | `BUDGET_EXHAUSTED` | scope bị chặn | không (run `BLOCKED_BUDGET`) |
| Reserve vượt trần một lệnh gọi | `BUDGET_EXHAUSTED` | `PER_CALL_LIMIT` | không (step `FAILED_FINAL`) |
| Policy DENY | `RIGHTS_DENIED` | reason code ở 13 | không |

Retry:

- Tối đa 4 lần thử cho một `(step_id, call_key, step_attempt)` [diễn giải của "max 4"], đếm theo hàng `model_invocations`; resume tăng `step_attempt` nên có 4 lần mới, còn `attempt_no` vẫn tăng tiếp. Chờ `min(60, 2^n) * uniform(0.5, 1.5)` giây, tôn trọng `Retry-After` nếu có.
- Mỗi lần thử reserve và settle riêng; trả slot trong lúc chờ.
- Retry transport chỉ ở gateway. Workflow không retry lại `PROVIDER_TIMEOUT`/`RATE_LIMIT` ngay; nó đưa step về trạng thái theo `12-workflow-state-machines.md`.
- Không lưu hay log body lỗi nguyên văn (có thể chứa lại nội dung gửi đi).

Circuit breaker [PROPOSAL]: khóa theo `(provider, model)`, trong process. Mở sau 5 lỗi transient liên tiếp; 60 s sau cho 1 probe (half-open). Khi mở: trả `PROVIDER_TIMEOUT` detail `CIRCUIT_OPEN` mà không reserve.

## 10. Structured output

1. Schema (JSON Schema 2020-12) là file trong prompt bundle, tham chiếu bằng id.
2. Parse đúng một object JSON; validate bằng code, `additionalProperties: false` nơi hợp lệ.
3. Sai: **đúng một** repair attempt. Output hỏng được gửi lại dưới dạng `UNTRUSTED_DATA` kèm đường dẫn lỗi schema (không kèm giá trị).
4. Vẫn sai: `INVALID_SCHEMA`. Không có giá trị mặc định rỗng. Với reviewer/validator, lỗi này tạo finding `BLOCKER` (ADR-015), thay cho hành vi fail-open ở `writing/engine.py:379-393`: `detector_id = review.schema_invalid` (reviewer không gọi được: `review.unavailable`). Hai finding hạ tầng này không dismiss được, chỉ đóng khi review chạy lại thành công (`06-narrative-memory-and-canon.md`).
5. Schema hợp lệ không có nghĩa nội dung đúng. Kiểm tra ngữ nghĩa (quote có thật, id tồn tại, số thứ tự trong dải) thuộc domain và trả `SEMANTIC_INVALID`.

## 11. Role và tham số khởi đầu

Giữ hành vi hiện tại làm baseline [PROPOSAL]; giá trị thật nằm trong release manifest.

| Role | Model khởi đầu | temperature / max_tokens | Ghi chú nguồn |
|---|---|---|---|
| Planner | `deepseek-flash` | 0.8 / 10000 | plan hiện tại, `writing/engine.py:277-278` |
| Writer | `deepseek-flash` | 0.95 và 0.75 / 4000; sửa 0.7 / 12000 | `writing/engine.py:297-306`, `411-412` |
| Editor | `deepseek-flash` | 0.4 / 4000 | `writing/engine.py:352-353` |
| ContinuityReviewer | `deepseek-v4-pro` | 0.1 / 2500 | `writing/engine.py:384-385` |
| LiteraryReviewer | `deepseek-v4-pro` | 0.2 / 1500 | role mới; temperature theo judge chọn cặp `writing/engine.py:327` |
| Extractor | `deepseek-v4-pro` | 0.1 / 4000 | role mới; khác model Writer (contract mục 10) |
| HypothesisDesigner | `deepseek-v4-pro` | 0.5 / 4000 | role mới; chỉ runtime EXPERIMENT |

## 12. Routing policy

Thứ tự quyết định, hoàn toàn deterministic:

1. Việc làm được bằng code (schema, thời gian, số học, quyền, đối chiếu quote) không gọi model.
2. Phân loại có biên: `DecisionService` theo `decision.provider` của release.
3. Sinh văn bản/suy luận mở: `model_routing[role] = {provider, model, params}` của `release_id`.

Ràng buộc:

- **RT-01** Không có fallback âm thầm sang provider hoặc model khác. Fallback chỉ tồn tại khi release liệt kê rõ, và vẫn qua policy riêng cho provider đó.
- **RT-02** Provider trong `model_routing` phải nằm trong allowlist của owner; candidate không thêm được provider mới.
- **RT-03** Manifest bị cảnh báo khi ContinuityReviewer, Extractor hoặc LiteraryReviewer trùng model với Writer.
- **RT-04** `model_returned` khác giá trị đã thấy của release: đánh dấu `DRIFTED`, yêu cầu chạy lại regression (`10-experiment-versioning-and-promotion.md`).
- **RT-05** Việc không khẩn (experiment, study sách) có thể hoãn tới off-peak; production tương tác không bị hoãn.
- Model thứ hai khác họ cho judge: [OPEN OD-05].

## 13. Decision interface

### 13.1 Kiểu

```python
class DecisionTask(StrEnum):
    FINDING_SEVERITY = "FINDING_SEVERITY"
    TAXONOMY_CLASSIFICATION = "TAXONOMY_CLASSIFICATION"
    ESCALATION_ROUTING = "ESCALATION_ROUTING"

@dataclass(frozen=True)
class DecisionQuestion:
    question_id: str                        # ổn định theo rubric
    task: DecisionTask
    type: Literal["boolean", "choice", "score"]
    instructions: str
    options: Mapping[str, str]              # choice: label → mô tả; boolean: "true"/"false"
    levels: tuple[str, ...]                 # score: 1..10 mức, index từ 0
    rubric_version: str

@dataclass(frozen=True)
class DecisionState:
    segments: tuple[Segment, ...]           # tối thiểu cần thiết
    language: str
    source_revision_ids: tuple[UUID, ...]
    project_id: UUID
    task_id: str
    step_id: UUID | None
    budget_account_id: UUID
    release_id: str
```

`TypedDecision` theo `specs/typed-decision.v2.schema.json`: `schema_version "2.0"`, `decision_id`, `task_id`, `question_id`, `rubric_version`, `input_sha256`, `provider`, `model_version`, `outcome`, `probabilities` (hoặc null), `confidence`, `confidence_kind`, `shadow`, tùy chọn `calibration_profile`, `rationale_ref`. `outcome` kiểu `score` kèm `scale {min, max}`; `abstain` có `value = null` và `reason`:

| `reason` | Khi |
|---|---|
| `LOW_CONFIDENCE` | rơi vào dải abstain |
| `PROVIDER_ERROR` | lỗi transport/HTTP |
| `VERSION_MISMATCH` | model trả về lệch version đã pin, hoặc model/rubric version lệch profile |
| `INVALID_SCHEMA` | response không đúng schema |
| `TASK_NOT_ALLOWED` | task/nhãn ngoài allowlist |
| `NO_RULE_MATCH` | `rules` không có luật khớp |
| `UNCALIBRATED` | ngôn ngữ hoặc rubric chưa calibrate |
| `INPUT_TRUNCATED` | state bị cắt |
| `MODEL_ABSTAINED` | model chọn nhãn `OTHER`/`ABSTAIN` |
| `POLICY_DENIED` | egress bị từ chối |
| `BUDGET_EXHAUSTED` | reserve thất bại |

Danh sách cấm: phát hiện mâu thuẫn/timeline/số học, quyết định canon, phán xét văn chương, quyền hạn. `DecisionTask` là enum đóng nên các việc này không biểu diễn được.

### 13.2 `RulesDecisionProvider`

- Bảng luật versioned (YAML): `(taxonomy_code, source, genre) → severity`; luật escalation theo số BLOCKER mở, số vòng sửa, chi phí còn lại.
- Không khớp luật: `abstain` (`NO_RULE_MATCH`). `confidence = null`, `confidence_kind = NONE`, `probabilities = null`.
- `model_version = "rules@" + sha256(file)[:12]`. Chi phí 0, tái lập `EXACT`. Là provider mặc định và baseline so sánh.

### 13.3 `LlmJsonDecisionProvider`

- Gọi `ModelGateway` với `response_schema` là enum nhãn cộng nhãn `ABSTAIN`.
- Không dùng độ tự tin tự khai của LLM làm xác suất: `confidence = null`, `confidence_kind = NONE`, `probabilities = null`. Có thể lấy phiếu N=3 để có tỉ lệ phiếu [PROPOSAL], tính là chi phí riêng.
- Nhãn `ABSTAIN`: `abstain` (`MODEL_ABSTAINED`). Schema hỏng sau repair: `abstain` (`INVALID_SCHEMA`).

### 13.4 `JevDecisionProvider`

Nguồn: [OpenAPI](https://api.typesafe.ai/openapi.json), [API docs](https://docs.typesafe.ai/api), [errors](https://docs.typesafe.ai/api/errors.md), [models](https://docs.typesafe.ai/models), [confidence](https://docs.typesafe.ai/confidence.md) (truy cập 2026-12-10, đọc qua công cụ tóm tắt; chưa gọi thử).

Request: `POST https://api.typesafe.ai/v1/systemone`, `Authorization: Bearer <key từ env>`.

```json
{
  "model": "jev-1.14.0",
  "state": {
    "finding_summary": "<tóm tắt finding do NIE tạo>",
    "excerpt": "<đoạn trích tối thiểu, chỉ khi egress cho phép>"
  },
  "questions": {
    "taxonomy_v1": {
      "type": "choice",
      "instructions": "Phân loại finding theo đúng một nhãn.",
      "criteria": {
        "PACING": "nhịp kể quá nhanh hoặc quá chậm",
        "POV_SLIP": "đổi ngôi kể ngoài ý muốn",
        "REPETITION": "lặp ý hoặc lặp cụm từ",
        "OTHER": "không thuộc nhãn nào ở trên"
      }
    }
  }
}
```

Mapping request:

| NIE | Jev |
|---|---|
| `type=boolean` | `type: "noul"`, `instructions`, `criteria: {"true": ..., "false": ...}` (tùy chọn) |
| `type=choice`, `options` | `type: "choice"`, `criteria`: object nhãn → mô tả, 1..255 nhãn (bắt buộc) |
| `type=score`, `levels` | `type: "score"`, `criteria`: mảng 1..10 mức, vị trí = điểm từ 0 (bắt buộc) |
| `DecisionState.segments` | `state`: string, object hoặc array |
| profile | `model` = id đã pin `jev-1.14.0`; **không** dùng `jev-latest`/`jev-preview` |
| không dùng | `box`, `assets`, header `TypeSafe-Danger-Zone-Images`, `TypeSafe-Danger-Zone-Long-Context` |

Một câu hỏi mỗi request trong giai đoạn đo [PROPOSAL]. Vì vendor ghi nhận model nghiêng về lựa chọn đầu, adapter hoán vị thứ tự `criteria` của `choice` theo `input_sha256` và lưu hoán vị; calibration đo trên đúng cơ chế đó.

Response (ví dụ cấu trúc, số minh họa):

```json
{
  "model": "jev-1.14.0",
  "answers": {
    "taxonomy_v1": {"type": "choice", "choice": "POV_SLIP", "confidence": 0.62,
                    "probabilities": {"PACING": 0.08, "POV_SLIP": 0.71,
                                      "REPETITION": 0.12, "OTHER": 0.09}}
  },
  "usage": {"input_tokens": 410, "output_tokens": 0}
}
```

| Answer Jev | `outcome` | `probabilities` | `confidence` |
|---|---|---|---|
| `{type:"noul", noul:p}` | `boolean` true nếu `p >= T_hi`, false nếu `p <= T_lo`, ngược lại `abstain` | `{"true": p, "false": 1-p}` | NIE tính `abs(2p-1)` (Jev không trả) |
| `{type:"choice", choice, confidence, probabilities}` | `choice` hoặc `abstain` theo mục 14 | nguyên văn | nguyên văn |
| `{type:"score", score, confidence, legend, probabilities}` | `score` (có thể là số lẻ, trung bình theo xác suất) hoặc `abstain` | nguyên văn | nguyên văn |

`confidence_kind = CONCENTRATION`; `score` có `scale = {min: 0, max: số mức - 1}`. `model` → `model_version`; khác id đã pin thì kết quả thành `abstain` (`VERSION_MISMATCH`) và cảnh báo drift. `cost_usd = input_tokens * 0.042 / 1e6` (output miễn phí).

Lỗi: 400 (gồm `max_tokens_exceeded`), 413, 415, 422 → `INTERNAL_DEFECT`; 401 → `NEEDS_USER_INPUT`; 429, 529 → `RATE_LIMIT` (retry). Body 422 có thể chứa field `input` (echo nội dung): không log. Timeout phía server không được tài liệu hóa; client timeout 10 s [PROPOSAL]. API không có idempotency key, seed, temperature, nên tái lập tối đa là `EVIDENCE_REPLAY`.

Mức độ tin cậy của các khẳng định về Jev:

| Khẳng định | Loại | Nguồn |
|---|---|---|
| Calibrated qua nhóm dự đoán (huấn luyện RLCD), không đúng cho từng câu | Vendor claim | https://docs.typesafe.ai/concepts/system-one.md |
| `confidence` = độ tập trung phân phối, không phải P(đúng); choice: `(p_max - 1/n)/(1 - 1/n)` | Vendor tài liệu hóa | https://docs.typesafe.ai/confidence.md |
| Không có abstain gốc; caller tự đặt ngưỡng | Schema | https://api.typesafe.ai/openapi.json |
| Yếu ở số học, ngày tháng, phủ định, multi-hop, prompt injection, thiên vị lựa chọn đầu, score kém calibrated | Vendor tự công bố | https://docs.typesafe.ai/model-jaggedness.md |
| Không train trên request; hosted US; không có thời hạn lưu cố định | Vendor/pháp lý | https://typesafe.ai/legal/privacy-policy, https://typesafe.ai/legal/mca |
| jev-1.13 không deterministic (lệch trung bình 0.012; giống hệt 39.1% trường hợp) | Preprint, chưa kiểm | https://arxiv.org/html/2609.33209 |
| Xác suất có thể sai âm thầm, phải đo lại theo task và version | Preprint | https://arxiv.org/abs/2611.40528 |
| Phân loại tiếng Việt: yếu trên vài bộ (macro-F1 37-54); bỏ dấu mất 9.5 điểm; không đo calibration | Preprint | https://arxiv.org/html/2610.31422 |
| Đánh giá đa ngữ: Việt 74.2%, Trung giản thể 73.9% | Preprint | https://arxiv.org/html/2611.14861 |
| Con số rate limit, SOC 2, danh sách ngôn ngữ chính thức, chính sách deprecation, timeout | Chưa xác minh | không tìm thấy |

Jev ở early access từ 2026-09. Không giả định nó cải thiện chất lượng văn.

## 14. Abstention và decision policy

NIE tính abstention. Ngưỡng nằm trong `decision.thresholds` của release: một danh sách, mỗi phần tử khóa theo `(task, question_id, provider, model_version, rubric_version, language)`, có `type`, ngưỡng đúng theo type và `calibration_profile` (`specs/harness-release-manifest.v2.schema.json`).

| `type` | Trường ngưỡng | Abstain khi (`reason`) | Giá trị khởi đầu (chỉ cho shadow) |
|---|---|---|---|
| boolean | `lo`, `hi` (`T_lo`, `T_hi`) | `lo < p < hi` (`LOW_CONFIDENCE`) | 0.3 / 0.7 (gợi ý vendor) |
| choice | `p`, `margin` (`T_p`, `T_m`) | `p_max < p` hoặc `p1 - p2 < margin` (`LOW_CONFIDENCE`); nhãn `OTHER`/`ABSTAIN` (`MODEL_ABSTAINED`) | học từ calibration set |
| score | `confidence` (`T_c`) | `confidence` của kết quả dưới ngưỡng (`LOW_CONFIDENCE`) | 0.5 (gợi ý vendor) |
| mọi type | | ngôn ngữ/rubric chưa calibrate (`UNCALIBRATED`), state bị cắt (`INPUT_TRUNCATED`), model/rubric version lệch profile (`VERSION_MISMATCH`), lỗi provider (`PROVIDER_ERROR`) | luôn abstain |

Không có `calibration_profile` hợp lệ (`null`): provider chỉ được chạy shadow.

| Kết quả | Hành động code cho phép |
|---|---|
| Quyết định chắc, rủi ro thấp | gắn nhãn, sắp ưu tiên, chọn reviewer |
| Quyết định chắc nhưng đòi **tăng** mức/leo thang | thực hiện |
| `abstain` | giữ phân loại gốc; thiếu mức thì `MAJOR` và đưa vào hàng chờ người |

- **DEC-01** Decision không ghi canon, không đổi rights, permissions, budget, release.
- **DEC-02** Decision không hạ severity của `BLOCKER`, không đóng hay dismiss finding.
- **DEC-03** Hành động phải thuộc allowlist theo task; giá trị ngoài allowlist = `abstain`.
- **DEC-04** `schema hợp lệ`, `confidence`, `đúng ngữ nghĩa` và `calibrated trên dữ liệu NIE` là bốn thuộc tính riêng.
- **DEC-05** Mọi lần gọi ghi `decision_invocations`; lệnh gọi ra ngoài đồng thời có hàng `model_invocations` (ledger, egress, budget), nối bằng `decision_invocations.invocation_id` (04).

## 15. Calibration protocol

1. **Rubric trước, dữ liệu sau.** Đóng băng `question_id`, nhãn, mô tả (`rubric_version`).
2. **Gán nhãn.** Owner gán `label_json`, không thấy output của provider. Phân tầng theo nhãn, ngôn ngữ, genre. Tối thiểu 200 case mỗi task.
3. **Chia** fit/test theo `group_key` (tác phẩm nguồn), không chia theo case lẻ.
4. **Chạy** cả ba provider trên cùng case; Jev chạy 3 lần trên một mẫu 30 case để đo độ dao động.
5. **Fit** ngưỡng (và temperature scaling nếu cần [PROPOSAL]) trên fit; báo cáo chỉ trên test.
6. **Đo:** accuracy, macro-F1, precision/recall lớp an toàn, Brier, log loss, ECE (10 bin đều số lượng), đường coverage-risk, confusion matrix, latency, cost; kèm bootstrap CI 95%.
7. **Cổng shadow → active** theo từng task [PROPOSAL của contract]: ≥ 200 case có nhãn, `macro-F1 >= best_alternative - 0.02`, `ECE <= 0.08`, đo theo đúng model version đã pin. Owner duyệt.
8. **Đo lại** khi đổi model version, rubric, ngôn ngữ/genre, hoặc định kỳ khi tỉ lệ owner sửa nhãn tăng.

Lưu ý thống kê: với 200 case, sai số của ECE và macro-F1 có thể lớn hơn biên 0.02. Cổng này là điều kiện cần, không chứng minh tương đương; báo cáo CI cùng điểm số.

## 16. Shadow mode

- `decision_invocations.shadow = true`. Provider active (mặc định `rules`) quyết định hành động; kết quả shadow chỉ dùng để đo.
- Chạy sau provider active, không chặn step; lỗi shadow chỉ ghi log.
- Shadow **vẫn gửi dữ liệu ra ngoài**: cần đủ grant `EXTERNAL_PROCESSING` nêu `jev`, egress event và budget như lệnh thật. Không có grant thì không shadow.
- Jev mặc định tắt; kế hoạch ở P7 [OPEN OD-06].

## 17. Ý tưởng kiểm thử

| Id | Test |
|---|---|
| GW-T01 | Adapter giả đếm lệnh gọi: policy DENY → 0 request HTTP, có `egress_events` DENY |
| GW-T02 | 20 thread reserve trên account chỉ đủ 3 lệnh → đúng 3 thành công, không vượt limit |
| GW-T03 | Kill process giữa `invoke` → hàng `RESERVED`; reaper settle `OUTCOME_UNKNOWN` |
| GW-T04 | `finish_reason=length` → `SEMANTIC_INVALID`, không có chương nào được commit |
| GW-T05 | JSON rỗng hai lần → đúng 2 invocation, `INVALID_SCHEMA` |
| GW-T06 | 429 liên tục → đúng 4 lần thử, không nhân với retry của workflow; resume (`step_attempt` mới) thử lại được |
| GW-T09 | Revoke grant trong lúc chờ slot hoặc backoff → không có HTTP request nào sau đó, có `egress_events` DENY |
| GW-T10 | Lệnh `EXPERIMENT`/`EVALUATION` qua adapter giả không-local: thiếu grant → DENY; có grant (`BENCHMARK_USE`, `EXTERNAL_PROCESSING`) → egress event ALLOW |
| GW-T11 | `reserve > max_cost_usd` → `PER_CALL_LIMIT`, 0 hàng ledger, step `FAILED_FINAL` |
| GW-T07 | Cùng `idempotency_key` gọi lại → không có HTTP request mới |
| GW-T08 | Contract test adapter bằng fixture response tự viết (không dùng API thật trong CI) |
| DEC-T01 | Provider trả "hạ BLOCKER" → severity không đổi |
| DEC-T02 | Mapping noul/choice/score từ fixture; model lệch pin → `abstain` |
| DEC-T03 | import-linter: domain import adapter → CI fail |

## Mở/Chưa xác minh

- **OD-03** DeepSeek lưu trữ ở PRC; việc dùng nội dung API để train và thời hạn lưu chưa xác minh.
- **OD-04** Budget riêng cho experiment/evaluation (đề xuất 20 USD/tháng).
- **OD-05** Họ model thứ hai cho judge.
- **OD-06** Jev: hoãn tới P7, chỉ shadow.
- **OD-07** Bỏ Redis, dùng `llm_slots`.
- **OD-09** Embeddings: hoãn; port chỉ khai báo.
- Chưa gọi thử DeepSeek hay Jev: giá trị `model` trả về, việc tính phí khi lỗi/timeout, mốc giờ tính giá peak đều chưa xác minh.
- Hệ số ước lượng token cho tiếng Việt/Trung cần đo từ ledger.
