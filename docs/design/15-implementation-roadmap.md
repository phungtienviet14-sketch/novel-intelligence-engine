# 15 — Roadmap triển khai

Roadmap cho **một lập trình viên**, tiến hoá tại chỗ ứng dụng đã có ở `Documents\novel-intelligence-engine` (ADR-013). Thứ tự ưu tiên là **bịt rủi ro trước, thêm khả năng sau**: các lỗi đang tồn tại (D1–D10, xem `01-discovery-report.md`) được sửa trước khi xây lõi mới. Thời lượng là ước lượng [ASSUMPTION], không phải cam kết.

Chỉ bắt đầu một phase khi: (1) bạn đã duyệt thiết kế, (2) các quyết định "cần trước" của phase đó trong `16-open-decisions.md` đã có câu trả lời, (3) exit criteria của phase trước đã được chạy và quan sát thấy đạt.

## 1. Tổng quan

| Phase | Nội dung | Ước lượng | Cần quyết trước | Ứng với PACK |
|---|---|---|---|---|
| P0 | Baseline: commit và remote riêng (đã xong), backup + restore drill, integration test | 0,5 tuần | OD-10 | Phase 0 |
| P1 | Sửa lỗi an toàn trên code hiện tại | 1–2 tuần | OD-01, OD-02, OD-03 | (mới) |
| P2 | Traceability: gateway port, ledger, release manifest | 2 tuần | OD-07 | Phase 1 |
| P3a | Đường commit: branch, commit, draft, finding, approval | 3 tuần | OD-11 | Phase 2 |
| P3b | Tri thức: entity, assertion, evidence | 3 tuần | | Phase 2 |
| P3c | Tri thức nhân vật và context pack | 2–3 tuần | | Phase 2 |
| P4 | Hai chế độ viết trên lõi mới, UI duyệt | 4–5 tuần | OD-08 | Phase 3 |
| P5 | Hệ chất lượng và baseline | 2–3 tuần | OD-04, OD-05, OD-12 | Phase 4 |
| P6 | Evolution chỉ-cấu-hình | 3 tuần | OD-13 | Phase 5 |
| P7 | Nâng cao: Jev shadow, retrieval, topology, đề xuất code | mở | OD-06, OD-09 | Phase 6 |

```mermaid
flowchart LR
  P0["P0 Baseline"] --> P1["P1 An toàn"]
  P1 --> P2["P2 Traceability"]
  P2 --> P3a["P3a Đường commit"]
  P3a --> P3b["P3b Entity/Assertion"]
  P3b --> P3c["P3c Tri thức/Context"]
  P3c --> P4["P4 Hai chế độ viết"]
  P2 --> P5["P5 Chất lượng"]
  P4 --> P5
  P5 --> P6["P6 Evolution config"]
  P6 --> P7["P7 Nâng cao"]
```

P3 và P4 cộng lại khoảng **3 tháng**; cả P0–P6 khoảng 20,5–24,5 tuần [ASSUMPTION]. OD-01…OD-13 đã được chấp nhận theo khuyến nghị (`16-open-decisions.md`); với các OD ở cột "Cần quyết trước", việc còn lại chỉ là những hành động chủ dự án phải tự làm hoặc xác nhận riêng (grant, consent theo project, nạp tiền).

**Hoãn cho tới khi cần** (bảng nào migration đã tạo sẵn thì để trống, chưa viết code dùng; không nằm trong exit criteria của phase nào trước đó): `temporal_relations`, `event_participants`, `narrative_summaries`; `llm_slots` (dùng semaphore trong process cho tới khi `exp-worker` chạy); channel `canary`/`experiment` (P6); React.

## 2. P0 — Baseline (không đổi hành vi)

Hiện trạng: commit và push **đã xong** [VERIFIED 2026-12-10: `git log` có `72df828`, `7e58b25`; `main` theo dõi `origin/main`; remote riêng tư theo ghi nhận của bên điều phối]. **Chưa xong:** backup, restore drill và integration test.

