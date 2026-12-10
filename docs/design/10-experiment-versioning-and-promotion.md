# 10 — Versioning, thí nghiệm và promotion

Mọi cấu hình ảnh hưởng đầu ra được đóng băng thành **Harness Release** định danh bằng hash; channel chỉ là con trỏ (ADR-018). Thí nghiệm là so sánh ghép cặp baseline/candidate trên cùng input, với evaluator nằm ngoài release nên candidate không sửa được. Promotion đi qua gate G0..G7 có cách tính và nguồn dữ liệu cụ thể; rollback là chuyển con trỏ, không xoá lịch sử.

Liên quan: `09-evolution-engine.md` (candidate, cô lập), `11-evaluation-and-human-benchmark.md` (metric, CI, benchmark), `specs/harness-release-manifest.v2`, `specs/experiment-manifest.v1`, `12-workflow-state-machines.md`.

## 1. Trục version

| Trục | Định danh | Nằm trong | Candidate patch được? |
|---|---|---|---|
| Code, API module, schema DB | `code_commit`, `code_dirty`, `module_api_version`, `db_schema_head` | release | Không |
| Prompt | `prompt_bundle_sha256` | release | Chỉ template planner, writer, editor, style |
| Workflow | `workflow_version`, `workflow_params` | release | Chỉ `workflow_params` |
| Hợp đồng agent | `agent_contract_version` | release | Không |
| Model, tham số | `model_routing`; `model_returned` ghi ở từng invocation | release + ledger | Chỉ route `Planner`, `Writer`, `Editor` (provider allowlist) |
| Provider profile | `provider_profile_sha256` | release | Không |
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
  "provider_profile_sha256": {"deepseek": "<64 hex>"},
  "decision": {"provider": "rules", "model": null, "rubric_version": "triage-1", "thresholds": []},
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

Các route `HypothesisDesigner`, `ContinuityReviewer`, `LiteraryReviewer`, `Extractor` và template của chúng nằm trong manifest nhưng **candidate không được patch**: nếu không, candidate sửa được chính bộ sinh candidate hoặc nới cổng `BLOCKER` của canon. Chỉ chủ dự án đổi (level 4). Evaluator của suite không nằm trong release.

## 3. Chuẩn hoá và hash (`nie-c14n-1`)

1. File văn bản: UTF-8 không BOM, Unicode **NFC**, xuống dòng LF (repo đặt `.gitattributes eol=lf`; máy Windows). NFC bắt buộc vì tiếng Việt có thể mã hoá dựng sẵn hoặc tổ hợp; cùng quy tắc dùng khi đối chiếu evidence quote.
2. JSON: khoá sắp theo code point, không khoảng trắng, `ensure_ascii=false`, cấm `NaN/Infinity`, chuỗi NFC; mảng giữ thứ tự; tập hợp (ví dụ `case_ids`) sắp xếp trước khi hash.
3. Mọi trường của schema phải có mặt; không có giá trị thì ghi `null`.
4. SHA-256 dạng hex 64 ký tự thường (không tiền tố) trên bytes UTF-8 của JSON chuẩn hoá.
5. `release_id` = hash của manifest chuẩn sau khi bỏ `release_id`, `created_at` và `parent_release_id` (đúng mô tả trong schema), nên cùng cấu hình luôn ra cùng id, dù cắt lúc nào, từ cha nào. `change_level` vẫn nằm trong hash. Cắt lại một id đã có thì giữ dòng cũ.
6. Một quy tắc cho số: JSON number (không bọc chuỗi), dạng thập phân ngắn nhất round-trip của IEEE-754 double, không ký hiệu mũ, không số 0 thừa; giá trị nguyên ghi không có phần thập phân (`1.0` thành `1`, `-0` thành `0`).
7. Chuẩn hoá này không tuyên bố tương thích RFC 8785; đổi quy tắc thì tăng `canon_version`.
8. Test: golden vector (input, bytes chuẩn, hash) chạy trên cả Windows và container Linux.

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
| `stable` | mọi run production mặc định | `PromotionController`, rollback, hoặc release tự tạo khi deploy |
| `canary` | run trên đúng một branch chủ dự án chỉ định | chủ dự án |
| `experiment` | release đang được thử (chỉ `exp-worker`, trong `nie_exp`) | controller (`nie_ctl`) |

