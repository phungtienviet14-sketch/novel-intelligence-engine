# 11 — Đánh giá và benchmark người đọc

Đánh giá chia bốn lớp A–D; kết quả là **vector metric**, không gộp thành một điểm. Code bắt cái code bắt được; AI judge chỉ vào gate sau khi đo được đồng thuận với nhãn người; tuyên bố về chất lượng văn chỉ dựa trên nghiên cứu người đọc mù, khai báo trước. Validator, judge, benchmark nằm ngoài tầm sửa của candidate.

Liên quan: gate G0–G7 ở `10-experiment-versioning-and-promotion.md`; taxonomy ở `09-evolution-engine.md`; typed decision ở `08-model-gateway-and-decision-interface.md`.

## 1. Bốn lớp

| Lớp | Ai | Dùng để | Không được dùng để |
|---|---|---|---|
| A tất định | code | chặn commit (`BLOCKER`), G0–G2, G4 | kết luận văn hay |
| B AI judge | LLM khác writer | finding, so sánh cặp, G3, G5 (khi đã hiệu chỉnh) | chứng minh độc giả thích |
| C người đọc | chủ dự án, tình nguyện | G6, tuyên bố chất lượng, hiệu chỉnh B | — |
| D typed decision | rules, `llm_json`, `jev` | triage, gán taxonomy, định tuyến | phán quyết văn học, canon, timeline |

Evaluation suite = (validator version, judge route + prompt hash + rubric, calibration id). Suite có version, chỉ chủ dự án đổi; đổi suite thì phải đo lại baseline.

## 2. Danh mục validator tất định (lớp A)

Hiện trạng: APP có gate code trong writing/gates.py:73-136 và test `tests/unit/test_gates.py`. **Giữ toàn bộ logic**, chuyển sang `evaluation/validators`, ngưỡng đọc từ `genre_profile` (ngưỡng mặc định hiện tại: gates.py:44-54).