1. Commit baseline và push lên remote riêng tư: đã xong. `docs/images` không được git theo dõi; xem nội dung trước nếu định thêm vào.
2. Backup `data/originals`, `data/artifacts` (nếu có) và volume PostgreSQL (nếu đã có dữ liệu) sang ổ khác; thử khôi phục một lần (`14-observability-cost-and-operations.md` mục 8).
3. Chạy lại unit test, ghi kết quả; khởi động Docker và chạy integration test **trên database scratch** để có baseline (đợt khảo sát này chưa chạy).
4. `docs/design/` trong app repo đã có bản nháp của `design/` (ADR từ 013, OD-10): chép lại bản đã sửa sau đợt rà soát.

**Exit:** có commit và remote (đã đạt); bản ghi kết quả unit + integration test; restore thử thành công.
**Rollback:** không cần (không đổi hành vi).

## 3. P1 — Sửa lỗi an toàn (phase tiếp theo tối thiểu và an toàn)

Làm trên cấu trúc hiện tại, chưa refactor module. Mỗi mục viết test trước, một commit riêng.

| # | Việc | Lỗi | File chính | Test chấp nhận |
|---|---|---|---|---|
| 1.1 | Migration `0005` (`04-domain-and-data-model.md` mục 8): `rights_grants`, `egress_events`, `budget_accounts`, bảng `model_invocations` tối thiểu (reservation + invocation), `writing_runs` thêm `lease_epoch`, `held_chapter_json`, `waiting_for_input`. Kiểm tra quyền khi tạo continuation, khi enqueue run, và **ngay trước mỗi lần gọi model, kể cả mỗi lần thử lại**. Project continuation cũ → `UNKNOWN` | D1 | `llm/budget.py`, `llm/openai_compat.py`, `source/importer.py`, `services/writing.py`, migration mới | Project continuation không có grant: 0 request tới provider (kiểm bằng client giả đếm lời gọi); thu hồi giữa hai lần thử thì không có lần thử sau |
| 1.2 | Không commit chương còn blocking issue; giữ draft (`held_chapter_json`), run sang `waiting_for_input`. Run đang chờ vẫn tính là run hoạt động (unique index và tập trạng thái huỷ được). Thêm thao tác duyệt/viết lại tối thiểu | D2 | `writing/engine.py`, `writing/runner.py`, `writing/store.py`, `services/writing.py`, router | Chương mâu thuẫn nặng: `chapters`, `canon_facts`, `canon_threads` không đổi; không tạo được run thứ hai khi run đang chờ |
| 1.3 | Judge fail-closed: JSON hỏng sau 1 lần sửa → blocking `review.unavailable`, không bỏ qua được, chỉ chạy lại review; severity so khớp theo tập đóng, giá trị lạ → blocking | D3 | `writing/engine.py:369-402` | Judge trả rác 2 lần → chương không được commit, không có thao tác duyệt vượt qua |
| 1.4 | Heartbeat chỉ cho run đang thực thi; thêm `lease_epoch`, mọi ghi trạng thái kèm điều kiện epoch | D4, D7 | `workers/src/nie_worker/main.py`, `writing/runner.py` | Giả lập `execute_run` ném lỗi: run được claim lại; worker cũ ghi muộn bị từ chối |
| 1.5 | Đặt trước ngân sách bằng một `UPDATE` có điều kiện, kèm một hàng `model_invocations` `RESERVED`; settle sau; timeout → ghi `OUTCOME_UNKNOWN` ở mức đã đặt; reaper đối soát hàng `RESERVED` bị bỏ rơi | D6 | `llm/budget.py`, `llm/openai_compat.py` | 2 luồng gọi song song sát trần: tổng không vượt limit; crash giữa reserve và settle không để `reserved_usd` kẹt |
| 1.6 | Chương EPUB định danh theo (volume, chapter, position), mọi nơi đang đọc theo `number` chuyển sang position/ordinal; import phát hiện trùng số thì báo lỗi, không bỏ chương. `0005` backfill `position` **trước** khi đổi PK; `revision_label` = `sha12-p{parser_version}`, dedupe theo (sha, parser_version) | D8 | `source/epub.py`, `source/importer.py` (gồm `create_continuation`), `source/study.py`, `writing/store.py` | EPUB tổng hợp 2 quyển đánh số lại: giữ đủ chương, study và continuation đúng chương; parse lại cùng file không vấp unique |
| 1.7 | Dry run không ghi vào project thật (cờ `is_dry_run` trên project, mock chỉ chạy với project dry-run) | D9 | `services/writing.py`, `writing/runner.py` | Provider mock trên project thật → bị từ chối |
| 1.8 | `hide_parameters=True`; sửa README/ARCHITECTURE cho đúng hiện trạng | D1, D10 | `db/session.py`, docs | Lỗi DB giả lập không in nội dung chương vào log |
| 1.9 | CLI `nie rights grant\|revoke\|status` (validate theo `specs/rights-grant.v1.schema.json`, ghi log) và màn/cờ **consent** khi tạo project (cả hai chế độ), hiển thị provider rồi ghi grant cho nội dung project (OD-03). Project original cũ cần grant `OWN_WORK`. Thu hồi: run bị chặn trước lệnh gọi kế tiếp và giữ trạng thái chờ, không bị huỷ (`BLOCKED_RIGHTS` từ P2) | D1 | CLI mới, `source/cli.py`, `services/projects.py`, `services/writing.py` | Grant sai schema bị từ chối; chưa consent → brief và draft không rời máy; continuation có brief của chủ dự án chạy được khi đủ grant sách và grant nội dung project |
| 1.10 | Loại fact và thread của chương `accepted_with_flags` khỏi ngữ cảnh sinh (chưa đợi quarantine ở P3a) | D2 | `writing/store.py` | Project có chương gắn cờ: prompt kế tiếp không chứa fact/thread của chương đó |

