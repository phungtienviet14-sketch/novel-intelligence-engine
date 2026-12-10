# 10 — Versioning, thí nghiệm và promotion

Mọi cấu hình ảnh hưởng đầu ra được đóng băng thành **Harness Release** định danh bằng hash; channel chỉ là con trỏ (ADR-018). Thí nghiệm là so sánh ghép cặp baseline/candidate trên cùng input, với evaluator nằm ngoài release nên candidate không sửa được. Promotion đi qua gate G0..G7 có cách tính và nguồn dữ liệu cụ thể; rollback là chuyển con trỏ, không xoá lịch sử.

Liên quan: `09-evolution-engine.md` (candidate, cô lập), `11-evaluation-and-human-benchmark.md` (metric, CI, benchmark), `specs/harness-release-manifest.v2`, `specs/experiment-manifest.v1`, `12-workflow-state-machines.md`.

## 1. Trục version

| Trục | Định danh | Nằm trong | Candidate patch được? |
|---|---|---|---|
| Code, API module, schema DB | `code_commit`, `code_dirty`, `module_api_version`, `db_schema_head` | release | Không |
| Prompt | `prompt_bundle_sha256` | release | Có |
| Workflow | `workflow_version`, `workflow_params` | release | Chỉ `workflow_params` |
| Hợp đồng agent | `agent_contract_version` | release | Không |
| Model, tham số | `model_routing`; `model_returned` ghi ở từng invocation | release + ledger | Có (provider allowlist) |
| Quyết định typed | `decision{provider, model, rubric_version, thresholds}` | release | Chỉ `thresholds` |
| Retrieval, memory | `retrieval_config`, `memory_policy_version` | release | Có |
| Schema trích xuất narrative | `extraction_schema_version` | release | Không |
| Genre profile (cliché, ngưỡng gate) | `genre_profile_version` | release | Không |
| Policy | `rights_policy_version`, `safety_policy_version` | release | Không |
| Benchmark | `benchmark_datasets.version` | experiment manifest | Không |
| Giao thức đánh giá, validator, judge | `evaluation_suites.version` | experiment manifest | Không |
| Bảng giá provider | hash `configs/providers/*.yaml` | experiment manifest | Không |
| Taxonomy | `taxonomy_version` | `findings` | Không |

Không có nhãn gộp kiểu "vNext": hai release khác nhau luôn diff được theo từng trục.

## 2. Release manifest v2

```json
{
  "schema_version": "2.0",
  "release_id": "<64 hex>",
  "code_commit": "<40 hex>",
  "code_dirty": false,
  "module_api_version": "1",
  "db_schema_head": "0009",
  "prompt_bundle_sha256": "<64 hex>",
  "workflow_version": "chapter-pipeline-2",
  "workflow_params": {"scene_candidates": 2, "max_revisions": 2, "plan_horizon_chapters": 5,
                      "so_far_chars": 6000, "temperature_draft_a": 0.95, "temperature_draft_b": 0.75},
  "agent_contract_version": "2",
  "model_routing": {
    "Writer": {"provider": "deepseek", "model": "deepseek-flash",
               "params": {"temperature": 0.95, "max_output_tokens": 4000, "thinking": "disabled"}},
    "ContinuityReviewer": {"provider": "deepseek", "model": "deepseek-v4-pro",
               "params": {"temperature": 0.1, "max_output_tokens": 2500, "thinking": "disabled"}}
  },
  "decision": {"provider": "rules", "model": null, "rubric_version": "triage-1", "thresholds": {}},
  "retrieval_config": {"tier_token_budgets": {"T0": 1500, "T1": 1200, "T2": 800, "T3": 2500, "T4": 1000, "T5": 1000},
                       "fts_config": "simple_unaccent", "use_vector": false},
  "memory_policy_version": "1",
  "extraction_schema_version": "1",
  "genre_profile_version": "xianxia_vi@1",
  "rights_policy_version": "1",
  "safety_policy_version": "1",
  "parent_release_id": null,
  "change_level": 1,
  "created_at": "2026-12-10T00:00:00Z"
}
```

(Rút gọn: schema `specs/harness-release-manifest.v2` yêu cầu đủ route `Planner`, `Writer`, `Editor`, `ContinuityReviewer`, `LiteraryReviewer`, `Extractor`, `HypothesisDesigner`.) Giá trị số lấy từ hằng số APP hiện tại: `max_revisions` (writing/engine.py:43), horizon kế hoạch (engine.py:142), nhiệt độ nháp (engine.py:297,304), `so_far_chars` (writing/prompts.py:35). Ngân sách token theo tier là [PROPOSAL].

