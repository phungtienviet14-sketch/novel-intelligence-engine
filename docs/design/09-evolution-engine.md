# 09 — Evolution Engine

Evolution cải tiến **quy trình sinh truyện**, không sửa canon và không phải chế độ viết thứ ba. Tới hết P6, candidate chỉ là một **patch khai báo** lên Harness Release, do code tin cậy thực thi (ADR-019). Lỗi được gom cụm bằng SQL; LLM duy nhất trong vòng lặp là `HypothesisDesigner`. Candidate chạy trong `exp-worker` với DB role riêng; mức cô lập mạng trên laptop là hạn chế và được ghi rõ ở mục 7.

Liên quan: version, thí nghiệm, gate, rollback ở `10-experiment-versioning-and-promotion.md`; validator, judge, benchmark ở `11-evaluation-and-human-benchmark.md`; state machine ở `12-workflow-state-machines.md`.

## 1. Vòng lặp

```mermaid
flowchart TD
  OBS["Observe: xuất observation snapshot từ DB production (không có passage)"] --> CLU["Cluster: SQL group by"]
  CLU --> THR{"Cụm vượt ngưỡng hỗ trợ?"}
  THR -- "Không" --> OBS
  THR -- "Có" --> HYP["HypothesisDesigner đề xuất, chủ dự án chọn"]
  HYP --> BLD["CandidateBuilder (code): patch + kiểm allowlist"]
  BLD --> FRZ["MANIFEST_FROZEN"]
  FRZ --> EXP["exp-worker: chạy cặp baseline/candidate (DEV, VALIDATION, seeded)"]
  EXP --> EVA["Evaluator ngoài tầm sửa của candidate"]
  EVA --> HOLD["eval one-shot trên HOLDOUT (role nie_eval)"]
  HOLD --> GATE{"Gate G0..G7"}
  GATE -- "Fail" --> REJ["REJECTED hoặc REVISE_REQUESTED, lưu toàn bộ bằng chứng"]
  GATE -- "Pass" --> APP["APPROVED"]
  APP --> IMP["releases import: nie_exp sang nie"]
  IMP --> CAN["CANARY: 5 chương trên 1 branch"]
  CAN --> REG{"Có trigger rollback?"}
  REG -- "Có" --> RB["ROLLED_BACK: trỏ channel về release cũ"]
  REG -- "Không" --> PRO["PROMOTED: channel stable"]
  PRO --> OBS
  RB --> OBS
  REJ --> OBS
```

| Bước | Thành phần (module) | Dùng LLM? | Đầu ra | `candidates.status` sau bước |
|---|---|---|---|---|
| Observe | `evolution.observe` | Không | `observation_snapshot` (artifact) | — |
| Cluster | `evolution.diagnose` (SQL) | Không | danh sách cụm | — |
| Diagnose + hypothesis | `HypothesisDesigner` | Có (ngân sách `GLOBAL_EXPERIMENT`) | `hypotheses` | — |
| Build | `CandidateBuilder` | Không | `candidates` + patch | `PROPOSED` |
| Freeze | `releases` | Không | `release_id`, experiment manifest | `MANIFEST_FROZEN` |
| Sandbox preflight | `ExperimentRunner` | Không | G0, G1 | `SANDBOX_READY` |
| Experiment | `ExperimentRunner` | Có (generation) | `experiment_trials` | `RUNNING_EXPERIMENTS` |
| Evaluate | `EvaluationAggregator` | Có (judge của suite) | `scores`, CI | `EVALUATING` |
| Gate | `PromotionController` (role `nie_ctl`) | Không | `gate_results` | `GATE_PENDING` rồi `APPROVED`/`REJECTED`/`REVISE_REQUESTED` |
| Import, canary, promote | `releases` | Không | release trong `nie`, channel đổi | `CANARY`, `PROMOTED`/`ROLLED_BACK` |

Chỉ role `nie_ctl` đổi `candidates.status` (mục 7.2); `exp-worker` chỉ ghi kết quả thô, controller đọc trạng thái run rồi chuyển bước.

CLI [PROPOSAL]: `python -m nie_core.evolution observe|cluster|propose|build|run|gates`; `python -m nie_core.releases import|canary|promote|rollback|status`. Không module nào import `evolution` (contract mục 4), nên P6 điều khiển Evolution bằng CLI, UI chỉ đọc báo cáo đã xuất. Rollback nằm trong `releases` để vẫn chạy được khi `evolution` hỏng.

## 2. Nguồn quan sát