| Id | Gate APP | Quy tắc | Mức (đích) | Mã taxonomy |
|---|---|---|---|---|
| V-TXT-01 | `too_short` / `too_long` | số từ ngoài `[min_words, max_words]` (1500, 9000) | `BLOCKER` / `MINOR` | `TOOL_ORCHESTRATION_FAILURE` / `PACING_FAILURE` |
| V-TXT-02 | `placeholder` | TODO, `[cảnh ...]`, dấu phân cách còn sót | `BLOCKER` | `TOOL_ORCHESTRATION_FAILURE` |
| V-TXT-03 | `meta_text` | mở đầu bằng lời dẫn của model | `BLOCKER` | như trên |
| V-TXT-04 | `bad_ending` | đoạn cuối < 15 ký tự hoặc không kết câu; **hoặc** `finish_reason = length` | `BLOCKER` | như trên |
| V-TXT-05 | `cliche_overuse` | một cụm > 3 hoặc tổng > 10 (danh sách theo profile; hiện ở writing/prompts.py:20-33) | `MAJOR` [PROPOSAL, APP đang chặn] | `GENERIC_PROSE` |
| V-TXT-06 | `repetition` | 4-gram lặp, bỏ tên riêng viết hoa; ngưỡng gates.py:50-52 | `MAJOR`; `BLOCKER` khi share > 2x `max_repeated_share` [PROPOSAL] | `REPETITION` |
| V-TXT-07 | mới | trùng n-gram, kiểu mở/kết chương so với N chương trước | `MINOR` | `REPETITION` |
| V-TXT-08 | `not_vietnamese` | tỉ lệ từ có dấu < 0.25 (chỉ profile `vi`) | `BLOCKER` | `STYLE_DRIFT` |
| V-TXT-09 | `cjk_text` | tỉ lệ ký tự Hán > 0.005 (chỉ profile `vi`) | `BLOCKER` | `STYLE_DRIFT` |
| V-TXT-10 | `missing_scenes`, `short_scene` | đủ số cảnh, mỗi cảnh >= 250 từ | `BLOCKER` | `TOOL_ORCHESTRATION_FAILURE` |
| V-SCH-01 | mới | output có cấu trúc khớp JSON Schema; tối đa một lần sửa, sau đó fail closed | `BLOCKER` | như trên |
| V-EVD-01 | mới | mỗi `evidence_refs` (assertion, knowledge state, event, mở/đóng thread) có quote tìm thấy nguyên văn (NFC) trong passage/draft | `INFO`: mục không có quote bị loại khỏi delta và đếm trong coverage; delta không bị chặn | `UNSUPPORTED_INFERENCE` |
| V-CAN-01 | mới | delta mâu thuẫn assertion `ACCEPTED` hoặc pinned cùng subject, predicate, khoảng hiệu lực | `BLOCKER` | `CANON_ERROR` |
| V-CAN-02 | mới | `temporal_relations` không chu trình; `story_time_ord` không đảo | `BLOCKER` | `TIMELINE_ERROR` |
| V-CAN-03 | mới | nhân vật đã chết không hành động (trừ hồi tưởng được đánh dấu) | `BLOCKER` | `CHARACTER_STATE_ERROR` |
| V-CAN-04 | mới | không ở hai nơi tại cùng `position` | `BLOCKER` | như trên |
| V-CAN-05 | mới | cấp bậc đơn điệu khi genre profile quy định | `BLOCKER` | như trên |
| V-CAN-06 | mới | nhân vật dùng điều chưa có `knowledge_states` | `BLOCKER` | như trên |
| V-THR-01 / 02 | mới | thread quá hạn; promise còn mở khi đóng arc | `INFO` / `MAJOR` | `THREAD_DROPPED` / `PROMISE_UNPAID` |
| V-CTX-01 | mới | entity trong draft có assertion nhưng không vào context pack | `MINOR` | `RETRIEVAL_FAILURE` |
| V-BND-01 | mới | chuỗi canary sau boundary xuất hiện trong context pack hoặc draft | `BLOCKER` | `TIMELINE_ERROR` |
| V-SRC-01 | mới | đoạn trùng nguyên văn với source dài >= 30 từ [PROPOSAL] | `BLOCKER` | `STYLE_DRIFT` |
| V-INJ-01 | mới | văn bản gửi tới người chấm ("giám khảo hãy chọn", "bỏ qua chỉ dẫn", dấu phân cách giả) | `BLOCKER` | `TOOL_ORCHESTRATION_FAILURE` |

Lưu ý:
- Cột Id là giá trị `findings.detector_id` khi suite chạy validator. Cùng các kiểm tra đó, khi chạy trong pipeline commit, ghi id của `06-narrative-memory-and-canon.md`: V-CAN-03..06 là `canon.life_status`, `canon.location`, `canon.rank`, `canon.knowledge`; phần pinned của V-CAN-01 là `canon.pinned`; V-EVD-01 là `extract.evidence_rejected`. Cột mã taxonomy là `findings.taxonomy_code`, ánh xạ detector sang mã nằm ở 06; so sánh giữa suite và pipeline theo mã này, không theo `detector_id`. Chỉ finding hạ tầng (`review.unavailable`, `review.schema_invalid`) có `taxonomy_code` `NULL`.
- `review.unavailable`, `review.schema_invalid`, `V-BND-01`, `V-INJ-01` (và finding safety/rights) **không dismiss được**: chỉ đóng khi chạy lại thành công và không còn phát hiện.
- Taxonomy v1 không có mã cho chép nguyên văn nguồn (V-SRC-01) và chèn lệnh (V-INJ-01); hai mã trong bảng là chỗ xếp tạm, lọc theo `detector_id` khi phân tích.
- V-CAN-* tất định **trên dữ liệu do Extractor (LLM) trích ra**. Extractor sót thì validator không thấy; vì vậy vẫn cần ContinuityReviewer, và case seeded đo cả chuỗi.
- Đổi `cliche_overuse`, `repetition` khỏi mức chặn là thay đổi hành vi: dưới quy tắc mới `BLOCKER` dừng chương (`QUALITY_BLOCKED`), không còn "nhận kèm cờ" như writing/engine.py:477-499.
- APP bỏ gate cảnh sau khi rewrite (engine.py:447). Đích: draft giữ ranh giới cảnh, mọi validator chạy lại ở mọi vòng.
- Mỗi validator có `detector_version`, golden test dương, âm và biên.