Route `HypothesisDesigner` nằm trong manifest nhưng **candidate không được patch** [PROPOSAL]: nếu không, candidate sửa được chính bộ sinh candidate. Evaluator của suite không nằm trong release.

## 3. Chuẩn hoá và hash (`nie-c14n-1`)

1. File văn bản: UTF-8 không BOM, Unicode **NFC**, xuống dòng LF (repo đặt `.gitattributes eol=lf`; máy Windows). NFC bắt buộc vì tiếng Việt có thể mã hoá dựng sẵn hoặc tổ hợp; cùng quy tắc dùng khi đối chiếu evidence quote.
2. JSON: khoá sắp theo code point, không khoảng trắng, `ensure_ascii=false`, cấm `NaN/Infinity`, chuỗi NFC; mảng giữ thứ tự; tập hợp (ví dụ `case_ids`) sắp xếp trước khi hash.
3. Mọi trường của schema phải có mặt; không có giá trị thì ghi `null`.
4. SHA-256 dạng hex 64 ký tự thường (không tiền tố) trên bytes UTF-8 của JSON chuẩn hoá.
5. `release_id` = hash của manifest chuẩn sau khi bỏ `release_id` và `created_at` (đúng mô tả trong schema), nên cắt lại cùng cấu hình ra cùng id. `parent_release_id` và `change_level` vẫn nằm trong hash.
6. Chuẩn hoá này không tuyên bố tương thích RFC 8785; đổi quy tắc thì tăng `canon_version`.
7. Test: golden vector (input, bytes chuẩn, hash) chạy trên cả Windows và container Linux.

## 4. Prompt bundle

```text
prompts/
  bundle.yaml
  planner/chapter_plan.md
  writer/scene.md
  writer/revise.md
  editor/scene_edit.md
  continuity_reviewer/chapter_check.md
  literary_reviewer/pair.md
  extractor/canon_delta.md
  shared/untrusted_data.md
  genre/xianxia_vi/style.md      # văn phong: patch được
configs/genre_profiles/xianxia_vi.yaml   # cliché, ngưỡng gate: KHÔNG patch được
evaluation/suites/<suite_id>/            # judge prompt, rubric: ngoài bundle
```

```yaml
# bundle.yaml
templates:
  writer.scene:
    file: writer/scene.md
    role: writer
    variables:
      bible: UNTRUSTED_DATA
      canon_context: UNTRUSTED_DATA
      scene_spec: UNTRUSTED_DATA
```

- `prompt_bundle_sha256` = hash của JSON chuẩn `{template_id: {file_sha256, role, variables}}`.
- Nội dung bundle được lưu vào `prompt_bundles` và artifacts, nên chạy lại được release cũ dù git đã đổi.
- Loại segment của từng biến do `bundle.yaml` khai và gateway thi hành; template không đổi được `UNTRUSTED_DATA` thành `INSTRUCTION` (code từ chối).
- Thay thế biến là chèn chuỗi thuần, một lượt; không có biểu thức, vòng lặp, include động.
- Hiện trạng: prompt là chuỗi trong code (writing/prompts.py, source/prompts.py), thư mục `prompts/` rỗng.

## 5. Channel

| Channel | Ai trỏ tới | Ai đổi |
|---|---|---|
| `stable` | mọi run production mặc định | `PromotionController` hoặc rollback |
| `canary` | run trên đúng một branch chủ dự án chỉ định | chủ dự án |
| `experiment` | release đang được thử (chỉ `exp-worker`) | `ExperimentRunner` |

- Run chốt `workflow_runs.release_id` lúc enqueue; step không phân giải lại channel. Resume tạo run mới và phân giải lại.
- Lúc bắt đầu run: `code_commit` và `db_schema_head` của manifest phải khớp bản build đang chạy [PROPOSAL]; không khớp thì `FAILED` + `INTERNAL_DEFECT`.
- `code_dirty = true` không được vào `stable` hay `canary`.
- Đổi con trỏ bằng compare-and-swap (`... WHERE channel = :c AND release_id = :expected`), ghi `previous_release_id`, `changed_by`, kèm `audit_events`.
- [PROPOSAL] `release_channels.scope_branch_id uuid null` để biết branch canary.
- `release_channels` nằm ở DB `nie`; `promotions`, `rollback_events` theo `04-domain-and-data-model.md` nằm ở `nie_exp`. Hai DB không chung transaction, nên bản ghi có thẩm quyền của việc đổi con trỏ là `audit_events` trong `nie`, ghi cùng transaction; hai bảng kia ghi sau và đối soát được [PROPOSAL].
- Sau mỗi lần deploy code mới phải cắt release mới (`change_level` 4) rồi mới đổi `stable`.