- Run chốt `workflow_runs.release_id` lúc enqueue; step không phân giải lại channel. Resume tạo run mới và phân giải lại.
- Chọn release lúc tạo run: dùng `canary` chỉ khi `release_channels.scope_branch_id` của kênh canary bằng branch của run, còn lại dùng `stable`. Release `DRIFTED` chưa được chủ dự án xác nhận (mục 10) bị từ chối.
- **Deploy code hoặc schema tự tạo release**: lấy cấu hình của `stable` hiện tại, thay `code_commit`, `code_dirty`, `db_schema_head` (truyền vào image bằng build arg, vì `.git` không có trong build context), chạy G0 và G1, đạt thì chuyển `stable`. Không đòi G2..G7; các gate đó dành cho candidate của Evolution. Deploy không mang theo thay đổi prompt, routing hay tham số.
- Lúc bắt đầu run: `code_commit` hoặc `db_schema_head` của manifest lệch bản build đang chạy thì ghi `workflow_runs.repro_level = EVIDENCE_REPLAY` và cảnh báo `RELEASE_BUILD_MISMATCH`; run **không** fail. Nhờ vậy rollback về release cũ vẫn chạy được.
- `code_dirty = true` không được vào `stable` hay `canary`.
- Đổi con trỏ bằng compare-and-swap (`... WHERE channel = :c AND release_id = :expected`), ghi `previous_release_id`, `changed_by`, kèm `audit_events`.
- `release_channels.scope_branch_id` (bắt buộc với `canary`) và `canary_start_seq` cho biết branch và điểm bắt đầu canary (`04-domain-and-data-model.md`).
- `release_channels`, `release_status`, `promotions`, `rollback_events` đều nằm ở DB `nie` và do module `releases` sở hữu: đổi con trỏ và ghi lịch sử trong một transaction, rollback chỉ cần một database. `candidates.status` ở `nie_exp` được controller cập nhật sau từ các bản ghi đó.

### Import release từ `nie_exp`

Candidate được build và freeze trong `nie_exp`, còn channel trỏ vào `harness_releases` của `nie`. Bước nối là lệnh tin cậy do chủ dự án chạy, `python -m nie_core.releases import <release_id>`:

1. Đọc manifest, prompt bundle và bằng chứng gate (`gate_results`) từ `nie_exp`; kiểm approval `CANDIDATE` đã có trong `approvals` của `nie`.
2. Tính lại hash của manifest và bundle; lệch thì dừng.
3. Trong một transaction ở `nie`: chèn `harness_releases`, `prompt_bundles` và bằng chứng gate (artifact, hash ghi vào `audit_events`).
4. Chỉ release đã import mới mở `canary` hoặc `promote` được. Import không đổi channel nào.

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
                "case_ids": ["VAL-001", "SC-01"], "validation_use_index": 3},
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

**Kết luận và quyết định.** Manifest đóng băng; kết quả ghi vào `experiments.conclusion`, `decision`, `decided_by`, `decided_at`, kể cả experiment bị loại hoặc bỏ dở, để không trả tiền thử lại cùng một hypothesis mà không biết lý do cũ.

**Nơi lưu output.** `evaluation_runs` và `evaluation_outputs` được tạo ở migration `0011` (P5) và đủ để đo baseline và chạy study người đọc; `experiment_trials` (P6) tham chiếu chúng (`04-domain-and-data-model.md`).

## 7. Thiết kế ghép cặp