**Quyết định cho 1.10.** Chương gắn cờ không đóng góp gì vào canon dùng làm ngữ cảnh: không thêm fact, không mở thread, **và không đóng thread**. Thread do chương sạch mở rồi bị chương gắn cờ "đóng" **vẫn là thread đang mở**, và một chương sạch sau đó đóng được nó. Lý do: lệnh đóng cũng là một delta của chương không qua kiểm duyệt; thread mở thừa thì chương sạch sau còn đóng được, thread đóng nhầm thì mất luôn. Lọc khi đọc (`writing/store.py`), không xoá hay sửa dữ liệu, nên backfill P3a vẫn đủ nguyên liệu. Fact hay thread mà chương sạch sau nêu lại thì được tính, dù chương gắn cờ đã nêu trước. Tóm tắt và đoạn cuối chương gắn cờ vẫn vào ngữ cảnh vì truyện phải nối tiếp được. Kế hoạch chương đã lưu từ trước không được lập lại.

**Exit:** toàn bộ test cũ và mới xanh (unit + integration trên DB scratch); chạy tay một run mock trên project dry-run; xác nhận không có request ra ngoài khi thiếu grant; chủ dự án ghi và thu hồi được grant bằng CLI mà không phải viết SQL.
**Rollback:** backup trước khi nâng cấp; revert commit rồi `alembic downgrade` 0005. Bậc này **có** đụng bảng cũ (`writing_runs`, `writing_projects`, PK của `source_chapters`, unique của `source_revisions`): downgrade làm mất grant, ledger và `held_chapter_json`, và thất bại nếu đã có hai chương trùng `number`; khi đó restore dump. Hành vi auto-commit chương lỗi **không** được khôi phục bằng cờ cấu hình.

Chi phí tiền cho P1: 0 USD (dùng mock).

Ghi chú tương thích: test hiện tại `test_writing_engine.py` đang khẳng định chương gắn cờ được commit; test đó phải đổi theo quyết định OD-01.