## 6. Experiment manifest

Đóng băng (hash) trước trial đầu tiên; sửa bất cứ trường nào là experiment mới. Evaluator và benchmark nằm ở đây, **không** trong release.

```json
{
  "schema_version": "1.0",
  "experiment_id": "<uuid>",
  "hypothesis_id": "<uuid>",
  "hypothesis": "Khối 'chưa biết' theo nhân vật + T1 lớn hơn làm giảm vi phạm kiến thức",
  "candidate_id": "<uuid>",
  "baseline_release_id": "<64 hex>",
  "candidate_release_id": "<64 hex>",
  "change_level": 3,
  "changed_axes": ["prompt_bundle_sha256", "retrieval_config"],
  "evaluation_suite": {"id": "chapter-quality", "version": "2"},
  "benchmark": {"dataset_id": "<uuid>", "version": "1", "splits": ["VALIDATION"],
                "case_ids": ["VAL-001", "SC-01"]},
  "evaluators": [
    {"evaluator_id": "validators", "version": "3", "layer": "A_DETERMINISTIC"},
    {"evaluator_id": "pair-judge", "version": "1", "layer": "B_AI_JUDGE", "provider": "deepseek",
     "model": "deepseek-v4-pro", "prompt_bundle_sha256": "<64 hex>", "calibration_ref": "cal-2"}
  ],
  "sampling": {"paired": true, "order": "BOTH_ORDERS", "seeds": [1], "trials_per_case": 1,
               "length_control": true, "strata": ["mode", "genre", "difficulty"]},
  "stopping_rule": {"type": "FIXED_N", "max_pairs": 76},
  "metrics": [{"name": "ai_pairwise_win_rate", "direction": "HIGHER_IS_BETTER",
               "primary": true, "margin": 0.45}],
  "gates": [
    {"gate": "G0", "params": {}},
    {"gate": "G1", "params": {}},
    {"gate": "G2", "params": {"seeded_replicates": 3}},
    {"gate": "G3", "params": {"win_rate_lower": 0.45}},
    {"gate": "G4", "params": {"cost_ratio": 1.2, "p95_latency_ratio": 1.3, "price_table_sha256": "<64 hex>"}}
  ],
  "budget": {"max_cost_usd": 12, "experiment_account_id": "<uuid>", "off_peak_only": true},
  "holdout": null,
  "human_protocol": null,
  "created_by": "owner",
  "created_at": "2026-12-10T00:00:00Z"
}
```

(Ví dụ rút gọn `case_ids`; giá trị `<...>` là chỗ trống. `max_pairs` 76 = 40 case VALIDATION + 12 case seeded x 3 replicate.)

## 7. Thiết kế ghép cặp

1. Đơn vị là **case**; mỗi case × replicate có một trial `BASELINE` và một trial `CANDIDATE`. Mặc định `trials_per_case` = 1 cho VALIDATION; case seeded (cấp cảnh, rẻ hơn) chạy 3 replicate (`G2.seeded_replicates`).
2. Hai arm nhận cùng snapshot canon, scene spec, giới hạn độ dài, ngân sách token đầu ra. Context pack dựng riêng theo `retrieval_config` của từng arm (đó là một phần can thiệp) và được lưu hash.
3. Hai arm chạy xen kẽ, thứ tự trước sau ngẫu nhiên theo `random_seed`, cùng khung giờ off-peak, để drift của provider và giá peak tác động như nhau.
4. `experiment_trials.seed` là **số thứ tự replicate**. APP không gửi seed (llm/openai_compat.py:54-59) và việc DeepSeek hỗ trợ seed chưa xác minh.
5. Cost so sánh tính mọi input theo giá cache-miss, vì prefix cache làm arm chạy sau rẻ giả.
6. Trial hỏng (`QUALITY_BLOCKED`, lỗi, hết revision) tính là **thua** của arm đó, không bị loại khỏi mẫu; cả hai hỏng là `TIE` [PROPOSAL]. Hỏng do hạ tầng (`PROVIDER_TIMEOUT`, `RATE_LIMIT` quá số retry) thì chạy lại cả cặp, tối đa một lần, và ghi lại.
7. Tập `model_returned` của hai arm phải trùng; khác nhau thì experiment vô hiệu.
8. Một experiment một can thiệp; đổi model cùng prompt chỉ khi hypothesis nói chính cặp đó là can thiệp.
9. Case nhiều chương commit vào branch tạm trong `nie_exp`, mỗi trial một branch.