1. Đơn vị là **case**; mỗi case × replicate có một trial `BASELINE` và một trial `CANDIDATE`. Mặc định `trials_per_case` = 1 cho VALIDATION; case seeded (cấp cảnh, rẻ hơn) chạy 3 replicate (`G2.seeded_replicates`).
2. Hai arm nhận cùng snapshot canon, scene spec, giới hạn độ dài, ngân sách token đầu ra. Context pack dựng riêng theo `retrieval_config` của từng arm (đó là một phần can thiệp) và được lưu hash.
3. Hai arm chạy xen kẽ, thứ tự trước sau ngẫu nhiên theo `random_seed`, cùng khung giờ off-peak, để drift của provider và giá peak tác động như nhau.
4. `experiment_trials.seed` là **số thứ tự replicate**. APP không gửi seed (llm/openai_compat.py:54-59) và việc DeepSeek hỗ trợ seed chưa xác minh.
5. Cost so sánh tính mọi input theo giá cache-miss, vì prefix cache làm arm chạy sau rẻ giả.
6. Trial thành công hay không **chỉ do detector và judge của suite quyết định**, giống hệt cho hai arm. Mọi output đã sinh đều được chấm và so cặp, dù reviewer trong pipeline có chặn hay không (lấy draft cuối cùng); tỉ lệ bị reviewer của pipeline chặn (`QUALITY_BLOCKED`) báo riêng, không tính thắng thua. Trial không sinh được output tính là **thua** của arm đó, không bị loại khỏi mẫu; cả hai không có output là `TIE` [PROPOSAL]. Hỏng do hạ tầng (`PROVIDER_TIMEOUT`, `RATE_LIMIT` quá số retry) thì chạy lại cả cặp, tối đa một lần, và ghi lại.
7. Tập `model_returned` của hai arm phải trùng; khác nhau thì experiment vô hiệu.
8. Một experiment một can thiệp; đổi model cùng prompt chỉ khi hypothesis nói chính cặp đó là can thiệp.
9. Case nhiều chương commit vào branch tạm trong `nie_exp`, mỗi trial một branch, do controller tạo sẵn dưới project synthetic của dataset version (`09-evolution-engine.md` mục 7).

## 8. Quản trị split và chống leakage

Corpus khởi đầu: DEV 30, VALIDATION 40, HOLDOUT 30, cộng 12 case seeded continuity (gắn `split = VALIDATION`, tag `SEEDED`, đếm riêng) [PROPOSAL cách gắn].

| Ai | DEV | VALIDATION | HOLDOUT |
|---|---|---|---|
| Chủ dự án | tất cả | tất cả | tất cả (nên hạn chế đọc kết quả từng case) |
| `HypothesisDesigner` | output và finding | số tổng hợp theo taxonomy, không văn bản, không điểm theo case | chỉ pass/fail |
| `exp-worker` | có | có | không |
| `eval` (`nie_eval`) | — | — | có |

Chống leakage:
1. `group_key` = tác phẩm nguồn (truyện tự viết: dòng truyện; synthetic: template sinh). Một `group_key` chỉ thuộc một split. Ràng buộc loại trừ `one_split_per_group` trên `benchmark_cases` (`04-domain-and-data-model.md`) chỉ cưỡng chế được **trong một database**, nên giữa HOLDOUT và DEV/VALIDATION việc này kiểm lúc soạn holdout, đối chiếu với manifest hash `group_key` của các split kia.
2. Trước khi nạp: quét trùng n-gram giữa các split (với HOLDOUT: lúc soạn holdout); vượt ngưỡng thì gộp nhóm.
3. Mỗi case HOLDOUT chứa một chuỗi canary; chuỗi đó xuất hiện trong prompt bundle, DB `nie_exp` hoặc log là sự cố, holdout version bị huỷ.
4. G0 (chạy ở `exp-worker`) kiểm prompt bundle của candidate không trùng n-gram dài với VALIDATION. Kiểm trùng và canary với HOLDOUT chạy **trong tiến trình `eval`**, trước khi chấm; trượt thì verdict G5 là fail.
5. HOLDOUT lưu ngoài repo và ngoài `nie_exp`, [PROPOSAL] mã hoá file, chủ dự án nhập passphrase khi chạy `eval`. Đây là cách duy nhất trên laptop để coding agent hay tiến trình host không đọc được ngoài lúc chạy.

**Ngân sách holdout:** tối đa 5 lần đánh giá cho một holdout version. Mọi lần chạy đã sinh output đều tính, kể cả không xem kết quả; đếm trong bảng `holdout_evaluations` ở `nie_eval`, cùng chỗ lưu verdict pass/fail. Hết lượt: chuyển case cũ sang DEV/VALIDATION, soạn version mới. Càng nhiều lượt thì càng dễ có candidate trung tính qua nhờ may; đó là lý do giới hạn.