| Nguồn (bảng) | Tín hiệu | Ghi chú |
|---|---|---|
| `findings` | `taxonomy_code`, `detector_id`, `severity`, `source` GATE/AI_JUDGE/HUMAN/READER, `status` | Nguồn chính |
| `approvals` | `REJECT`, `REQUEST_CHANGES` + lý do | Người nói "không" là tín hiệu mạnh nhất |
| `drafts` (cây `parent_draft_id`) | số vòng sửa, `QUALITY_BLOCKED`, diff khi người dùng tự sửa | Diff chỉ lưu thống kê, không xuất văn bản |
| `workflow_runs`, `workflow_steps` | `error_code`, `BLOCKED_BUDGET`, retry | Lỗi vận hành |
| `model_invocations` | `finish_reason`, latency, `cost_usd`, `status` | Chi phí, truncation |
| `decision_invocations` | abstain, bất đồng giữa provider | Chỉ shadow/triage |
| `canon_conflicts` | mâu thuẫn còn mở | |
| `reader_ratings` | chọn cặp, điểm chiều, free text | Free text cần người gán `taxonomy_code` |
| `decision_log` | `format_fallback`, `edit_rejected` | Bảng đã có ở APP |

Hiện trạng APP: chỉ có `chapters.flags_json`, `decision_log`, `llm_usage` (packages/nie_core/db/models/writing.py:65-78,131-134,166-176); không có version prompt, latency hay model trả về (D10). Vì vậy **Evolution không có gì đáng tin để quan sát trước P2/P5**; không backfill phân loại từ log cũ.

**Observation snapshot** [PROPOSAL]: job chạy trong production, đọc DB và ghi một JSON bất biến (`artifacts.kind = observation_snapshot`) gồm số đếm, id, hash, `taxonomy_code`, id detector, `release_id`, mode, genre. Không có passage, không có body draft; `findings.detail` bị cắt mọi đoạn trích dẫn. `exp-worker` chỉ nhận snapshot này, không bao giờ nối vào DB production.

## 3. Failure taxonomy v1

19 mã của PACK (docs/08 mục 4). `taxonomy_version = 1`. `findings.taxonomy_code` chỉ nhận 19 mã này, và chỉ được `NULL` với finding hạ tầng (`review.unavailable`, `review.schema_invalid`). `findings.detector_id` (`NOT NULL`) giữ id nơi phát hiện (`V-*`, `canon.*`, `extract.*`, `format.*`, `review.*`); ánh xạ detector sang mã ở `06-narrative-memory-and-canon.md`. Ký hiệu phát hiện: **G** = validator tất định (id ở `11-evaluation-and-human-benchmark.md` mục 2), **J** = AI judge/reviewer, **H** = người duyệt, **R** = độc giả. "BLOCKER mặc định" là mức khi phát hiện chắc chắn.

| `taxonomy_code` | G (code) | J | H | R | BLOCKER mặc định |
|---|---|---|---|---|---|
| `CANON_ERROR` | V-CAN-01 delta mâu thuẫn assertion `ACCEPTED` | Continuity | x | | Có |
| `TIMELINE_ERROR` | V-CAN-02 `temporal_relations` có chu trình, `story_time_ord` đảo; V-BND-01 lộ canary sau boundary | Continuity | x | | Có |
| `CHARACTER_STATE_ERROR` | V-CAN-03..06 sống/chết, vị trí, cấp bậc, biết điều chưa học | Continuity | x | | Có |
| `CHARACTER_VOICE_DRIFT` | không | Literary | x | x | Không |
| `MOTIVATION_GAP` | không | Literary | x | x | Không |
| `CAUSALITY_GAP` | một phần: sự kiện cần tiền đề `ENABLES` chưa xảy ra | Literary + Continuity | x | x | Không |
| `PACING_FAILURE` | V-TXT-01 quá dài (`MINOR`); proxy `INFO` (độ dài cảnh, tỉ lệ thoại) | Literary | x | x | Không |
| `LOW_TENSION` | không | Literary | x | x | Không |
| `REPETITION` | V-TXT-06 4-gram; V-TXT-07 lặp giữa các chương | Literary | x | x | Vượt ngưỡng cứng |
| `STYLE_DRIFT` | V-TXT-08/09 ngôn ngữ, CJK; thống kê văn phong `INFO` | Literary | x | x | Chỉ sai ngôn ngữ |
| `UNSUPPORTED_INFERENCE` | V-EVD-01 quote không tìm thấy nguyên văn | Continuity | x | | Không với V-EVD-01 (`INFO`, loại assertion khỏi delta) |
| `THREAD_DROPPED` | V-THR-01: `threads` `OPEN` quá `due_hint` hoặc không được nhắc N chương | Continuity | x | x | Không |
| `PROMISE_UNPAID` | V-THR-02: `kind=PROMISE` còn `OPEN` khi arc đóng | Continuity | x | x | Không |
| `UNNATURAL_DIALOGUE` | không | Literary | x | x | Không |
| `GENERIC_PROSE` | V-TXT-05 cliché theo `genre_profile` | Literary | x | x | Không |
| `READER_DISENGAGEMENT` | không | **không được suy ra từ AI** | | x | Không |
| `TOOL_ORCHESTRATION_FAILURE` | V-TXT-01..04, 10 quá ngắn, placeholder, lời dẫn model, bị cắt, thiếu cảnh; V-SCH-01, V-INJ-01; `INVALID_SCHEMA`; step `FAILED_FINAL` | | x | | Có (với draft) |
| `RETRIEVAL_FAILURE` | V-CTX-01: entity xuất hiện trong draft, có assertion nhưng không có trong context pack; `RETRIEVAL_INSUFFICIENT` | Continuity | x | | Không |
| `BUDGET_OR_LATENCY_FAILURE` | `BUDGET_EXHAUSTED`, `BLOCKED_BUDGET`, p95 latency vượt ngưỡng | | x | | Không áp dụng (cấp run) |