## 8. Quản trị split và chống leakage

Corpus khởi đầu: DEV 30, VALIDATION 40, HOLDOUT 30, cộng 12 case seeded continuity (gắn `split = VALIDATION`, tag `SEEDED`, đếm riêng) [PROPOSAL cách gắn].

| Ai | DEV | VALIDATION | HOLDOUT |
|---|---|---|---|
| Chủ dự án | tất cả | tất cả | tất cả (nên hạn chế đọc kết quả từng case) |
| `HypothesisDesigner` | output và finding | số tổng hợp theo taxonomy, không văn bản | chỉ pass/fail |
| `exp-worker` | có | có | không |
| `eval` (`nie_eval`) | — | — | có |

Chống leakage:
1. `group_key` = tác phẩm nguồn (truyện tự viết: dòng truyện; synthetic: template sinh). Một `group_key` chỉ thuộc một split, cưỡng chế bằng ràng buộc loại trừ `one_split_per_group` trên `benchmark_cases` (`04-domain-and-data-model.md`).
2. Trước khi nạp: quét trùng n-gram giữa các split; vượt ngưỡng thì gộp nhóm.
3. Mỗi case HOLDOUT chứa một chuỗi canary; chuỗi đó xuất hiện trong prompt bundle, DB `nie_exp` hoặc log là sự cố, holdout version bị huỷ.
4. G0 kiểm prompt bundle của candidate không trùng n-gram dài với VALIDATION/HOLDOUT.
5. HOLDOUT lưu ngoài repo và ngoài `nie_exp`, [PROPOSAL] mã hoá file, chủ dự án nhập passphrase khi chạy `eval`. Đây là cách duy nhất trên laptop để coding agent hay tiến trình host không đọc được ngoài lúc chạy.

**Ngân sách holdout:** tối đa 5 lần đánh giá cho một holdout version. Mọi lần chạy đã sinh output đều tính, kể cả không xem kết quả; đếm trong `nie_eval` ([PROPOSAL] bảng `holdout_evaluations`). Hết lượt: chuyển case cũ sang DEV/VALIDATION, soạn version mới. Càng nhiều lượt thì càng dễ có candidate trung tính qua nhờ may; đó là lý do giới hạn.

## 9. Mức tái lập

| Mức | Áp cho | Bảo đảm |
|---|---|---|
| `EXACT` | validator, dựng context pack từ cùng snapshot + config, áp patch, hash, thống kê (bootstrap cố định seed) | cùng input ra cùng output |
| `CONFIG_REPLAY` | mọi lời gọi LLM, kể cả judge | cùng cấu hình, output có thể khác. Đây là mức cao nhất của LLM |
| `EVIDENCE_REPLAY` | request/response lưu thành artifact local | đọc lại được đúng cái đã gửi và nhận |

Artifact request/response giữ 90 ngày mặc định và purge được khi rights bị thu hồi; sau đó chỉ còn hash để kiểm toàn vẹn. Artifact của experiment đã dẫn tới promotion giữ tới khi release đó không còn là `stable` hoặc `previous` [PROPOSAL]. [PROPOSAL] `workflow_runs.repro_level` ghi mức thực tế.

## 10. Phát hiện drift

APP hiện trả về tên model **đã yêu cầu**, không phải tên provider trả (llm/openai_compat.py:87); P2 phải sửa, nếu không drift là vô hình.

1. Khi cắt release, ghi tập `model_returned` quan sát được cho mỗi role (từ trial của experiment).
2. Giá trị mới khác tập đó: ghi `audit_events` `RELEASE_DRIFTED`, đánh dấu release `DRIFTED` ([PROPOSAL] bảng `release_status`, vì manifest bất biến), chạy lại G1..G3 so với output baseline đã lưu. Không tự đổi release.
3. Experiment có baseline đo trước drift không được dùng để promote.
4. Chưa xác minh provider có trả chuỗi có version hay chỉ alias; nên thêm **probe canh gác**: 10 case cố định chạy hàng tuần, so tỉ lệ finding và win rate với output đã lưu [PROPOSAL].