**Ngân sách VALIDATION:** cùng lý do, tối đa 10 experiment trên một VALIDATION version [PROPOSAL, chủ dự án chỉnh]. Manifest ghi số thứ tự (`benchmark.validation_use_index`), controller đếm từ `experiments` và từ chối freeze khi vượt; experiment `ABORTED` đã sinh output vẫn tính. Hết lượt: version mới, thay một phần case và đo lại baseline.

## 9. Mức tái lập

| Mức | Áp cho | Bảo đảm |
|---|---|---|
| `EXACT` | validator, dựng context pack từ cùng snapshot + config, áp patch, hash, thống kê (bootstrap cố định seed) | cùng input ra cùng output |
| `CONFIG_REPLAY` | mọi lời gọi LLM, kể cả judge | cùng cấu hình, output có thể khác. Đây là mức cao nhất của LLM |
| `EVIDENCE_REPLAY` | request/response lưu thành artifact local | đọc lại được đúng cái đã gửi và nhận |

Artifact request/response giữ 90 ngày mặc định và purge được khi rights bị thu hồi; sau đó chỉ còn hash để kiểm toàn vẹn. Artifact của experiment đã dẫn tới promotion giữ tới khi release đó không còn là `stable` hoặc `previous` [PROPOSAL]. [PROPOSAL] `workflow_runs.repro_level` ghi mức thực tế; build lệch manifest (mục 5) hạ mức xuống `EVIDENCE_REPLAY`.

## 10. Phát hiện drift

APP hiện trả về tên model **đã yêu cầu**, không phải tên provider trả (llm/openai_compat.py:87); P2 phải sửa, nếu không drift là vô hình.

1. Khi cắt release, ghi tập `model_returned` quan sát được cho mỗi role (từ trial của experiment).
2. Giá trị mới khác tập đó: ghi `audit_events` `RELEASE_DRIFTED`, đánh dấu release `DRIFTED` trong bảng `release_status` (vì manifest bất biến), chạy lại G1..G3 so với output baseline đã lưu. Không tự đổi release. Run mới không dùng release `DRIFTED` cho tới khi chủ dự án xác nhận tiếp tục (`releases ack-drift`: thêm dòng `ACTIVE` vào `release_status`, ghi audit) hoặc rollback [PROPOSAL]; việc xác nhận không đòi phải chạy lại gate trước.
3. Experiment có baseline đo trước drift không được dùng để promote.
4. Chưa xác minh provider có trả chuỗi có version hay chỉ alias; nên thêm **probe canh gác**: 10 case cố định chạy hàng tuần, so tỉ lệ finding và win rate với output đã lưu [PROPOSAL].

## 11. Promotion gates

Mọi ngưỡng là [PROPOSAL] theo contract, chủ dự án chỉnh được; **candidate không chỉnh được**. Gate do controller (`nie_ctl`) tính và ghi vào `gate_results`; `exp-worker` chỉ cung cấp trial, score và ledger thô. "Finding", "BLOCKER" và "trial đạt" trong bảng dưới đều theo detector và judge của suite, giống hệt cho hai arm.