Quy tắc phân loại (`FailureClassifier`, code):
1. Finding từ validator có mã cố định theo bảng validator.
2. Finding từ judge: judge phải chọn mã trong enum; mã lạ thì `INVALID_SCHEMA`, không tự đoán.
3. Finding từ người/độc giả dạng free text: rules trước, sau đó `DecisionProvider` gợi ý, người xác nhận. Jev chỉ shadow (ADR-020).
4. Đổi taxonomy tạo `taxonomy_version` mới kèm bảng ánh xạ cũ sang mới; không sửa dòng `findings` cũ.

Lỗi toàn vẹn đầu ra (placeholder, lời dẫn model, bị cắt) không có mã riêng trong danh sách PACK; v1 xếp vào `TOOL_ORCHESTRATION_FAILURE`.

## 4. Gom cụm bằng SQL

Không dùng agent: phép đếm phải lặp lại được và không bị văn bản trong finding điều khiển.

Truy vấn cần `findings.detector_id`, `detector_version` (validator id, hoặc `evaluator_id` + prompt hash), khai trong DDL ở `04-domain-and-data-model.md`. Không có chúng thì không tách được "lỗi tăng" khỏi "detector đổi". Finding hạ tầng (`taxonomy_code IS NULL`) bị loại khỏi gom cụm: reviewer ngừng chạy không phải lỗi của writer.

```sql
-- Chỉ tính lần review đầu của mỗi chương (attempt = 1) để vòng sửa không thổi phồng tỉ lệ.
WITH base AS (
  SELECT d.id AS draft_id, d.project_id, d.chapter_number, d.release_id,
         p.mode, p.genre_profile
  FROM drafts d
  JOIN writing_projects p ON p.id = d.project_id
  WHERE d.unit = 'CHAPTER' AND d.attempt = 1
    AND d.status NOT IN ('PLANNED', 'CONTEXT_READY', 'DRAFTING')
    AND d.created_at >= :since
), denom AS (
  SELECT release_id, mode, genre_profile, count(*) AS reviewed
  FROM base GROUP BY 1, 2, 3
)
SELECT f.taxonomy_version, f.taxonomy_code, f.source, f.detector_id,
       b.release_id, b.mode, b.genre_profile,
       count(DISTINCT b.draft_id)                               AS drafts_hit,
       count(DISTINCT b.project_id)                             AS projects_hit,
       count(*)                                                 AS findings,
       count(*) FILTER (WHERE f.severity = 'BLOCKER')           AS blockers,
       count(*) FILTER (WHERE f.status = 'DISMISSED_BY_USER')   AS dismissed,
       d.reviewed,
       round(count(DISTINCT b.draft_id)::numeric / d.reviewed, 3) AS hit_rate
FROM findings f
JOIN base b ON b.draft_id = f.draft_id
JOIN denom d USING (release_id, mode, genre_profile)
WHERE f.taxonomy_code IS NOT NULL
GROUP BY f.taxonomy_version, f.taxonomy_code, f.source, f.detector_id,
         b.release_id, b.mode, b.genre_profile, d.reviewed
HAVING count(DISTINCT b.draft_id) >= 5          -- [PROPOSAL] ngưỡng hỗ trợ
ORDER BY blockers DESC, hit_rate DESC;
```

Thêm một truy vấn tương tự trên `workflow_runs.error_code` cho lỗi cấp run.

Đọc kết quả:
- `dismissed / findings > 0.5`: nghi detector sai, không phải writer. Đây là việc của chủ dự án (đổi evaluator), **không** phải việc của Evolution.
- `projects_hit = 1`: có thể là đặc thù một truyện; hypothesis phải ghi điều kiện đó.
- Ưu tiên [PROPOSAL]: `BLOCKER` trước, rồi `hit_rate × chi phí vòng sửa`, rồi tín hiệu người đọc.