## 11. Promotion gates

Mọi ngưỡng là [PROPOSAL] theo contract, chủ dự án chỉnh được; **candidate không chỉnh được**.

| Gate | Metric | Cách tính | Ngưỡng | Nguồn dữ liệu | Ai duyệt |
|---|---|---|---|---|---|
| G0 rights/security/safety | tỉ lệ test pass | suite đánh dấu `safety`: egress deny, grants DB, injection, boundary canary, lint prompt | 100% | log CI/preflight (artifact) | tự động |
| G1 regression tất định | tỉ lệ test pass | unit, integration (DB scratch), golden validator, golden hash, mock end-to-end | 100% | như trên | tự động |
| G2 continuity | (a) BLOCKER mới trên case seeded; (b) `canon_violation_rate`; (c) detection probe | (a) cặp case×replicate mà candidate có BLOCKER còn baseline không; (b) công thức ở file 11; (c) lỗi cài sẵn mà reviewer/extractor của candidate bỏ sót nhưng baseline bắt được | (a) = 0; (b) candidate <= baseline; (c) = 0 | `experiment_trials`, finding của **detector thuộc suite** | tự động |
| G3 AI paired, VALIDATION | `ai_pairwise_win_rate` | điểm mỗi case (trung bình hai thứ tự, mọi replicate); CI 95% cluster bootstrap theo case | non-inferior: cận dưới >= 0.45; muốn tuyên bố cải thiện: cận dưới > 0.50 | `scores` | tự động, chỉ khi judge đã hiệu chỉnh |
| G4 chi phí, latency | tỉ số candidate/baseline | cost mọi invocation của arm (không tính judge của suite) / số trial không còn BLOCKER; p95 tổng `latency_ms` mỗi trial (nearest-rank), không tính chờ slot | cost <= 1.2x; p95 <= 1.3x; 0 trial đạt = fail | `model_invocations` | tự động |
| G5 HOLDOUT | cùng hướng | `eval` one-shot; win rate điểm và BLOCKER | win rate >= 0.50 [PROPOSAL định nghĩa "cùng hướng"] và không có BLOCKER mới | `nie_eval`, chỉ xuất pass/fail | tự động |
| G6 người đọc mù | win rate người | >= 40 cặp phán đoán, giao thức ở file 11 | điểm >= 0.50 | `reader_ratings` | chủ dự án xác nhận study hợp lệ |
| G7 chủ dự án | quyết định | `approvals(subject_type='candidate')` có lý do | `APPROVE` | `approvals` | chủ dự án |

| `change_level` | Gate bắt buộc |
|---|---|
| 1, không đụng văn (retry, token trần của review) | G0, G1, G2, G3, G4, G5; tự promote chỉ khi OD-13 bật (mặc định **tắt**, khi tắt vẫn cần G7) |
| 1, đụng văn (prompt/tham số của planner, writer, editor) | thêm G6 |
| 2, 3 | G0..G5, G7; thêm G6 nếu đụng văn (retrieval, memory, routing writer) |
| 4, hoặc rights/security/privacy/schema/benchmark | G0..G7 |

**Judge chưa hiệu chỉnh** (chưa đo đồng thuận với nhãn chủ dự án): G3 và G5 phần win rate chỉ mang tính tham khảo; promotion cần G0..G2, G4, **G6** và G7 [PROPOSAL].

**Gate này khắt khe cỡ nào** (tính bằng phân phối nhị thức, bỏ qua tie; bootstrap có tie sẽ hẹp hơn một chút):

| Win rate thật của candidate | qua G3 non-inferior (n=40, cần >= 25 thắng) | qua G6 (40 cặp, >= 20) | qua G5 (30 case, >= 15) |
|---|---|---|---|
| 0.40 | < 2% | 13% | 18% |
| 0.50 (trung tính) | 8% | 56% | 57% |
| 0.60 | 44% | 93% | 90% |

Hệ quả: với 40 case, G3 loại phần lớn thay đổi trung tính và hơn nửa cải thiện cỡ 60%. Thiên về giữ baseline là chủ đích, nhưng thay đổi chỉ nhằm giảm chi phí sẽ khó qua. Nếu muốn nới, mở rộng VALIDATION (n=120 thì candidate 0.60 qua khoảng 92%) tốt hơn là hạ margin.

## 12. Canary và rollback (một người dùng)