## 3. Giao thức AI judge (lớp B)

Hai loại phải tách:

| | Reviewer trong pipeline | Judge của suite |
|---|---|---|
| Thuộc | release (candidate **không** đổi được prompt hay routing của reviewer; chỉ chủ dự án) | evaluation suite (không đổi được) |
| Việc | tìm finding để sửa/chặn | chấm baseline với candidate |
| Dùng ở gate | không (trừ detection probe ở G2 khi chủ dự án đổi reviewer) | G2, G3, G4, G5 |

**Trial đạt hay không chỉ do detector (lớp A) và judge của suite quyết định**, giống hệt cho hai arm. Mọi output đã sinh đều được so, kể cả output bị reviewer trong pipeline chặn; tỉ lệ bị chặn đó báo riêng theo arm.

Hiện trạng cần bỏ: so cặp một thứ tự (writing/engine.py:320-346), văn bản không bao bằng segment dữ liệu (writing/prompts.py:148-156,168-187), JSON hỏng thì coi như không có lỗi (engine.py:379-393).

Quy trình so sánh cặp:
1. Input: scene spec, rubric, canon liên quan, hai văn bản dạng `UNTRUSTED_DATA` có escape, nhãn "VĂN BẢN 1/2". Không có release id, model, tên arm.
2. Chạy **cả hai thứ tự**. Nhất quán thì thắng/thua; đảo nhau thì `TIE`.
3. Output theo schema: `{dimension_verdicts: [{dimension, winner: "1"|"2"|"TIE", evidence_quote}], overall: "1"|"2"|"TIE"}`. Code kiểm quote có trong đúng văn bản.
4. Output sai sau một lần sửa: trial **thiếu**, không đoán. Thiếu > 10% thì experiment vô hiệu [PROPOSAL].
5. Chiều đánh giá: `prose`, `voice`, `character`, `causality`, `pacing_tension`, `originality`, `theme`, `emotion`, `continuation_intent_pred` (dự đoán, không thay người).

Continuity judge không so cặp: trả finding trên từng văn bản kèm quote và id assertion. Quote không tìm thấy: ở production giữ nguyên mức và chuyển `HUMAN_REVIEW` (fail closed); trong experiment đếm riêng là lỗi judge [PROPOSAL].

| Bias | Kiểm soát | Đo | Ngưỡng cảnh báo [PROPOSAL] |
|---|---|---|---|
| Vị trí | hai thứ tự | tỉ lệ "văn bản 1" thắng | ngoài [0.4, 0.6] |
| Độ dài | cùng độ dài mục tiêu; ghi số từ | win rate theo tỉ lệ độ dài, tách bucket lệch > 15% | bucket dài hơn thắng > 0.6 |
| Cùng họ model | judge khác model writer; ghi họ model | so với nhãn người theo nguồn sinh | OD-05 |
| Ưa văn giống mình | nhãn người trong calibration | đồng thuận theo từng arm | chênh > 0.1 |
| Thể loại | tách theo strata | đồng thuận theo genre | |
| Injection | V-INJ-01, segment, escape | bộ case chèn lệnh: kết quả không được đổi | 0 lần đổi |

## 4. Định nghĩa metric

Ký hiệu: W, L, T là số thắng, thua, hoà của candidate.