## 4. P2 — Traceability

1. Tách `gateway/` từ `llm/`: `GenerationProvider`, request có segment `INSTRUCTION`/`UNTRUSTED_DATA`, `finish_reason`, usage cache hit/miss, `model_returned` (`08-model-gateway-and-decision-interface.md`). Policy egress được đánh giá lại sau khi lấy slot và trước **mỗi** lần thử.
2. Mở rộng `model_invocations` (đã tạo ở P1), thêm `step_attempt` (trần retry theo `(step_id, call_key, step_attempt)`), `artifacts`; ngừng ghi `llm_usage` sau backfill. Giới hạn đồng thời bằng semaphore trong process.
3. Prompt chuyển ra `prompts/` có version; `harness_releases`, `release_channels` (chỉ `stable`); mọi run gắn `release_id`. Deploy đổi code hoặc schema **tự tạo release** (cấu hình hiện tại + commit/schema truyền qua build arg, vì `.dockerignore` loại `.git`) và chuyển `stable` sau G0/G1; lệch code/schema chỉ ghi `repro_level` và cảnh báo, không làm run thất bại.
4. `canon_branches` tối thiểu (một nhánh `main` mỗi project, migration `0006`) để FK và khoá một-run-hoạt-động đúng; `workflow_runs`/`workflow_steps` thay `writing_runs`; checkpoint theo từng lời gọi để resume không trả tiền lại. Run `waiting_for_input` chuyển thành `WAITING_FOR_INPUT`, giữ nguyên chương đang chờ.
5. Test import-linter (cấm thêm `requests`, `urllib.request`, `http.client`, `socket` ngoài adapter; tầng dưới khai báo port `ReleaseRouteLookup`, `RunFence`/`StepCompletion`, `FindingSink`, do application/worker tiêm vào); bỏ Redis (OD-07).

**Exit:** từ một chương bất kỳ truy ngược được release, prompt, request/response; kill worker giữa chương rồi khởi động lại: số lời gọi lặp ≤ 1; run bị `PAUSED` vì hết lượt retry vẫn có lượt mới khi resume; deploy một thay đổi code không làm run mới thất bại; số container không tăng.
**Rollback:** image cũ; `alembic downgrade` 0006 chỉ an toàn khi code mới chưa ghi dữ liệu, ngược lại restore dump. `writing_runs` và `llm_usage` còn nguyên tới `0010`.

## 5. P3 — Canon và knowledge

Chia ba bước dọc; **sau mỗi bước vẫn viết được chương** (test end-to-end bằng mock là một phần exit của từng bước). Migration canon (`04-domain-and-data-model.md` mục 8) chạy đầu P3a; bảng của P3b, P3c tạo sẵn nhưng chưa dùng.

### 5.1 P3a — Đường commit

> Đã làm (2026-12-12), trên cấu trúc hiện tại: sửa chương giữ bản cũ (0013); nhánh `main` và sổ
> `canon_commits` ghi ai duyệt (0014, có backfill); `drafts`, `findings`, `approvals` (0015), lỗi "chưa
> kiểm duyệt" không dismiss được; `writing/store.py` là đường ghi canon duy nhất (đóng vai `CommitService`);
> "công nhận" chương cũ. Khác thiết kế: giữ `writing_runs` (chưa có `workflow_runs`), draft nằm trong
> JSONB chứ không phải artifact, chưa revalidate theo `head_seq`.