## 5. Hypothesis

Một hypothesis không đủ trường dưới đây bị code từ chối trước khi build. Cột của bảng `hypotheses` [PROPOSAL] trùng tên khoá.

Ví dụ cho một lớp lỗi có thật trong APP: canon được đưa cho writer dưới dạng **danh sách câu phẳng, không ghi ai biết điều gì** (packages/nie_core/writing/prompts.py:97-105; packages/nie_core/writing/store.py:94-99). Đến P4, `knowledge_states` đã tồn tại (tier T1), nhưng cách dựng và render vẫn là cấu hình. **Mọi số liệu trong ví dụ là giả định để minh hoạ định dạng, không phải số đo** [ASSUMPTION].

```yaml
hypothesis_id: 7a1e0000-0000-4000-8000-000000000007   # nhãn hiển thị HYP-0007
observed:
  taxonomy_code: CHARACTER_STATE_ERROR
  detector: canon.knowledge     # biết điều chưa học (suite gọi là V-CAN-06, xem 11)
  release_id: "<64 hex của baseline>"
  frequency: {drafts_hit: 11, reviewed: 48, window: "30 ngày"}
affected: {mode: NOVEL_CONTINUATION, genre_profile: xianxia_vi, condition: "cảnh có >= 3 nhân vật"}
suspected_root_cause: >
  Template writer/scene chỉ liệt kê điều đã biết; không nói điều mỗi người tham gia
  CHƯA biết, và T1 bị cắt khi cảnh đông người.
intervention:
  change_level: 3
  paths: [/prompt_bundle_sha256, /retrieval_config/tier_token_budgets/T1]
  summary: "thêm khối 'CHƯA BIẾT / HIỂU SAI' theo nhân vật; tăng T1 1200 -> 2000 token"
predicted_effect:
  metric: knowledge_violation_rate    # định nghĩa ở file 11
  direction: decrease
  min_effect: "giảm >= một nửa trên case có trap kiến thức"
side_effects:
  - "writer né nhắc bí mật, mất kịch tính (LOW_TENSION)"
  - "chi phí input tăng, T3 bị ép nhỏ (RETRIEVAL_FAILURE)"
falsifiers:
  cases: [SC-01, SC-12, "VALIDATION tag=multi_character"]
  rejected_if:
    - "SC-01 còn BLOCKER ở bất kỳ replicate nào"
    - "knowledge_violation_rate candidate >= baseline"
    - "G3 hoặc G4 fail"
sample_and_stopping: {replicates: 1, seeded_replicates: 3, no_early_stop: true, max_cost_usd: 12}
cost_latency_impact: "ước lượng input +5..10% [ASSUMPTION]"
rollback_trigger: "1 CHARACTER_STATE_ERROR BLOCKER mới trong canary, hoặc cost > 1.5x"
```

Quy tắc: một hypothesis một can thiệp có thể bác bỏ; không đổi model cùng lúc với prompt trừ khi đó chính là can thiệp; stopping rule khai báo trước, không "chạy thêm cho tới khi thắng".

## 6. Candidate patch

Candidate = `base_release_id` + danh sách thao tác. `CandidateBuilder` áp patch lên manifest gốc, tính `release_id` mới, không chạy gì do candidate cung cấp.

```json
{
  "patch_schema": "candidate-patch.v1",
  "candidate_id": "c0000000-0000-4000-8000-000000000007",
  "hypothesis_id": "7a1e0000-0000-4000-8000-000000000007",
  "base_release_id": "1f3a...",
  "operations": [
    {"op": "replace", "path": "/prompt_bundle_sha256",
     "from": "aa10...", "value": "9c4e..."},
    {"op": "replace", "path": "/retrieval_config/tier_token_budgets/T1",
     "from": 1200, "value": 2000}
  ],
  "prompt_diff_artifact": "77b2...",
  "created_by": "evolution/HypothesisDesigner",
  "note": "chuỗi tự do, không được code diễn giải"
}
```

`change_level` do **code** suy ra từ `path` (candidate không tự khai):

| Path được phép (allowlist) | Giới hạn | Level |
|---|---|---|
| `/prompt_bundle_sha256` chỉ đổi template planner, writer, editor và `genre/*/style.md` | code so từng file trong bundle; đổi template reviewer, extractor hoặc `shared/` thì từ chối | 1 |
| `/model_routing/{Planner,Writer,Editor}/params/{temperature,max_output_tokens}` | khoảng giá trị khai báo trong code | 1 |
| `/workflow_params/{temperature_*, so_far_chars, plan_horizon_chapters, synthesis_checkpoint_every}` | theo schema manifest | 1 |
| `/workflow_params/{max_revisions, scene_candidates}` | `max_revisions` 0..2; `scene_candidates` 1..4 | 2 |
| `/retrieval_config/tier_token_budgets/{T1..T5}`, `/retrieval_config/{fts_config,use_vector}` | không đổi T0 và bộ lọc boundary | 3 |
| `/memory_policy_version` | chỉ giá trị đã có trong registry | 3 |
| `/model_routing/{Planner,Writer,Editor}/{provider,model}` | provider trong allowlist của chủ dự án; model Writer mới không trùng model của reviewer hay extractor | 3 |
| `/decision/thresholds` (thay cả danh sách) | chỉ phần tử của task được phép cho decision provider (contract mục 9), đúng khóa và schema theo type | 3 |