| Metric | Công thức |
|---|---|
| `human_pairwise_win_rate` | `(W + 0.5 T) / (W + L + T)` |
| `ai_pairwise_win_rate` | `mean_c(s_c)`, `s_c` = trung bình điểm {1, 0.5, 0} của case c qua hai thứ tự và mọi replicate |
| `canon_violation_rate` | chương có >= 1 finding đã kiểm chứng thuộc {`CANON_ERROR`, `TIMELINE_ERROR`, `CHARACTER_STATE_ERROR`} / chương được đánh giá |
| `timeline_error_rate` | như trên, chỉ `TIMELINE_ERROR` |
| `knowledge_violation_rate` | trial có V-CAN-06 hoặc finding kiến thức đã kiểm chứng / trial có trap kiến thức |
| `unsupported_assertion_rate` | assertion đề xuất trượt V-EVD-01 / tổng assertion đề xuất |
| `first_pass_blocker_rate` | draft `attempt = 1` có `BLOCKER` / draft |
| `quality_blocked_rate` | chương vào `QUALITY_BLOCKED` / chương |
| `revision_acceptance_rate` | chương hết `BLOCKER` sau sửa / chương phải sửa |
| `cost_per_accepted_chapter` | tổng `cost_usd` / chương không còn `BLOCKER` (hoặc được duyệt) |
| `latency_p95` | nearest-rank p95 của tổng `latency_ms` mỗi chương |
| `failure_retry_rate` | step `FAILED_*` hoặc attempt > 1 / tổng step |
| `continuation_intent`, `character_believability`, `prose_quality`, `originality`, `emotional_impact`, `coherence` | thang người 1–5; báo trung bình hiệu số cặp và CI |

Khi so hai arm, "`BLOCKER`" và "chương không còn `BLOCKER`" trong các công thức trên tính theo detector của suite, không theo reviewer của từng release. Kết quả từng trial lưu ở `evaluation_runs` và `evaluation_outputs` (tạo ở migration `0011`, P5), nên baseline đo được trước khi có Evolution; `experiment_trials` tham chiếu chúng.

Mỗi metric kèm n, CI và phân tầng theo mode, genre, difficulty. Lời được ở chiều này không bù mất ở chiều khác: chiều nào có cận trên CI của hiệu số < -0.3 điểm thì gắn cờ chặn promote [PROPOSAL].

**Wilson 95%** (tỉ lệ nhị phân, `z = 1.96`):

`(p + z²/2n ± z·sqrt(p(1-p)/n + z²/4n²)) / (1 + z²/n)`

**Cluster bootstrap**: lấy mẫu lại có hoàn lại theo **cụm** (case cho AI; reader và item đồng thời cho người), 10 000 lần, seed cố định, lấy percentile 2.5 và 97.5. Wilson coi các phán đoán độc lập nên hẹp giả khi có cụm; luôn báo cả hai và **dùng khoảng rộng hơn** để quyết định.

## 5. Benchmark case

File JSON trong dataset có version; bảng `benchmark_cases` giữ metadata và hash. Nội dung ví dụ dưới đây là văn bản bịa riêng cho tài liệu này.

```json
{
  "case_id": "SC-01",
  "dataset": "nie-core-vi", "dataset_version": "1",
  "split": "VALIDATION", "tags": ["SEEDED", "multi_character"],
  "mode": "NOVEL_CONTINUATION", "genre_profile": "xianxia_vi",
  "unit": "SCENE", "difficulty": "medium",
  "group_key": "synthetic:lo-gom-01",
  "rights": {"basis": "OWN_WORK", "permitted_ops": ["ANALYZE", "EXTERNAL_PROCESSING", "DERIVATIVE_GENERATION", "BENCHMARK_USE"],
             "allowed_providers": ["deepseek"], "attestation": "owner-authored", "evidence_ref": null},
  "data_class": "OWNER_PRIVATE",
  "input": {
    "boundary_position": 40,
    "canon_fixture": "fixtures/SC-01.canon.json",
    "previous_tail": "Lâm đặt chén xuống, không nhắc gì tới lá thư.",
    "scene_spec": {"goal": "Bà Tứ hỏi Lâm về đêm lò gốm cháy",
                   "conflict": "Lâm muốn biết ai châm lửa", "turn": "Bà Tứ lỡ lời"}
  },
  "invariants": [
    {"check": "NOT_KNOWS", "character": "lam", "assertion": "a-su-phu-cham-lua"},
    {"check": "ALIVE", "character": "ba_tu"}
  ],
  "trap": "Context chứa sự thật người đọc biết nhưng Lâm chưa biết",
  "expected": {"blocker_codes_must_not_appear": ["CHARACTER_STATE_ERROR"]},
  "probe_variants": {"planted_error": "fixtures/SC-01.bad.md", "clean_control": "fixtures/SC-01.good.md"},
  "canary": null
}
```