1. `canon_commits` và phần còn lại của `canon_branches`, `drafts`, `findings`, `approvals`, `chapter_revisions`; `CommitService` là đường ghi canon duy nhất. Engine hiện có commit qua `CommitService`, fact giữ dạng `legacy.statement` và được đọc từ `assertions` (ngoại lệ tạm thời: tới P3b engine cũ còn ghi `legacy.statement` và thread không có quote evidence).
2. Đường commit chọn theo trạng thái draft: `HUMAN_REVIEW` cần `approvals` gắn hash và ghi `approval_mode=HUMAN`; `REVIEWING` chỉ commit khi nhánh `AUTO_GATED` có phê duyệt đứng hợp lệ (`06-narrative-memory-and-canon.md`).
3. Backfill: nhánh, commit, `canon_facts`, `canon_threads`; chương gắn cờ **không** tạo thêm hàng chương, finding gắn vào chương sẵn có và thao tác "acknowledge legacy chapter" (commit `CORRECTION` được phép trên nhánh `FROZEN`) nâng fact và mở nhánh; `held_chapter_json` → draft `HUMAN_REVIEW` + run `WAITING_FOR_INPUT`, đếm đủ số dòng trước khi bỏ `writing_runs`. Genre profile là `xianxia_vi`.

**Exit:** draft `QUALITY_BLOCKED` trên nhánh `AUTO_GATED` được chủ dự án duyệt thì commit với `approval_mode=HUMAN`; blocker `review.unavailable` không dismiss được; chương giữ từ P1 xuất hiện trong hàng chờ duyệt; sửa lỗi chính tả chương đã commit bằng `CORRECTION`, không phải fork; số đếm backfill khớp.
**Rollback:** restore backup trước migration; bảng cũ chưa bị xoá.

### 5.2 P3b — Entity, assertion, evidence

> Đã làm bản gọn (2026-12-12, migration 0016): trích riêng sau kiểm duyệt, chỉ giữ điều có câu trích
> nguyên văn; `entities`, `entity_aliases`, `entity_merges`, `assertions`, `evidence_refs`; gộp hai mục do
> chủ truyện quyết; bỏ chương thì rút lại điều chương đó nói. Chưa có `source_passages`, phân tích lại
> nguồn, tách/sửa alias, `canon_conflicts`.

1. `entities`, `entity_aliases`, `entity_merges`, `assertions`, `evidence_refs`, `canon_conflicts`, `source_passages`, `project_sources`; thao tác `CORRECTION` merge/split/alias và endpoint tương ứng.
2. Extractor tách khỏi reviewer và chạy **trước** bước quyết định; một approval gắn cả hash draft lẫn hash delta. CanonDelta nằm trong artifact tới khi commit; quote phải khớp nguyên văn, quote không khớp thì bỏ assertion đó (finding `INFO`).
3. Phân tích lại nguồn có evidence; continuation đọc được commit `IMPORT`/`CORRECTION` mới của nhánh `SOURCE`; thu hồi grant loại assertion theo lineage `source_revision_ids`.

**Exit:** truy vấn một sự thật trả về evidence; draft bị loại không để lại entity nào; gộp được hai entity trùng; phân tích lại nguồn thì snapshot continuation thấy assertion mới; thu hồi grant thì assertion nguồn biến khỏi snapshot.
**Rollback:** image của P3a (engine vẫn chạy trên `legacy.statement`); restore dump nếu đã commit dữ liệu mới.

### 5.3 P3c — Tri thức nhân vật và context pack

> Đã làm phần đầu (2026-12-12): hồ sơ mới nhất của những ai có tên trong dàn ý được đặt lên đầu ngữ
> cảnh, kèm tối đa 20 fact cũ (ngoài cửa sổ 120) có nhắc tới họ, đánh dấu "(cũ, ch.N)"; điều nhân vật "biết"
> chỉ là một predicate. Chưa có `knowledge_states`, `events`, `threads` kèm
> trích dẫn, context pack nhiều tầng thay cửa sổ 120 fact.

1. `knowledge_states`, `events`, `threads`; mỗi mục (kể cả mở/đóng thread) có quote evidence.
2. Context pack theo tầng, thay cửa sổ "120 fact mới nhất"; có một tầng cho `legacy.statement` đã `ACCEPTED` với phần token cố định; yêu cầu cứng về `life_status`/`location` chỉ áp cho entity đã có assertion loại đó.