| Gate | Metric | Cách tính | Ngưỡng | Nguồn dữ liệu | Ai duyệt |
|---|---|---|---|---|---|
| G0 rights/security/safety | tỉ lệ test pass | suite đánh dấu `safety`: egress deny, grants DB, injection, boundary canary, lint prompt | 100% | log CI/preflight (artifact) | tự động |
| G1 regression tất định | tỉ lệ test pass | unit, integration (DB scratch), golden validator, golden hash, mock end-to-end | 100% | như trên | tự động |
| G2 continuity | (a) BLOCKER mới trên case seeded; (b) `canon_violation_rate`; (c) detection probe, chỉ khi release đổi reviewer/extractor (thay đổi của chủ dự án) | (a) cặp case×replicate mà candidate có BLOCKER còn baseline không; (b) công thức ở file 11; (c) lỗi cài sẵn mà reviewer/extractor mới bỏ sót nhưng baseline bắt được | (a) = 0; (b) candidate <= baseline; (c) = 0 | `experiment_trials`, finding của **detector thuộc suite** | tự động |
| G3 AI paired, VALIDATION | `ai_pairwise_win_rate` | điểm mỗi case (trung bình hai thứ tự, mọi replicate); CI 95% cluster bootstrap theo case | non-inferior: cận dưới >= 0.45; muốn tuyên bố cải thiện: cận dưới > 0.50 | `scores` | tự động, chỉ khi judge đã hiệu chỉnh |
| G4 chi phí, latency | tỉ số candidate/baseline | cost mọi invocation của arm (không tính judge của suite) / số trial không có BLOCKER theo detector của suite; p95 tổng `latency_ms` mỗi trial (nearest-rank), không tính chờ slot | cost <= 1.2x; p95 <= 1.3x; 0 trial đạt = fail | `model_invocations` | tự động |
| G5 HOLDOUT | cùng hướng | `eval` one-shot: lint n-gram/canary, rồi win rate điểm và BLOCKER | lint đạt, win rate >= 0.50 [PROPOSAL định nghĩa "cùng hướng"] và không có BLOCKER mới | `holdout_evaluations` ở `nie_eval`, chỉ pass/fail | tự động |
| G6 **phán đoán của chủ dự án** trên cặp mù | win rate người | >= 40 cặp phán đoán, giao thức ở file 11 | điểm >= 0.50; **không kèm tuyên bố chất lượng** | `reader_ratings` | chủ dự án xác nhận study hợp lệ |
| G7 chủ dự án | quyết định | `approvals(subject_type='CANDIDATE')` có lý do, ghi ở `nie` qua `application`; controller đọc rồi ghi kết quả vào `gate_results` | `APPROVE` | `approvals` (`nie`) | chủ dự án |

G6 chỉ được gọi là non-inferiority khi experiment manifest khai trước `human_protocol.claim = NON_INFERIORITY_ONLY`, margin δ và số phán đoán đủ cho δ đó, và cận dưới CI 95% của win rate > 0.5 − δ (ví dụ δ = 0.10 cần khoảng 190 phán đoán độc lập để có power 80% khi hai bản ngang nhau; nhiều hơn khi có cụm). Không đạt điều kiện này thì báo cáo ghi `OWNER_JUDGEMENT`: chủ dự án chọn dùng bản mới, không phải bằng chứng nó không kém hơn.

Bảng dưới áp cho **candidate của Evolution**:

| `change_level` | Gate bắt buộc |
|---|---|
| 1, không đụng văn (tham số vận hành không đổi nội dung sinh) | G0, G1, G2, G3, G4, G5; tự promote chỉ khi OD-13 bật và judge đã hiệu chỉnh (OD-13 mặc định **tắt**, khi tắt vẫn cần G7) |
| 1, đụng văn (prompt/tham số của planner, writer, editor) | thêm G6 |
| 2, 3 | G0..G5, G7; thêm G6 nếu đụng văn (retrieval, memory, routing writer) |
| 4, hoặc rights/security/privacy/schema/benchmark | G0..G7 |

Release không đến từ candidate: (a) release tự tạo khi deploy chỉ cần G0, G1 (mục 5); (b) chủ dự án tự đổi cấu hình, gồm template hoặc routing của reviewer/extractor (level 4): G0, G1, detection probe G2(c) và approval ghi lại [PROPOSAL].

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
  O->>R: import release_id (từ nie_exp)
  R->>R: tính lại hash, chép manifest, bundle, bằng chứng gate vào nie
  O->>R: canary release_id, branch, 5 chương
  R->>R: kiểm gate đã pass, ghi scope_branch_id và canary_start_seq (code/schema lệch thì cảnh báo)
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
| 2. Import rồi mở canary | `python -m nie_core.releases import <release_id>`; `... canary <release_id> --branch <id> --chapters 5` | hash khớp; ghi `scope_branch_id`, `canary_start_seq` |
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
| Đổi thứ tự khoá, CRLF, NFD trong prompt; `1.0` so với `1`; khác `parent_release_id`, `created_at` | cùng hash (golden vector) |
| Deploy build mới rồi chạy run, rồi rollback | run không fail; `repro_level` và cảnh báo được ghi |
| `canary` một release chưa `import` | bị từ chối |
| Run trên branch khác `scope_branch_id` khi có canary | dùng `stable` |
| Experiment thứ 11 trên một VALIDATION version | bị từ chối freeze |
| Bundle của candidate chép đoạn HOLDOUT | G5 fail trong `eval` |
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