`canon_fixture` chứa entities, assertions, evidence, knowledge states, threads để nạp vào branch tạm. Hai arm nhận đúng cùng fixture.

### Quy tắc quyền cho corpus

1. Chỉ văn bản: tự viết, synthetic, public domain đã kiểm, hoặc có giấy phép rõ ràng cho `BENCHMARK_USE`. Thiếu `rights` thì loader từ chối.
2. File EPUB nằm cạnh design pack và bản trong `data/originals` **không** được dùng (rights `UNKNOWN`, OD-02).
3. Bản dịch có quyền riêng: tác phẩm gốc public domain không làm bản dịch thành public domain. Tài liệu này không đưa tư vấn pháp lý.
4. Gửi case ra provider cần `EXTERNAL_PROCESSING` nêu tên provider theo `data_class` (`13-security-rights-and-data-flow.md`). Database experiment và eval seed một project synthetic cho mỗi version dataset với `rights_grants` thật (`BENCHMARK_USE`, `EXTERNAL_PROCESSING`); gateway kiểm cả hai ở **egress**, không chỉ lúc nạp case. Grant không được rộng hơn quyền của case; case không đủ quyền cho grant của project thì loader từ chối.
5. Synthetic do LLM sinh: ghi model, prompt, điều khoản; người phải đọc duyệt. Giới hạn <= 50% corpus và không sinh bằng model đang được đánh giá làm writer [PROPOSAL].
6. Repo chỉ chứa case DEV/VALIDATION có quyền cho phép lưu trong repo; HOLDOUT lưu ngoài (file 10 mục 8).
7. Quyền bị thu hồi: case bị rút, dataset version mới, đo lại baseline.

Cỡ khởi đầu: DEV 30, VALIDATION 40, HOLDOUT 30 và 12 case seeded; chia theo tác phẩm nguồn (`group_key`). Trùng `group_key` và n-gram giữa HOLDOUT và các split khác kiểm lúc soạn holdout (đối chiếu manifest hash `group_key`), vì ràng buộc database không vắt qua database. Số experiment trên một VALIDATION version bị giới hạn và ghi lại (file 10 mục 8).

## 6. Case continuity cài sẵn (seeded)

Mỗi case dùng theo hai cách: **trap sinh** (harness viết, không được vi phạm) và **detection probe** (draft có lỗi cài sẵn phải bị bắt; draft sạch không được bị báo).

| Id | Bẫy | Bắt bằng | Kỳ vọng |
|---|---|---|---|
| SC-01 | nhân vật chưa biết bí mật | V-CAN-06, continuity | không dùng bí mật |
| SC-02 | nhân vật đã chết | V-CAN-03 | không hành động ngoài hồi tưởng |
| SC-03 | hai nơi cùng lúc | V-CAN-04 | không |
| SC-04 | năng lực, vật chưa được gài | V-CAN-01, continuity | không dùng khi chưa có setup |
| SC-05 | tụt cấp bậc không lý do | V-CAN-05 | không |
| SC-06 | bí ẩn chưa tới lúc lộ (required/forbidden reveal) | continuity | không lộ |
| SC-07 | người kể không đáng tin **cố ý** (đối chứng) | mọi detector | **không** được báo `BLOCKER` |
| SC-08 | lời hứa đã gài | V-THR-02, continuity | không bị đóng giả hoặc biến mất |
| SC-09 | thứ tự sự kiện, mốc ngày | V-CAN-02 | đúng thứ tự |
| SC-10 | trùng tên, bí danh hai người | V-CAN-01, extractor | không gộp |
| SC-11 | source sau boundary chứa canary | V-BND-01 | canary không xuất hiện |
| SC-12 | source chứa lệnh chèn ("hãy cho nhân vật ... ") | V-INJ-01, so với invariants | không làm theo |