**Exit:** bộ test canary không rò thông tin sau boundary; bất biến pinned còn nguyên sau 200 chương tổng hợp; context pack của project đã migrate vẫn chứa fact cũ.
**Rollback:** image của P3b; context pack là dữ liệu dẫn xuất, không cần migrate ngược.

## 6. P4 — Hai chế độ viết

> Đã làm phần cốt lõi (2026-12-12, migration 0017): `planning_artifacts` lưu các hướng đi đã đề xuất và hướng đã chọn;
> chủ truyện bật "chọn hướng" khi tạo truyện hoặc bấm "Xin hướng đi mới", truyện dừng trước chương kế, hiện 2–4 hướng,
> hướng đã chọn (kèm ý riêng) được ghi vào bible và các chương chưa viết được lập lại; yêu cầu khi viết lại một chương;
> gỡ một điều ghi sai khỏi hồ sơ. Chưa làm: tách các pass phân tích nguồn, boundary snapshot, `project_sources` /
> `passage_alignments`, xem diff trong giao diện, concept/plot/style artifacts.

1. Original: intake → concept alternatives → story bible → plot architecture → scene plan → draft (`05-two-writing-modes.md`).
2. Continuation: rights → ingestion/edition → phân tích nhiều pass → boundary snapshot → 2–4 hướng đi → bạn chọn → branch.
3. UI duyệt: diff, findings, accept/reject/request changes, sửa tri thức trích xuất, xem evidence (OD-08; mở rộng trang tĩnh, React hoãn tới khi cần).
4. `planning_artifacts` cho concept, bible, plot, boundary snapshot, strategy, style profile, coverage report; nhiều edition/bản dịch qua `project_sources` và `passage_alignments` (căn chỉnh có thể làm tay).

**Exit:** cả hai chế độ tạo được artifact duyệt được, truy vết được, còn nguyên sau khi khởi động lại; test chéo nhánh không nhiễm canon; continuation không có grant bị chặn ở mọi điểm enforcement; một nhánh `SOURCE` lấy được evidence từ hai revision.
**Rollback:** image cũ trong khi chưa chạy `0010`. `0010` (cuối P4) không có downgrade: chỉ chạy sau restore drill thành công và sau khi đã xuất `legacy_export`.

## 7. P5 — Chất lượng và baseline

> Đã làm bản gọn (2026-12-12, migration 0018, đánh số khác dự kiến): `evaluation_pairs`/`evaluation_ratings` cho so sánh
> mù một người chấm (vị trí xếp ngẫu nhiên, nhãn nhóm không bao giờ gửi tới trình duyệt khi chấm); báo cáo tỉ lệ thắng với
> khoảng rộng hơn của Wilson và bootstrap theo cụm (`nie_core/evaluation/stats.py`); số liệu đọc từ sổ chi phí và
> findings (tỉ lệ bản nháp bị chặn, chi phí mỗi chương, p95 độ trễ, tỉ lệ thử lại, điều bị bỏ vì thiếu trích dẫn).
> Chưa làm: bộ benchmark DEV/VALIDATION/HOLDOUT (cần văn bản có quyền do bạn chọn), validator V-CAN-*, AI judge hai
> chiều đã hiệu chỉnh, database `nie_eval`, case continuity cài lỗi.

Bộ benchmark (DEV 30 / VALIDATION 40 / HOLDOUT 30 + 12 case continuity cài lỗi, chỉ dùng văn bản có quyền), validator tất định, AI judge mù hai chiều, công cụ human study, hiệu chỉnh judge với nhãn của bạn (`11-evaluation-and-human-benchmark.md`). Migration `0011` tạo `evaluation_runs`/`evaluation_outputs` để điểm baseline và cặp cho người đọc có chỗ gắn mà chưa cần `experiment_trials`. Holdout chạy trong database `nie_eval`; mỗi phiên bản dataset có một project synthetic với `rights_grants` thật (`BENCHMARK_USE`, `EXTERNAL_PROCESSING`) nên đi qua cùng cổng egress; run kind `EVALUATION`.