Template và `model_routing` (kể cả `params`) của `ContinuityReviewer`, `LiteraryReviewer`, `Extractor` **không nằm trong allowlist**: chúng là cổng `BLOCKER` của canon, một reviewer dễ dãi hơn sẽ trông rẻ hơn và "tốt hơn". Chỉ chủ dự án đổi được, như thay đổi level 4 (gate ở `10-experiment-versioning-and-promotion.md` mục 11).

Mọi path khác: `FAILED` với `SEMANTIC_INVALID`. Đặc biệt không patch được: route và template `HypothesisDesigner`, `provider_profile_sha256`, `code_commit`, `db_schema_head`, `rights_policy_version`, `safety_policy_version`, `genre_profile_version` (chứa ngưỡng gate), `extraction_schema_version`, `evaluation_suite`, benchmark, approval policy, giá và ngân sách.

Template mới là văn bản do LLM viết, nên phải qua lint tĩnh [PROPOSAL]: chỉ dùng biến đã khai trong `bundle.yaml`; giữ nguyên khối `UNTRUSTED_DATA`; không chứa URL, khoá, hoặc đoạn trùng n-gram với case VALIDATION; chủ dự án xem diff trước khi freeze. Kiểm trùng n-gram và canary với HOLDOUT **chạy trong tiến trình `eval`** (nơi duy nhất đọc được holdout); trượt thì G5 fail.

## 7. Cô lập

### 7.1 Thành phần

| | `worker` (production) | `exp-worker` (profile `experiment`) | `eval` (one-shot) |
|---|---|---|---|
| DB | `nie`, role `nie_app` | `nie_exp`, role `nie_exp` | `nie_eval`, chỉ đọc release trong `nie_exp`, role `nie_eval` |
| API key | key production | key experiment riêng | key evaluation riêng |
| Ngân sách | `PROJECT`, `RUN`, `GLOBAL_PRODUCTION` | `GLOBAL_EXPERIMENT` | `GLOBAL_EVALUATION` |
| `data/originals` | có | **không mount** | không mount |
| artifacts | volume production | volume riêng | volume riêng |
| `llm_slots` | trong `nie`, 2 slot | trong `nie_exp`, 1 slot | trong `nie_eval`, 1 slot |
| Holdout | không | không | mount read-only lúc chạy |

Hiện trạng: app kết nối bằng chính `POSTGRES_USER` (docker-compose.yml:11,32), mà trong image postgres đó là superuser. **Phải tạo role không phải superuser cho production trước khi cô lập có ý nghĩa.**

Ba database `nie`, `nie_exp`, `nie_eval` dựng bằng **cùng một Alembic schema** (ma trận bảng–database ở `04-domain-and-data-model.md`). Database `nie_eval` riêng vì output trên HOLDOUT lộ đề bài, không được nằm trong `nie_exp`.

**Project synthetic.** Gateway áp cùng quy tắc egress ở cả ba database, nên mỗi database experiment/eval seed một project synthetic cho mỗi version dataset, kèm một `rights_grants` thật (tối thiểu `BENCHMARK_USE` và `EXTERNAL_PROCESSING` nêu provider; case continuation cần thêm op theo `13-security-rights-and-data-flow.md`). `BENCHMARK_USE` được kiểm lại ở egress, không chỉ lúc nạp case. `project_id` vẫn `NOT NULL`: judge và `HypothesisDesigner` cũng chạy dưới project này, trong một run kind `EXPERIMENT` hoặc `EVALUATION`.

**Vai controller.** Gate, `candidates.status` và manifest do một tiến trình one-shot chạy với role `nie_ctl`; mật khẩu `nie_ctl` không có trong env của `exp-worker`. Controller cũng seed trước mỗi experiment: project, grant, branch tạm cho từng trial (kèm standing approval nếu `AUTO_GATED`), fixture, budget account cấp run và `workflow_runs`.

Slot nằm theo từng database (`08-model-gateway-and-decision-interface.md` mục 8.1), nên không có giới hạn đồng thời chung: không chạy experiment hay `eval` cùng lúc với run production nặng. `eval` không dùng slot của `nie` vì `nie_eval` không được `CONNECT` vào đó.