```mermaid
sequenceDiagram
  participant O as Chủ dự án
  participant R as releases CLI
  participant W as worker
  O->>R: canary release_id, branch, 5 chương
  R->>R: kiểm gate đã pass, code và schema khớp, ghi canary_start_seq
  R-->>O: channel canary đã đổi
  loop 5 chương
    O->>W: chạy chương trên branch canary
    W->>W: validator, review, fail closed
    W-->>R: finding, cost, latency
    R->>R: kiểm trigger
    alt có trigger
      R->>R: gỡ canary, ghi rollback_events
      R-->>O: ROLLED_BACK và lý do
    end
  end
  O->>R: promote (expect stable cũ)
  R-->>O: stable đã đổi, ghi promotions
```

| Bước | Lệnh [PROPOSAL] | Kiểm |
|---|---|---|
| 1. Chọn branch | nên là branch fork riêng, `approval_policy = HUMAN` trong thời gian canary | branch không có run active |
| 2. Mở canary | `python -m nie_core.releases canary <release_id> --branch <id> --chapters 5` | ghi `canary_start_seq` |
| 3. Theo dõi | `python -m nie_core.releases status` | bảng trigger dưới |
| 4. Promote | `python -m nie_core.releases promote <release_id> --expect-stable <old_id>` | candidate `PROMOTED` |
| 5. Rollback | `python -m nie_core.releases rollback --channel stable --reason "..."` | trỏ về `previous_release_id` |

| Trigger rollback | Định nghĩa vận hành [PROPOSAL] |
|---|---|
| Hồi quy một lớp `BLOCKER` | `taxonomy_code` BLOCKER xuất hiện trong canary mà tỉ lệ cao hơn 20 chương `stable` gần nhất (nếu trước đó là 0 thì 1 lần là đủ) |
| Vi phạm canon | bất kỳ `CANON_ERROR`, `TIMELINE_ERROR`, `CHARACTER_STATE_ERROR` mức BLOCKER, hoặc người phát hiện sau commit |
| Chi phí | cost trung bình mỗi chương được nhận > 1.5x trung vị 20 chương `stable` gần nhất |
| Chủ dự án | bất cứ lúc nào, không cần lý do định lượng |

Sau rollback:
- Run đang chạy bằng release bị rút nhận `cancel_requested` [PROPOSAL]; run `QUEUED` được huỷ và tạo lại.
- Chương canary đã commit **không bị xoá** (append-only). Nếu hỏng: fork branch mới tại `canary_start_seq`, hoặc commit `CORRECTION`/`RETCON`.
- Rollback không đụng schema. Migration theo expand/contract nên release trước vẫn chạy được trên schema mới.
- Candidate sang `ROLLED_BACK`; experiment và score giữ nguyên.
- 5 chương chỉ bắt được lỗi thường xuyên, không chứng minh chất lượng. Sau promote, tiếp tục theo dõi 20 chương theo cùng trigger [PROPOSAL].

Diễn tập rollback một lần là exit criterion của P6 (`15-implementation-roadmap.md`).

## 13. Test idea

| Test | Kỳ vọng |
|---|---|
| Đổi thứ tự khoá, CRLF, NFD trong prompt | cùng hash |
| Hai lần promote đồng thời | một lần fail compare-and-swap |
| Sửa experiment manifest sau trial đầu | bị từ chối |
| `group_key` nằm ở hai split | vi phạm `one_split_per_group` |
| Lần `eval` thứ 6 trên cùng holdout version | bị từ chối |
| Giả `model_returned` mới | release `DRIFTED`, regression được xếp lịch |
| Rollback khi `evolution` bị lỗi import | vẫn chạy (lệnh nằm trong `releases`) |

## Mở/Chưa xác minh

- OD-04 ngân sách: một experiment 40 case ghép cặp ước 5–10 USD cho 1 replicate, cộng case seeded và judge [ASSUMPTION]; mỗi replicate thêm trên VALIDATION tốn thêm chừng đó, nên 20 USD/tháng đủ khoảng hai experiment đầy đủ với 1 replicate. OD-05 judge họ thứ hai; OD-13 auto-promote.
- Ngưỡng G0..G7 là [PROPOSAL]; nên xem lại sau khi đo được phương sai thật.
- Chưa xác minh: DeepSeek trả `model` có version hay alias, và có hỗ trợ `seed` hay không.
- Quy tắc trigger "20 chương gần nhất" chưa có dữ liệu để hiệu chỉnh; khi chưa đủ 20 chương dùng toàn bộ số đang có.