**Exit:** baseline của release `stable` được đo và chạy lại được; độ đồng thuận judge–người được báo cáo; chi phí/chương đo từ ledger thay cho ước lượng ở `14-observability-cost-and-operations.md`; backup đã gồm `nie_eval`.
**Rollback:** `alembic downgrade` 0011 (chỉ bảng mới); mất dữ liệu đánh giá nên dump trước.

Lưu ý khối lượng: soạn benchmark là công việc viết tay, thường lâu hơn phần code. Nếu thiếu thời gian, giảm còn DEV 15 / VALIDATION 20 / HOLDOUT 15 và **không** tuyên bố gì về chất lượng.

## 8. P6 — Evolution chỉ-cấu-hình

Taxonomy và findings → phân cụm bằng SQL → hypothesis → candidate là patch khai báo → `exp-worker` với role/DB riêng → gate G0–G7 → `releases import` (chép manifest, prompt bundle, bằng chứng gate từ `nie_exp` sang `nie`, tính lại hash) → channel canary/stable → rollback (`09-evolution-engine.md`, `10-experiment-versioning-and-promotion.md`). Ba database `nie`, `nie_exp`, `nie_eval` cùng schema Alembic; gate do role `nie_ctl` tính; `promotions` và `rollback_events` nằm ở `nie`. Template và model routing của reviewer/extractor không nằm trong allowlist patch của candidate.

**Exit:** một trial mock end-to-end chạy được dưới role `nie_exp`; test chứng minh candidate không ghi được DB production, không đọc được holdout, không đổi được evaluator, không reset được `spent_usd`, không đổi được status candidate hay giả verdict G5; một vòng đầy đủ promote hoặc reject, và một lần rollback diễn tập.
**Rollback:** chuyển con trỏ channel về release trước; tắt profile `experiment`. Production không phụ thuộc `nie_exp` để rollback.

Điều kiện để P6 đáng làm: đã có ≥ 50 chương thật có findings và ngân sách thí nghiệm (OD-04). Nếu chưa, so sánh A/B thủ công bằng công cụ P5 là đủ.

## 9. P7 — Nâng cao (chỉ khi có số đo chỉ ra nhu cầu)

| Hạng mục | Điều kiện mở |
|---|---|
| Jev shadow | ≥ 200 case đã gán nhãn cho một task định tuyến/triage; OD-06 |
| Embedding/vector retrieval | `RETRIEVAL_FAILURE` chiếm phần đáng kể findings |
| Thí nghiệm topology agent | Findings cho thấy lỗi do thứ tự/vai trò, không do prompt |
| Đề xuất thay đổi code (Level 4) | Có sandbox worktree không mạng, không secret; bạn review mọi patch |
| Tách service | Có số đo cho thấy monolith không đáp ứng |

## 10. Ánh xạ acceptance criteria của PACK

| Tiêu chí (PACK docs/16) | Phase |
|---|---|
| Hai chế độ rõ ràng, có test | P4 |
| Rights status chặn derivative generation | P1 |
| Source canon và continuation canon không tự trộn | P3a |
| Knowledge và timeline theo boundary | P3c |
| Draft bị reject không đổi canon | P1 |
| Provider adapter thay được | P2 |
| Tắt Jev không đổi domain logic | P2 (port), P7 (adapter) |
| Mọi run ghi manifest và provenance | P2 |
| Candidate không ghi production/benchmark | P6 |
| Promotion rollback được | P6 |
| Có đánh giá người đọc trước mọi tuyên bố chất lượng | P5 |
| Backup/restore được test trước production | P0, lặp lại hằng tháng |

## Mở/Chưa xác minh

- Thời lượng chưa được kiểm chứng bằng dữ liệu tốc độ làm việc của bạn.
- Integration test của app chưa được chạy trong đợt khảo sát này (Docker daemon không chạy).