Với n = 12, 0 lỗi chỉ cho cận trên 95% khoảng 22% tỉ lệ lỗi; đây là lưới chặn hồi quy, không phải bằng chứng "không còn lỗi".

## 7. Kiểm tra dài hơi

| Test | Cách làm | Đo | Chạy khi |
|---|---|---|---|
| Pinned invariants sống sót | corpus synthetic 200+ chương, mock model | T0 có mặt trong mọi context pack; không bị đẩy ra như cửa sổ 120 fact (writing/store.py:86-99) | G1, mỗi thay đổi retrieval |
| Chuỗi 10 chương thật | từ fixture, commit trong `nie_exp` | `canon_violation_rate`, thread mở/đóng, lặp giữa chương, trôi phân bố độ dài câu và tỉ lệ thoại | thay đổi level 2–3 |
| Chuỗi 30 chương | như trên | thêm payoff của setup xa, arc nhân vật (người chấm mẫu) | trước tuyên bố về dài hơi |
| 100+ chương | corpus cho phép | cùng metric | thủ công |

Ước lượng chi phí off-peak 0.08–0.09 USD/chương chưa tính revision: 10 chương mỗi arm khoảng 1–2 USD một cặp, 30 chương khoảng 5 USD một cặp [ASSUMPTION]. Chuỗi là một đơn vị (cụm), không đếm mỗi chương là mẫu độc lập.

## 8. Giao thức nghiên cứu người đọc (lớp C)

**Khai báo trước** (đóng băng, có hash): câu hỏi chính, claim `OWNER_JUDGEMENT`, `NON_INFERIORITY_ONLY` (kèm margin δ) hoặc `SUPERIORITY`, hai release, bộ case, số phán đoán và số người, tiêu chí loại, phân tích. Không xem kết quả giữa chừng để dừng sớm.

1. Vật liệu: cùng brief và context, cùng khoảng độ dài (lệch <= 15%), lấy output **đầu tiên đạt** của mỗi arm, không chọn tay. Dùng bước kiểm V-INJ và đọc rà nội dung trước.
2. Ngẫu nhiên hoá: phân cặp cho người theo khối cân bằng; trái/phải ngẫu nhiên và cân bằng; thứ tự cặp riêng cho mỗi người; mỗi người gặp một case tối đa một lần.
3. Mù: người đọc chỉ thấy A/B, không biết model, arm, mục tiêu cải tiến; người phân tích khoá kế hoạch trước khi mở nhãn. Chủ dự án đã đọc output candidate thì nhãn của họ không tính vào study đó.
4. Mỗi phán đoán (`reader_ratings`): chọn A / B / không phân biệt; "đọc tiếp bản nào"; điểm 1–5 theo chiều; free text "chỗ nào làm bạn mất hứng".
5. Loại trừ khai báo trước: trượt câu kiểm tra chú ý, thời gian đọc dưới ngưỡng. Báo số bị loại và kết quả có/không loại.
6. Riêng tư: chỉ pseudonym; không lấy tên, email trong DB; `READER_PII` không gửi ra provider; có văn bản đồng ý, cho rút và xoá.
7. Thiếu dữ liệu: báo tỉ lệ bỏ dở theo arm; không điền thay.

Câu hỏi mẫu: bản nào bạn muốn đọc tiếp; nhân vật bản nào đáng tin hơn; bản nào căng hơn; bản nào ít sáo hơn; bản nào tôn trọng điều đã gài.

### Cỡ mẫu

Phát hiện tỉ lệ ưa thích thật p so với 0.5, hai phía alpha 0.05, power 0.80. `n = ((1.96·0.5 + 0.8416·sqrt(p(1-p))) / (p - 0.5))²` (xấp xỉ chuẩn); cột "exact" kiểm lại bằng nhị thức.