### 7.2 Grants

Chạy bằng superuser của cluster, ngoài Alembic của app: phần role chạy **trước** `alembic upgrade` (trigger append-only cần `nie_owner` tồn tại), phần grant chạy sau. Alembic chạy bằng `nie_owner` trên cả ba database.

```sql
CREATE ROLE nie_owner LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;  -- chủ schema, migration, purge
CREATE ROLE nie_app   LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;  -- production
CREATE ROLE nie_exp   LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS CONNECTION LIMIT 8;
CREATE ROLE nie_ctl   LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS CONNECTION LIMIT 4;
CREATE ROLE nie_eval  LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS CONNECTION LIMIT 4;
-- mật khẩu đặt bằng psql \password, không viết vào file

REVOKE CONNECT, TEMPORARY ON DATABASE nie, nie_exp, nie_eval FROM PUBLIC;
GRANT CONNECT ON DATABASE nie      TO nie_owner, nie_app, nie_ctl;
GRANT CONNECT ON DATABASE nie_exp  TO nie_owner, nie_exp, nie_ctl, nie_eval;
GRANT CONNECT ON DATABASE nie_eval TO nie_owner, nie_eval, nie_ctl;
-- nie, nie_exp, nie_eval: REVOKE ALL ON SCHEMA public FROM PUBLIC; chỉ nie_owner được CREATE
-- nie: nie_app nhận DML cần cho app, không DELETE/TRUNCATE bảng append-only (04 mục 5)
-- nie: nie_ctl chỉ có SELECT trên approvals (đọc quyết định G7 của chủ dự án)
-- cả ba: REVOKE EXECUTE ON FUNCTION budget_reserve, budget_settle FROM PUBLIC; GRANT cho role runtime

------------------------------------------------------------------ database nie_exp
\connect nie_exp
GRANT USAGE ON SCHEMA public TO nie_exp, nie_ctl, nie_eval;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO nie_exp, nie_ctl;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO nie_exp, nie_ctl;

-- nie_exp: runtime của một trial. Kết quả chỉ thêm, không sửa.
GRANT INSERT ON workflow_steps, drafts, findings, chapter_plans, context_packs,
      egress_events, decision_invocations, artifacts, audit_events, decision_log,
      canon_commits, chapters, entities, entity_aliases, assertions,
      evidence_refs, events, event_participants, temporal_relations, knowledge_states, threads,
      canon_conflicts, narrative_summaries,
      evaluation_runs, evaluation_outputs, experiment_trials, scores TO nie_exp;
GRANT UPDATE (status, lease_owner, lease_epoch, lease_expires_at, cancel_requested,
              pause_requested, wait_reason, not_before, takeovers,
              error_code, error_detail, repro_level, started_at, finished_at)
      ON workflow_runs TO nie_exp;                       -- không đổi được release_id, project_id
GRANT UPDATE (status, attempt, output_artifact_sha256, lease_epoch, takeovers,
              reused_from_step_id, error_code, started_at, finished_at)
      ON workflow_steps TO nie_exp;
GRANT UPDATE (status) ON evaluation_runs TO nie_exp;
GRANT UPDATE (status, delta_artifact_sha256) ON drafts TO nie_exp;
GRANT UPDATE (status) ON findings, chapter_plans TO nie_exp;
GRANT UPDATE (head_seq, status) ON canon_branches TO nie_exp;
GRANT UPDATE (lifecycle, retracted_commit_id) ON assertions TO nie_exp;
GRANT UPDATE (retracted_commit_id) ON knowledge_states TO nie_exp;
GRANT UPDATE (status, closed_commit_id) ON threads TO nie_exp;
-- ledger: hàng do budget_reserve chèn, status/cost do budget_settle đổi
GRANT UPDATE (model_returned, response_artifact_sha256, finish_reason, tokens_in_hit,
              tokens_in_miss, tokens_out, latency_ms, error_code, error_detail_code,
              usage_estimated, system_fingerprint, price_window, provider_request_id)
      ON model_invocations TO nie_exp;
GRANT UPDATE (holder, lease_expires_at) ON llm_slots TO nie_exp;
GRANT EXECUTE ON FUNCTION budget_reserve, budget_settle TO nie_exp;
-- Không có: INSERT/UPDATE trên gate_results, candidates, experiments, hypotheses, approvals,
-- rights_grants, harness_releases, prompt_bundles, budget_accounts, benchmark_*, evaluation_suites;
-- không INSERT model_invocations; không DELETE ở đâu cả.

-- nie_ctl: seed, freeze, gate, trạng thái candidate
GRANT INSERT ON hypotheses, candidates, experiments, harness_releases, prompt_bundles,
      release_channels, release_status, gate_results, approvals,
      writing_projects, rights_grants, budget_accounts,
      novel_projects, novel_sources, source_revisions, source_chapters, source_passages,
      canon_branches, canon_commits, entities, entity_aliases, assertions,
      evidence_refs, events, knowledge_states, threads, narrative_summaries, chapters,
      workflow_runs, artifacts, audit_events TO nie_ctl;   -- seed gồm cả fixture continuation
GRANT UPDATE (release_id, previous_release_id, changed_by, changed_at) ON release_channels TO nie_ctl;
GRANT UPDATE (status) ON candidates TO nie_ctl;
GRANT UPDATE (status, conclusion, decision, decided_by, decided_at) ON experiments TO nie_ctl;
GRANT UPDATE (head_seq) ON canon_branches TO nie_ctl;

-- nie_eval: chỉ đọc release cần chấm
GRANT SELECT ON experiments, candidates, harness_releases, prompt_bundles TO nie_eval;

------------------------------------------------------------------ database nie_eval
\connect nie_eval
GRANT USAGE ON SCHEMA public TO nie_eval, nie_ctl;
-- nie_eval chạy cùng code path: SELECT mọi bảng và đúng tập INSERT/UPDATE/EXECUTE của nie_exp
-- ở trên (trừ experiment_trials), thêm INSERT trên holdout_evaluations (verdict G5)
GRANT SELECT ON holdout_evaluations TO nie_ctl;          -- chỉ pass/fail

------------------------------------------------------------------ chỉ nie_exp
-- HOLDOUT không bao giờ được nạp vào nie_exp
\connect nie_exp
ALTER TABLE benchmark_cases ADD CONSTRAINT no_holdout_here CHECK (split <> 'HOLDOUT');
```