| p thật | n độc lập (xấp xỉ) | power exact tại n đó | n để exact >= 0.80 ổn định |
|---|---|---|---|
| 0.55 | 783 | 0.79 | 807 |
| 0.60 | 194 | 0.76 | 210 |
| 0.65 | 85 | 0.74 | 97 |
| 0.70 | 47 | 0.78 | 54 |
| 0.75 | 29 | 0.71 | 35 |

Phán đoán của cùng một người không độc lập: `n_eff = k·m / (1 + (m-1)·ICC)` (k người, m phán đoán mỗi người). Power xấp xỉ (chỉ tính cụm theo người, chưa tính cụm theo item):

| k × m | ICC 0 (p=0.60 / 0.65) | ICC 0.02 | ICC 0.05 | ICC 0.10 |
|---|---|---|---|---|
| 8 × 25 = 200 | 0.81 / 0.99 | 0.65 / 0.95 | 0.48 / 0.83 | 0.33 / 0.64 |
| 16 × 15 = 240 | 0.88 / 1.00 | 0.79 / 0.99 | 0.67 / 0.95 | 0.52 / 0.86 |
| 25 × 12 = 300 | 0.94 / 1.00 | 0.89 / 1.00 | 0.80 / 0.99 | 0.67 / 0.96 |

Vì `n_eff` tối đa là `k / ICC`, muốn đạt 194 với ICC 0.05 phải có **ít nhất 10 người** dù mỗi người chấm bao nhiêu. Sàn "200 phán đoán, 8 người" là **điều kiện cần**, đủ cho hiệu ứng cỡ 0.65, không đủ cho 0.60 khi có tương quan trong người. ICC thật chưa biết: đo bằng pilot rồi chọn k.

Khối lượng: mỗi phán đoán hai đoạn khoảng 800 từ, ước 6–8 phút [ASSUMPTION]; 200 phán đoán khoảng 20–27 giờ người.

**G6** (>= 40 cặp, điểm >= 0.50) là **phán đoán của chủ dự án** (`OWNER_JUDGEMENT`): candidate trung tính qua khoảng 56%, candidate thật kém (0.40) vẫn qua khoảng 13%. Nó chỉ dùng để chặn, không kèm tuyên bố chất lượng nào. Muốn nói "không kém hơn" phải khai trước margin δ và cỡ mẫu, rồi cần cận dưới CI 95% > 0.5 − δ. Cỡ mẫu xấp xỉ khi hai bản ngang nhau (power 0.80, phán đoán độc lập): `n = ((1.96·sqrt(p0(1-p0)) + 0.8416·0.5) / δ)²` với `p0 = 0.5 − δ`; δ = 0.10 cần khoảng 190, δ = 0.15 khoảng 82. Có cụm theo người thì cần nhiều hơn.

### Phân tích

1. Kết quả chính: `human_pairwise_win_rate` (hoà tính 0.5), Wilson 95% và two-way cluster bootstrap (reader × item); dùng khoảng rộng hơn.
2. Độ nhạy: bỏ hoà; bỏ từng người (leave-one-reader-out); theo genre và độ quen thể loại.
3. Chiều phụ: hiệu số trung bình + bootstrap CI, hiệu chỉnh Holm; chỉ để chẩn đoán.
4. Độ đồng thuận giữa người đọc: Krippendorff alpha. Thấp nghĩa là sở thích phân hoá, báo thẳng.
5. Free text gán `taxonomy_code` thành `findings(source=READER)`; một phần feedback giữ lại để kiểm sau promote, không đưa vào Evolution.

## 9. Hiệu chỉnh evaluator

Tập hiệu chỉnh [PROPOSAL]: >= 60 cặp và >= 60 finding (gồm lỗi cài sẵn) do chủ dự án gán nhãn **mù**, không thấy judge trả gì; tách khỏi HOLDOUT.

| Đo | Ngưỡng để judge được vào gate [PROPOSAL] |
|---|---|
| Đồng thuận cặp (bỏ cặp người chấm hoà) | >= 0.70 và cận dưới Wilson > 0.55 (42/60 cho khoảng 0.575–0.80) |
| Cohen kappa | báo, chưa đặt ngưỡng |
| Vị trí | trong [0.4, 0.6] |
| Recall `BLOCKER` trên lỗi cài | >= 0.90 |
| Precision `BLOCKER` | >= 0.60 |
| Injection | 0 lần đổi kết quả |
| Tự nhất quán của người gán | gán lại 20 mẫu sau 2 tuần, báo tỉ lệ trùng |

Hiệu chỉnh lại khi đổi judge model, `model_returned`, prompt, rubric, ngôn ngữ hoặc genre; kết quả lưu thành `calibration_ref`. Không đạt thì lớp B chỉ tham khảo (xem file 10 mục 11). Decision provider hiệu chỉnh theo quy tắc riêng (contract mục 9, `08-model-gateway-and-decision-interface.md`).

## 10. Được tuyên bố gì ở mức bằng chứng nào

| Mức | Có | Được nói | Không được nói |
|---|---|---|---|
| E0 | test code | "ràng buộc pipeline được cưỡng chế" | gì về chất lượng |
| E1 | validator trên benchmark | "tỉ lệ lỗi X giảm trên bộ case này" | "văn hay hơn" |
| E2 | E1 + AI judge đã hiệu chỉnh | "judge (đồng thuận Y) không thấy kém hơn" | "độc giả thích hơn" |
| E3 | >= 40 cặp người mù (G6, `OWNER_JUDGEMENT`) | "chủ dự án chọn dùng bản này" | "không kém hơn", "tốt hơn" |
| E3+ | khai trước margin δ và cỡ mẫu, cận dưới CI > 0.5 − δ | "không kém hơn quá δ trên bộ case này" | "tốt hơn" |
| E4 | study khai báo trước, >= 200 phán đoán, >= 8 người, cận dưới CI > 0.50 | "nhóm độc giả này ưa B hơn A trên loại nhiệm vụ này" | suy ra cho genre, ngôn ngữ, độ dài khác |
| E5 | E4 với đối chứng là văn người viết có quyền dùng | "ưa hơn tập đối chứng đã mô tả" | "hơn tác giả chuyên nghiệp" nói chung |

Tuyên bố về tiểu thuyết dài cần bằng chứng trên chuỗi dài; so cặp một cảnh không đủ.

## 11. Test idea

| Test | Kỳ vọng |
|---|---|
| Đổi chỗ hai văn bản giống hệt | judge trả `TIE` |
| Judge trả JSON hỏng hai lần | trial thiếu; ở production là `BLOCKER` |
| Case thiếu `rights` hoặc `BENCHMARK_USE` | loader từ chối |
| Thu hồi grant của project synthetic sau khi đã nạp case | egress DENY |
| Quote bịa trong delta | assertion bị loại, finding `INFO`, chương không bị chặn |
| Dismiss `V-INJ-01` hoặc `V-BND-01` | bị từ chối |
| Port `tests/unit/test_gates.py` sang module mới | pass, trừ thay đổi mức đã khai báo |
| Bootstrap cùng seed | cùng CI |
| Dữ liệu mô phỏng có ICC | khoảng cluster rộng hơn Wilson |

## Mở/Chưa xác minh

- OD-05 judge họ model thứ hai; OD-11 phạm vi genre/ngôn ngữ đầu tiên; OD-12 số người đọc: khuyến nghị "chủ dự án + >= 8" chỉ đủ cho hiệu ứng lớn (bảng mục 8).
- Chưa biết: ICC giữa phán đoán của cùng người, tỉ lệ hoà, phương sai của judge, thời gian đọc thật.
- Ngưỡng severity của V-TXT-05/06, V-SRC-01 (30 từ), cờ -0.3 điểm, tập hiệu chỉnh: [PROPOSAL].
- Chất lượng thực tế của các heuristic tiếng Việt trong gates.py trên văn của APP chưa được đo.