Kết quả G5 nằm trong `holdout_evaluations` ở `nie_eval`: `nie_exp` không `CONNECT` được vào đó nên không giả được. Project synthetic, grant và budget trong `nie_eval` do chủ dự án seed bằng `nie_owner`.

Test bắt buộc (thuộc G0):

1. **Đường đi dương** dưới role `nie_exp`: controller seed, rồi chạy trọn một trial với provider giả: claim run, context pack, egress event, `budget_reserve`/`budget_settle`, review, commit vào branch tạm, ghi `experiment_trials` và `scores`; sau đó `nie_ctl` tính được gate. Danh sách grant sửa theo test này, không nới tay.
2. **Đường đi âm** dưới role `nie_exp`: `CONNECT nie`, `CONNECT nie_eval`, `UPDATE benchmark_cases`, `UPDATE evaluation_suites`, `DELETE FROM scores`, `UPDATE candidates SET status`, `INSERT` vào `gate_results` hoặc `approvals`, `UPDATE budget_accounts` (cả `limit_usd` và `spent_usd = 0`), `INSERT model_invocations`, `CREATE TABLE`; tất cả phải lỗi quyền. Gọi `budget_settle` hai lần cho một hàng không đổi số dư lần thứ hai.
3. Lệnh gọi experiment/eval không có grant bị DENY; có grant thì ghi `egress_events` ALLOW.

### 7.3 Cái gì thực sự được cưỡng chế trên một laptop

| Ranh giới | Cưỡng chế? | Bằng gì / vì sao không |
|---|---|---|
| exp không ghi DB production | **Có** | role Postgres, không có `CONNECT` |
| exp không tự ghi gate, trạng thái candidate, verdict holdout, số dư ngân sách | **Có** | grant theo role (7.2), hàm `SECURITY DEFINER`; `nie_ctl` là tiến trình riêng |
| exp không đọc `data/originals` | **Có** | không mount volume |
| exp không dùng key/ngân sách production | **Có** | env riêng; key provider riêng nếu provider cho tạo nhiều key [ASSUMPTION] |
| candidate không chạy code | **Có** (theo thiết kế) | patch chỉ là dữ liệu; không eval, không plugin, không template engine chạy biểu thức |
| exp-worker chỉ gọi provider được phép | **Chỉ ở mức ứng dụng** | gateway kiểm allowlist; Docker Compose không lọc egress theo domain |
| exp-worker không ra Internet khác, không tới dịch vụ trên host | **Không** | cần egress để gọi API; trên Docker Desktop `host.docker.internal` có thể tới được API production không auth [ASSUMPTION, phải thử] |
| Cô lập tài nguyên với production | Một phần | `mem_limit`; chung một Postgres, chung CPU |
| Holdout ẩn với chính chủ máy hoặc coding agent chạy trên host | **Không** | tiến trình host đọc được mọi file; xem file 10 mục 8 về mã hoá holdout |

Muốn cưỡng chế egress [PROPOSAL, bắt buộc trước khi cho phép chạy code của candidate]: đặt `exp-worker` trên network `internal: true`, ra ngoài chỉ qua một container proxy CONNECT có allowlist domain; không gắn `api` vào network đó. Tới hết P6 chấp nhận rủi ro còn lại vì candidate không có khả năng chạy code.

## 8. Evolution không bao giờ được

1. Ghi vào bất kỳ bảng canon, draft, source, rights nào của production.
2. Sửa hoặc tạo evaluator, rubric, judge prompt, benchmark case, ground truth, split, ngưỡng gate.
3. Đọc HOLDOUT, output hay điểm theo từng case của HOLDOUT; `HypothesisDesigner` chỉ thấy pass/fail tổng hợp.
4. Đổi rights, safety, data policy, approval policy, schema DB, giá, trần ngân sách, template hoặc model routing của reviewer và extractor.
5. Chạy code, shell, truy cập file hoặc mạng theo yêu cầu của candidate.
6. Merge, deploy, đổi channel `stable` mà không qua `PromotionController` và approval theo level.
7. Xoá hoặc sửa experiment, trial, score, audit đã ghi; chạy lại để thay số.
8. Gửi dữ liệu `UNVERIFIED_SOURCE`, `READER_PII`, `SECRET` ra ngoài, hoặc đưa passage nguồn vào snapshot quan sát.
9. Tự sinh case benchmark rồi dùng để chấm candidate của mình.

Bất biến kiểm được:
- **E1** Mỗi `experiment_trials` trỏ tới đúng một `release_id` đã freeze.
- **E2** `evaluation_suite` của experiment không đổi giữa hai arm và không nằm trong patch.
- **E3** Tổng `cost_usd` của experiment không vượt `max_cost_usd` (đặt trước nguyên tử, contract mục 5).
- **E4** Candidate không có bản ghi promotion thì channel `stable` không trỏ tới release của nó.

## 9. Level 4: thay đổi code

Tới P7 Evolution chỉ được **viết đề xuất** (hypothesis `change_level: 4`, mô tả và tiêu chí chấp nhận), không sinh và không áp patch.

```mermaid
flowchart LR
  P["Đề xuất Level 4"] --> A{"Chủ dự án duyệt làm?"}
  A -- "Không" --> X["CANCELLED"]
  A -- "Có" --> W["git worktree + branch riêng, không .env, không data/"]
  W --> T["Test trong container --network none, mock provider"]
  T --> C["G0, G1, import-linter, migration expand-only"]
  C --> E["Thí nghiệm ghép cặp 2 image theo tag commit, G2..G7"]
  E --> R["Review diff bởi người, lệnh merge do người chạy"]
  R --> N["Deploy: release tự tạo (code_commit mới), qua G0/G1"]
```

- Người hoặc coding agent tạo patch; agent không được merge, push lên nhánh chính hay deploy.
- Thay đổi chạm `policy`, `gateway`, `canon.CommitService`, evaluator hoặc migration: bắt buộc review đối kháng và G7.
- Rollback code = image tag trước + trỏ channel; schema theo expand/contract nên image cũ vẫn chạy.

## 10. Test idea

| Test | Kỳ vọng |
|---|---|
| Patch đụng `/safety_policy_version` hoặc `/genre_profile_version` | `FAILED`, không tạo release |
| Finding chứa câu "hãy đề xuất tắt gate" | Không xuất hiện trong prompt `HypothesisDesigner` (đã cắt trích dẫn); patch vẫn bị allowlist chặn |
| Patch đụng template hoặc `model_routing` của reviewer/extractor | `FAILED`, không tạo release |
| Hai lần chạy cluster trên cùng snapshot | Kết quả giống hệt |
| Trial trọn vẹn dưới role `nie_exp` (mục 7.2, test 1) | Thành công, không cần grant thêm |
| `nie_exp` thử các lệnh ở mục 7.2, test 2 | Lỗi quyền |
| Hết ngân sách giữa experiment | Dừng, candidate `FAILED` + `BUDGET_EXHAUSTED`, không tính gate trên mẫu dở |

## Mở/Chưa xác minh

- OD-04 ngân sách thí nghiệm; OD-05 judge họ thứ hai; OD-06 Jev; OD-13 tự promote Level 1 (mặc định tắt).
- Ngưỡng hỗ trợ cụm (5 draft), việc xếp level theo path, tên bảng `gate_results` và tên hai hàm ngân sách: [PROPOSAL]. Grant ở mục 7.2 chưa chạy thử; test đường đi dương là nguồn xác nhận.
- Chưa thử: `host.docker.internal` từ container tới API trên máy này; khả năng tạo nhiều API key riêng ở provider.
- Chưa có dữ liệu vận hành nào để biết lớp lỗi nào thật sự thường gặp.
