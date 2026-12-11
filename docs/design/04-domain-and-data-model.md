# 04 — Mô hình miền và dữ liệu

Tài liệu này chốt: bounded context và chủ sở hữu bảng, lược đồ PostgreSQL (cột, ràng buộc, index, append-only, cô lập project, tìm kiếm), chuỗi migration Alembic nối tiếp `0004`, quy tắc backfill từ bảng cũ, và quy tắc downgrade/backup.
Một lõi canon dùng cho cả hai chế độ (ADR-014); tên bảng cũ được giữ, thêm cột, backfill rồi mới bỏ (expand/contract).
Ngữ nghĩa canon, evidence, snapshot: `06-narrative-memory-and-canon.md`. State machine, lease, step: `12-workflow-state-machines.md`.

Nhãn: [VERIFIED] đã thấy trong code (kèm `path:line`, tương đối với `Documents\novel-intelligence-engine`); [PROPOSAL] chi tiết do thiết kế này thêm; [ASSUMPTION] chưa đo; [OPEN] cần chủ dự án quyết.

## 1. Hiện trạng (xuất phát điểm)

| Điểm | Sự thật [VERIFIED] |
|---|---|
| Migration | `0001`–`0004`; extension `vector`, `pg_trgm` đã tạo (`migrations/versions/0001_foundation.py:19-20`), chưa có `unaccent` |
| Canon | `canon_facts` = chuỗi tự do + số chương (`packages/nie_core/db/models/writing.py:137-148`); không entity, nhánh, evidence, trạng thái |
| Unique | `chapters(project_id, number)` (`writing.py:119`); một run active mỗi project (`writing.py:183-188`) |
| Source | `source_chapters` PK `(revision_id, number)` (`migrations/versions/0004_source_books.py:38`); EPUB gộp chương trùng số (`packages/nie_core/source/epub.py:108-131`) |
| Draft | `scene_drafts` PK `(project_id, chapter_number, scene_index)`, bị upsert đè (`packages/nie_core/writing/store.py:214-225`) |
| Chi phí | `llm_usage` không có run/step/latency/model trả về (`writing.py:65-78`) |
| Kiểu enum | `text` + `CHECK ... IN` (`packages/nie_core/domain/enums.py:54-57`); giữ quy ước này |
| Role DB | app và migration dùng chung user chủ database (`docker-compose.yml:11`) |

## 2. Bounded context và quyền ghi

Chủ sở hữu ghi và quy tắc phụ thuộc module: `03-c4-architecture.md` mục 4–5. Bảng dưới chỉ ánh xạ context sang bảng và phạm vi cô lập.

| Context (module) | Bảng | Phạm vi |
|---|---|---|
| Project & Rights (`projects`, `policy`) | `writing_projects`, `rights_grants`, `egress_events` | `project_id` |
| Source (`sources`, `knowledge`) | `novel_projects`, `novel_sources`, `source_revisions`, `source_chapters`, `source_passages`, `source_notes`, `project_sources`, `passage_alignments` | `revision_id` (corpus), không có `project_id`; `project_sources` theo `project_id` |
| Canon (`canon`) | `canon_branches`, `canon_commits`, `chapters`, `chapter_revisions`, `entities`, `entity_aliases`, `entity_merges`, `assertions`, `evidence_refs`, `events`, `event_participants`, `temporal_relations`, `knowledge_states`, `threads`, `canon_conflicts`, `narrative_summaries` [PROPOSAL] | `project_id` + `branch_id` |
| Retrieval | `context_packs` | `project_id` + `branch_id` |
| Writing | `chapter_plans`, `planning_artifacts`, `drafts`, `approvals` | `project_id` |
| Evaluation | `findings`, `evaluation_suites`, `benchmark_datasets`, `benchmark_cases`, `evaluation_runs`, `evaluation_outputs`, `scores`, `reader_studies`, `reader_assignments`, `reader_ratings`, `holdout_evaluations` | `findings` theo project; còn lại toàn cục |
| Workflow | `workflow_runs`, `workflow_steps`, `worker_heartbeats` | `project_id` |
| Gateway / Decisions | `model_invocations`, `decision_invocations`, `budget_accounts`, `llm_slots` | `project_id` (trừ ngân sách GLOBAL) |
| Releases / Platform | `prompt_bundles`, `harness_releases`, `release_channels`, `release_status`, `promotions`, `rollback_events`, `artifacts` | toàn cục |
| Application | `decision_log`, `audit_events` | `project_id` nullable ở audit |
| Evolution | `hypotheses`, `candidates`, `experiments`, `experiment_trials`, `gate_results` [PROPOSAL] | toàn cục (DB `nie_exp`) |

Hai nghĩa của "project": `novel_projects` là **corpus nguồn** (một tác phẩm, các ấn bản); `writing_projects` là **project của người dùng** (có `mode`). Cột `project_id` ở mọi bảng mới **luôn** trỏ `writing_projects.id`. Bảng corpus không có `project_id`; một project chỉ đọc được corpus qua các revision đã gắn ở `project_sources` (hàng `PRIMARY` trùng `writing_projects.source_revision_id`).

## 3. Sơ đồ ER

### 3.1 Nguồn và quyền

```mermaid
erDiagram
    novel_projects ||--o{ novel_sources : has
    novel_sources ||--o{ source_revisions : versions
    source_revisions ||--o{ source_chapters : contains
    source_revisions ||--o{ source_passages : segments
    source_revisions ||--o{ source_notes : cached_notes
    source_revisions |o--o{ writing_projects : continued_by
    writing_projects ||--o{ rights_grants : holds
    writing_projects ||--o{ egress_events : logs
    source_revisions |o--o{ rights_grants : scoped_to
    writing_projects ||--o{ project_sources : binds
    source_revisions ||--o{ project_sources : bound_in
    source_passages ||--o{ passage_alignments : aligned
```

### 3.2 Lõi canon

```mermaid
erDiagram
    writing_projects ||--o{ canon_branches : owns
    canon_branches |o--o{ canon_branches : forks
    canon_branches ||--o{ canon_commits : history
    canon_commits ||--o| chapters : publishes
    canon_commits ||--o{ assertions : adds
    chapters ||--o{ chapter_revisions : revised
    entities ||--o{ entity_aliases : named
    entities ||--o{ entity_merges : merged
    events |o--o{ evidence_refs : cites
    knowledge_states |o--o{ evidence_refs : cites
    threads |o--o{ evidence_refs : cites
    entities |o--o{ assertions : subject_of
    assertions ||--o{ evidence_refs : cites
    source_passages |o--o{ evidence_refs : quoted_in
    drafts |o--o{ evidence_refs : quoted_in
    canon_branches ||--o{ events : has
    events ||--o{ event_participants : involves
    entities ||--o{ event_participants : takes_part
    events ||--o{ temporal_relations : ordered
    assertions ||--o{ knowledge_states : known_as
    canon_branches ||--o{ threads : tracks
    canon_branches ||--o{ canon_conflicts : records
```

### 3.3 Viết, workflow, gateway

```mermaid
erDiagram
    writing_projects ||--o{ workflow_runs : runs
    canon_branches |o--o{ workflow_runs : targets
    workflow_runs ||--o{ workflow_steps : steps
    workflow_steps |o--o{ model_invocations : calls
    workflow_steps |o--o{ decision_invocations : decisions
    budget_accounts ||--o{ model_invocations : charged
    egress_events |o--o| model_invocations : authorizes
    harness_releases ||--o{ workflow_runs : pinned_by
    canon_branches ||--o{ context_packs : snapshots
    context_packs |o--o{ drafts : fed
    drafts |o--o{ drafts : revises
    drafts ||--o{ findings : has
    drafts |o--o| canon_commits : committed_as
    canon_branches ||--o{ chapter_plans : plans
    canon_branches |o--o{ planning_artifacts : plans
```

### 3.4 Đánh giá và Evolution

```mermaid
erDiagram
    benchmark_datasets ||--o{ benchmark_cases : contains
    evaluation_suites ||--o{ experiments : judged_by
    benchmark_datasets ||--o{ experiments : uses
    hypotheses ||--o{ candidates : yields
    candidates ||--o{ experiments : tested_in
    experiments ||--o{ experiment_trials : runs
    benchmark_cases ||--o{ experiment_trials : input_of
    evaluation_runs ||--o{ evaluation_outputs : produces
    benchmark_cases ||--o{ evaluation_outputs : input_of
    evaluation_outputs |o--o{ experiment_trials : referenced_by
    evaluation_outputs ||--o{ scores : scored
    evaluation_outputs ||--o{ reader_assignments : compared
    reader_studies ||--o{ reader_assignments : assigns
    reader_assignments ||--o{ reader_ratings : rated
    candidates ||--o{ promotions : promoted_by
```

## 4. Lược đồ

Quy ước: `id uuid PK DEFAULT gen_random_uuid()`, `*_at timestamptz` (mặc định `now()`), trạng thái là `text` + `CHECK`, hash là `char(64)`. Cột đánh dấu `-- P` là [PROPOSAL] (ngoài danh sách cột của contract). DDL là phác thảo, chưa chạy.

### 4.1 Bảng hiện có được mở rộng

```sql
ALTER TABLE writing_projects
  ADD mode text CHECK (mode IN ('ORIGINAL_CREATION','NOVEL_CONTINUATION')),
  ADD approval_policy_default text CHECK (approval_policy_default IN ('HUMAN','AUTO_GATED')),
  ADD genre_profile text,
  ADD data_class text CHECK (data_class IN ('PUBLIC','OWNER_PRIVATE','UNPUBLISHED_DRAFT',
        'LICENSED_SOURCE','UNVERIFIED_SOURCE','READER_PII','SECRET')),
  ADD is_dry_run boolean NOT NULL DEFAULT false;            -- P (D9)
-- sau backfill: 4 cột đầu NOT NULL;
-- CHECK ((mode = 'NOVEL_CONTINUATION') = (source_revision_id IS NOT NULL))

ALTER TABLE source_chapters
  ADD volume_index int, ADD chapter_index int, ADD position int;
-- PK đổi (revision_id, number) -> (revision_id, position)
-- UNIQUE (revision_id, volume_index, chapter_index); `number` giữ lại, không còn unique
-- backfill `position` cho mọi dòng cũ (mục 9.10) TRƯỚC khi đổi PK

ALTER TABLE source_notes
  ADD boundary_position int,                                         -- NOT NULL sau backfill
  ADD prompt_bundle_sha256 char(64) NOT NULL DEFAULT repeat('0',64);   -- P
-- PK (revision_id, level, first_chapter, last_chapter, model, boundary_position, prompt_bundle_sha256)
-- Dòng mới: first_chapter/last_chapter là ordinal chương (không phải số in trong tiêu đề)

ALTER TABLE source_revisions ADD CONSTRAINT uq_rev_file_parser       -- P
  UNIQUE (source_id, file_sha256, parser_version);                   -- thay (source_id, file_sha256)
-- revision_label = '<sha12>-p<parser_version>' (reparse không đụng uq (source_id, revision_label)); dedupe theo (sha, parser_version)

ALTER TABLE chapter_plans
  ADD branch_id uuid, ADD version int NOT NULL DEFAULT 1,
  ADD status text NOT NULL DEFAULT 'DRAFT' CHECK (status IN ('DRAFT','APPROVED','SUPERSEDED'));  -- P giá trị
-- UNIQUE (branch_id, number, version); UNIQUE (branch_id, number) WHERE status = 'APPROVED'
ALTER TABLE chapter_plans DROP CONSTRAINT uq_chapter_plans_project_id_number;  -- unique cũ (project_id, number); chạy ở 0009

ALTER TABLE chapters
  ADD branch_id uuid, ADD commit_id uuid, ADD draft_id uuid,
  ADD position int;                                                  -- P: vị trí tự sự của chương
-- sau backfill: branch_id, commit_id NOT NULL; UNIQUE (branch_id, number); bỏ UNIQUE (project_id, number)
-- FK (commit_id, branch_id) -> canon_commits(id, branch_id)
-- UNIQUE (id, project_id): đích FK ghép của findings và chapter_revisions

ALTER TABLE decision_log ADD branch_id uuid, ADD run_id uuid;          -- P
```

`position` [PROPOSAL]: `position = ordinal_chương * 10000 + paragraph_index` (`ordinal` 1-based theo thứ tự đọc; paragraph 0 = đầu chương). `source_chapters.position = ordinal * 10000`. Chương được viết tiếp nhận ordinal kế tiếp boundary (`chapters.position = ordinal * 10000`). Import từ chối chương có từ 10000 đoạn trở lên.

`bible_md`, `first_chapter` được giữ: `bible_md` là view dẫn xuất (không còn là nguồn sự thật), `first_chapter` suy ra từ boundary.

### 4.2 Quyền và egress

```sql
CREATE TABLE rights_grants (
  id uuid PRIMARY KEY, project_id uuid NOT NULL REFERENCES writing_projects(id),
  source_revision_id uuid NULL REFERENCES source_revisions(id),
  basis text NOT NULL CHECK (basis IN ('OWN_WORK','LICENSE','PUBLIC_DOMAIN',
        'WRITTEN_PERMISSION','RESEARCH_EXCEPTION','NONE')),
  permitted_ops text[] NOT NULL CHECK (permitted_ops <@ ARRAY['INGEST','ANALYZE',
        'EXTERNAL_PROCESSING','DERIVATIVE_GENERATION','EXPORT','BENCHMARK_USE']),
  allowed_providers text[] NOT NULL DEFAULT '{}',
  attestation_text text NOT NULL, evidence_ref text, territory text,
  effective_from timestamptz NOT NULL, expires_at timestamptz, revoked_at timestamptz,
  created_by text NOT NULL, created_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX ON rights_grants (project_id, source_revision_id) WHERE revoked_at IS NULL;
-- append-only; chỉ revoked_at được ghi một lần (NULL -> giá trị)
-- Tạo project (cả hai mode) ghi grant nội dung project (source_revision_id NULL), nêu provider,
-- sau màn đồng ý / flag tường minh (13-security-rights-and-data-flow.md)

CREATE TABLE egress_events (
  id uuid PRIMARY KEY, project_id uuid NOT NULL, provider text NOT NULL, model text NOT NULL,
  data_class text NOT NULL, source_revision_ids uuid[] NOT NULL DEFAULT '{}',
  decision text NOT NULL CHECK (decision IN ('ALLOW','DENY')), reason text NOT NULL,
  policy_version text NOT NULL, invocation_id uuid NULL, at timestamptz NOT NULL DEFAULT now());
CREATE INDEX ON egress_events (project_id, at DESC);   -- append-only
```

Lời gọi của thí nghiệm, eval, judge và `HypothesisDesigner` cũng có `project_id`: project synthetic của phiên bản dataset (mục 4.10), nên đi qua cùng quy tắc egress; `BENCHMARK_USE` được đánh giá tại egress, không chỉ lúc nạp case.

Trạng thái quyền **dẫn xuất**, không lưu cột. Quy tắc đánh giá: `13-security-rights-and-data-flow.md`; bảng chuyển trạng thái: `12-workflow-state-machines.md`.

### 4.3 Passage

```sql
CREATE TABLE source_passages (
  id uuid PRIMARY KEY, revision_id uuid NOT NULL REFERENCES source_revisions(id) ON DELETE CASCADE,
  chapter_number int NOT NULL, volume_index int NOT NULL, paragraph_index int NOT NULL,
  position int NOT NULL, char_start int NOT NULL, char_end int NOT NULL CHECK (char_end > char_start),
  text text NOT NULL, sha256 char(64) NOT NULL,
  UNIQUE (revision_id, position));
```

Passage = đoạn văn tách theo `\n\n` của `source_chapters.body` (parser đã nối bằng `\n\n`, `packages/nie_core/source/epub.py:83-95`); `char_start/end` là offset trong `body`. Bảng bất biến: parser đổi thì tạo `source_revisions` mới.

Nhiều ấn bản, bản dịch: mỗi bản là một `source_revisions` riêng, gắn vào project bằng `project_sources`.

```sql
CREATE TABLE project_sources (
  project_id uuid NOT NULL REFERENCES writing_projects(id),
  revision_id uuid NOT NULL REFERENCES source_revisions(id),
  role text NOT NULL CHECK (role IN ('PRIMARY','REFERENCE')),
  authority_rank int NOT NULL DEFAULT 100,        -- số nhỏ hơn = ưu tiên cao hơn, như novel_sources
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (project_id, revision_id));
CREATE UNIQUE INDEX ON project_sources (project_id) WHERE role = 'PRIMARY';

CREATE TABLE passage_alignments (
  passage_a uuid NOT NULL REFERENCES source_passages(id) ON DELETE CASCADE,
  passage_b uuid NOT NULL REFERENCES source_passages(id) ON DELETE CASCADE,
  confidence numeric(4,3) NOT NULL CHECK (confidence BETWEEN 0 AND 1),
  method text NOT NULL,                           -- 'MANUAL' hoặc phương pháp máy có version
  PRIMARY KEY (passage_a, passage_b), CHECK (passage_a < passage_b));
```

Một project có đúng **một** nhánh `SOURCE`, lấy evidence từ mọi revision đã gắn; mỗi revision cần grant riêng. Alignment lên lịch P4 và được làm tay; chưa align thì xung đột giữa các ấn bản không phát hiện được tự động.

### 4.4 Nhánh và commit

```sql
CREATE TABLE canon_branches (
  id uuid PRIMARY KEY, project_id uuid NOT NULL REFERENCES writing_projects(id),
  kind text NOT NULL CHECK (kind IN ('SOURCE','ORIGINAL','CONTINUATION')),
  name text NOT NULL, parent_branch_id uuid, fork_commit_seq bigint, boundary_position int,
  source_revision_id uuid REFERENCES source_revisions(id),
  approval_policy text NOT NULL CHECK (approval_policy IN ('HUMAN','AUTO_GATED')),
  head_seq bigint NOT NULL DEFAULT 0,
  status text NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','ARCHIVED','FROZEN')),
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (id, project_id), UNIQUE (project_id, name),
  FOREIGN KEY (parent_branch_id, project_id) REFERENCES canon_branches (id, project_id),
  CHECK ((parent_branch_id IS NULL) = (fork_commit_seq IS NULL)),
  CHECK (parent_branch_id IS NULL OR boundary_position IS NOT NULL),
  CHECK (kind <> 'SOURCE' OR (parent_branch_id IS NULL AND source_revision_id IS NOT NULL)));
CREATE UNIQUE INDEX uq_branch_one_source ON canon_branches (project_id)
  WHERE kind = 'SOURCE';   -- source_revision_id = revision PRIMARY; revision khác lấy từ project_sources

CREATE TABLE canon_commits (
  id uuid PRIMARY KEY, project_id uuid NOT NULL,                       -- P
  branch_id uuid NOT NULL, seq bigint NOT NULL CHECK (seq >= 1), parent_commit_id uuid,
  kind text NOT NULL CHECK (kind IN ('IMPORT','CHAPTER','CORRECTION','RETCON','DECISION')),
  approval_mode text NOT NULL CHECK (approval_mode IN ('HUMAN','AUTO_GATED','IMPORT','LEGACY_AUTO')),
  approved_by text, draft_id uuid, release_id char(64), content_sha256 char(64) NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (branch_id, seq), UNIQUE (id, branch_id),
  FOREIGN KEY (branch_id, project_id) REFERENCES canon_branches (id, project_id),
  CHECK (kind <> 'CHAPTER' OR draft_id IS NOT NULL),
  CHECK (approval_mode <> 'HUMAN' OR approved_by IS NOT NULL));
CREATE UNIQUE INDEX uq_commit_one_per_draft ON canon_commits (draft_id) WHERE draft_id IS NOT NULL;

CREATE TABLE chapter_revisions (          -- sửa chữ chương đã commit; append-only
  id uuid PRIMARY KEY, project_id uuid NOT NULL, branch_id uuid NOT NULL,
  chapter_id uuid NOT NULL, commit_id uuid NOT NULL,       -- commit CORRECTION do người tạo
  body text NOT NULL, summary text NOT NULL, artifact_sha256 char(64) NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE (chapter_id, commit_id),
  FOREIGN KEY (chapter_id, project_id) REFERENCES chapters (id, project_id),
  FOREIGN KEY (commit_id, branch_id) REFERENCES canon_commits (id, branch_id));
```

`release_id` NULL chỉ hợp lệ cho `IMPORT`/`LEGACY_AUTO` và commit do người tạo không qua model (`CORRECTION`, `DECISION`). `parent_commit_id` của commit đầu một nhánh con là commit của nhánh cha tại `fork_commit_seq`.

Văn bản hiện hành của một chương = bản `chapter_revisions` có commit nhìn thấy được mới nhất, không có thì `chapters.body` (`06` mục 7). Bản tối thiểu của `canon_branches` được tạo sớm ở `0006` (mục 8).

### 4.5 Entity, assertion, evidence

```sql
CREATE TABLE entities (               -- không có cột tên: tên là các hàng entity_aliases
  id uuid PRIMARY KEY, project_id uuid NOT NULL REFERENCES writing_projects(id),
  branch_id uuid NOT NULL,                                             -- P: phạm vi nhánh
  type text NOT NULL CHECK (type IN ('CHARACTER','LOCATION','FACTION','ARTIFACT','CONCEPT','RULE')),
  notes text,                                  -- ghi chú riêng của người dùng, không vào context pack
  added_commit_id uuid NOT NULL,                                       -- P
  first_revealed_position int NOT NULL,                                -- P: chống rò tương lai
  UNIQUE (id, project_id),
  FOREIGN KEY (branch_id, project_id) REFERENCES canon_branches (id, project_id),
  FOREIGN KEY (added_commit_id, branch_id) REFERENCES canon_commits (id, branch_id));

CREATE TABLE entity_aliases (
  id uuid PRIMARY KEY, project_id uuid NOT NULL, branch_id uuid NOT NULL, entity_id uuid NOT NULL,
  alias text NOT NULL,
  alias_norm text NOT NULL,                                            -- P: NFC + lower, giữ dấu
  language text NOT NULL, source text NOT NULL,
  is_display boolean NOT NULL DEFAULT false,                           -- P: dùng được làm tên hiển thị
  first_revealed_position int NOT NULL,
  added_commit_id uuid NOT NULL, retracted_commit_id uuid,
  supersedes_alias_id uuid, removed boolean NOT NULL DEFAULT false,    -- P: sửa/bỏ alias kế thừa
  UNIQUE (id, project_id),
  FOREIGN KEY (entity_id, project_id) REFERENCES entities (id, project_id),
  FOREIGN KEY (branch_id, project_id) REFERENCES canon_branches (id, project_id),
  FOREIGN KEY (supersedes_alias_id, project_id) REFERENCES entity_aliases (id, project_id),
  FOREIGN KEY (added_commit_id, branch_id) REFERENCES canon_commits (id, branch_id),
  FOREIGN KEY (retracted_commit_id, branch_id) REFERENCES canon_commits (id, branch_id));
CREATE UNIQUE INDEX ON entity_aliases (branch_id, entity_id, alias_norm, language)
  WHERE retracted_commit_id IS NULL;
CREATE INDEX ON entity_aliases (project_id, alias_norm);
CREATE INDEX ON entity_aliases USING gin (alias_norm gin_trgm_ops);

CREATE TABLE entity_merges (
  id uuid PRIMARY KEY, project_id uuid NOT NULL, branch_id uuid NOT NULL,
  from_id uuid NOT NULL, into_id uuid NOT NULL,
  first_revealed_position int NOT NULL,        -- P: gộp có thể chính là tiết lộ danh tính
  added_commit_id uuid NOT NULL, retracted_commit_id uuid,
  supersedes_merge_id uuid, removed boolean NOT NULL DEFAULT false,    -- P: tách ở nhánh con
  UNIQUE (id, project_id), CHECK (from_id <> into_id),
  FOREIGN KEY (from_id, project_id) REFERENCES entities (id, project_id),
  FOREIGN KEY (into_id, project_id) REFERENCES entities (id, project_id),
  FOREIGN KEY (branch_id, project_id) REFERENCES canon_branches (id, project_id),
  FOREIGN KEY (supersedes_merge_id, project_id) REFERENCES entity_merges (id, project_id),
  FOREIGN KEY (added_commit_id, branch_id) REFERENCES canon_commits (id, branch_id),
  FOREIGN KEY (retracted_commit_id, branch_id) REFERENCES canon_commits (id, branch_id));
CREATE UNIQUE INDEX ON entity_merges (branch_id, from_id)
  WHERE retracted_commit_id IS NULL AND NOT removed;
```

Cố ý **không** có unique trên tên giữa các entity: hai nhân vật trùng tên là hợp lệ; gộp entity chỉ theo quyết định tường minh (không gộp vì giống tên).
Tên hiển thị **không lưu**: nó được dẫn xuất trong `visible_scope` từ alias `is_display` nhìn thấy được (`06` mục 6), nên tên tiết lộ muộn không lọt về trước boundary hay sang nhánh khác.
Gộp, tách và thêm/bỏ alias là commit `CORRECTION` (`06` mục 7; endpoint ở `05-two-writing-modes.md` mục 5), làm từ P3. CommitService từ chối chuỗi gộp tạo vòng.

```sql
CREATE TABLE assertions (
  id uuid PRIMARY KEY, project_id uuid NOT NULL, branch_id uuid NOT NULL,
  subject_entity_id uuid, predicate text NOT NULL, object_entity_id uuid NULL, value_json jsonb NULL,
  valid_from_position int, valid_to_position int, story_time_ord bigint NULL, revealed_position int,
  horizon_position int,                                                -- P: vị trí xa nhất extractor đã thấy
  origin text NOT NULL CHECK (origin IN ('SOURCE','GENERATED','USER')),
  epistemic_status text NOT NULL CHECK (epistemic_status IN
        ('CONFIRMED','INFERRED','OPEN','CONFLICTING','HYPOTHESIS')),
  lifecycle text NOT NULL CHECK (lifecycle IN ('PROPOSED','ACCEPTED','REJECTED','SUPERSEDED')),
  pinned boolean NOT NULL DEFAULT false, confidence numeric(4,3) NULL,
  added_commit_id uuid, retracted_commit_id uuid NULL, supersedes_assertion_id uuid NULL,
  extraction_invocation_id uuid,
  source_revision_ids uuid[] NOT NULL DEFAULT '{}',   -- lineage nguồn; rỗng = nội dung của project
  fingerprint char(64) NOT NULL,   -- P: subject|predicate|object|value|valid_from|horizon_position; tombstone thêm supersedes_assertion_id
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (id, project_id),
  FOREIGN KEY (branch_id, project_id) REFERENCES canon_branches (id, project_id),
  FOREIGN KEY (subject_entity_id, project_id) REFERENCES entities (id, project_id),
  FOREIGN KEY (object_entity_id, project_id) REFERENCES entities (id, project_id),
  FOREIGN KEY (supersedes_assertion_id, project_id) REFERENCES assertions (id, project_id),
  FOREIGN KEY (added_commit_id, branch_id) REFERENCES canon_commits (id, branch_id),
  FOREIGN KEY (retracted_commit_id, branch_id) REFERENCES canon_commits (id, branch_id),
  CHECK (subject_entity_id IS NOT NULL OR predicate = 'legacy.statement'),
  CHECK (num_nonnulls(object_entity_id, value_json) = 1),
  CHECK (valid_to_position IS NULL OR valid_to_position >= valid_from_position),
  CHECK ((added_commit_id IS NOT NULL) = (lifecycle IN ('ACCEPTED','SUPERSEDED'))),
  CHECK (added_commit_id IS NULL OR revealed_position IS NOT NULL),
  CHECK ((retracted_commit_id IS NULL) OR lifecycle = 'SUPERSEDED'));

CREATE INDEX ix_assert_state ON assertions (branch_id, subject_entity_id, predicate, valid_from_position DESC)
  WHERE added_commit_id IS NOT NULL;
CREATE INDEX ON assertions (branch_id, revealed_position) WHERE added_commit_id IS NOT NULL;
CREATE INDEX ON assertions (object_entity_id) WHERE object_entity_id IS NOT NULL;
CREATE INDEX ON assertions (added_commit_id);
CREATE INDEX ON assertions (supersedes_assertion_id) WHERE supersedes_assertion_id IS NOT NULL;
CREATE INDEX ON assertions (branch_id) WHERE pinned;
CREATE UNIQUE INDEX uq_assert_live ON assertions (branch_id, fingerprint)
  WHERE lifecycle = 'ACCEPTED';
```

`FOREIGN KEY (added_commit_id, branch_id)` bảo đảm một dòng chỉ được gắn vào (hoặc rút bởi) commit của **chính nhánh đó**: nhánh con không sửa được dòng của nhánh cha (cách override: `06-narrative-memory-and-canon.md` mục 7).

- `horizon_position` nằm trong fingerprint để phân tích lại với boundary sớm hơn thêm được hàng có horizon nhỏ hơn thay vì bị unique chặn; `visible_scope` khử trùng theo khoá nội dung. `CORRECTION` phải supersede **mọi** hàng sống cùng khoá nội dung trên nhánh.
- Tombstone cộng `supersedes_assertion_id` vào fingerprint, nên rút hai hàng khác nhau không đụng unique.
- `lifecycle = PROPOSED`/`REJECTED` chỉ còn dùng cho backfill legacy và phân tích nguồn đang chờ duyệt. Delta của draft sinh nằm trong artifact tới khi commit.

```sql
CREATE TABLE evidence_refs (
  id uuid PRIMARY KEY, project_id uuid NOT NULL,
  target_type text NOT NULL CHECK (target_type IN
        ('ASSERTION','KNOWLEDGE_STATE','EVENT','THREAD_OPEN','THREAD_CLOSE')),
  assertion_id uuid, knowledge_state_id uuid, event_id uuid, thread_id uuid,
  passage_id uuid NULL REFERENCES source_passages(id), draft_id uuid NULL,
  char_start int NOT NULL, char_end int NOT NULL CHECK (char_end > char_start),
  quote_sha256 char(64) NOT NULL, verified_by_code boolean NOT NULL,
  extractor_release_id char(64),
  FOREIGN KEY (assertion_id, project_id) REFERENCES assertions (id, project_id),
  CHECK (num_nonnulls(assertion_id, knowledge_state_id, event_id, thread_id) = 1),
  CHECK (CASE target_type WHEN 'ASSERTION' THEN assertion_id WHEN 'KNOWLEDGE_STATE' THEN knowledge_state_id
         WHEN 'EVENT' THEN event_id ELSE thread_id END IS NOT NULL),
  CHECK (num_nonnulls(passage_id, draft_id) = 1),
  UNIQUE NULLS NOT DISTINCT (target_type, assertion_id, knowledge_state_id, event_id, thread_id,
                             passage_id, draft_id, char_start, char_end));
CREATE INDEX ON evidence_refs (assertion_id);
CREATE INDEX ON evidence_refs (passage_id) WHERE passage_id IS NOT NULL;
```

Quote đã kiểm là bắt buộc cho assertion, `knowledge_states`, `events` và việc mở/đóng `threads` do model trích (ADR-021).

Không lưu lại đoạn trích: quote được đọc lại từ passage hoặc artifact draft theo offset, đối chiếu `quote_sha256`.

### 4.6 Sự kiện, tri thức nhân vật, mạch truyện, xung đột

```sql
CREATE TABLE events (
  id uuid PRIMARY KEY, project_id uuid NOT NULL, branch_id uuid NOT NULL,
  summary text NOT NULL, position int NOT NULL, story_time_ord bigint,
  added_commit_id uuid NOT NULL, supersedes_event_id uuid,             -- P
  UNIQUE (id, project_id),
  FOREIGN KEY (branch_id, project_id) REFERENCES canon_branches (id, project_id),
  FOREIGN KEY (added_commit_id, branch_id) REFERENCES canon_commits (id, branch_id));
CREATE INDEX ON events (branch_id, position);

CREATE TABLE event_participants (
  event_id uuid NOT NULL, entity_id uuid NOT NULL, role text NOT NULL, project_id uuid NOT NULL,
  PRIMARY KEY (event_id, entity_id, role),
  FOREIGN KEY (event_id, project_id) REFERENCES events (id, project_id),
  FOREIGN KEY (entity_id, project_id) REFERENCES entities (id, project_id));
CREATE INDEX ON event_participants (entity_id);

CREATE TABLE temporal_relations (
  before_event_id uuid NOT NULL, after_event_id uuid NOT NULL,
  kind text NOT NULL CHECK (kind IN ('BEFORE','CAUSES','ENABLES')),
  project_id uuid NOT NULL, added_commit_id uuid NOT NULL,             -- P
  PRIMARY KEY (before_event_id, after_event_id, kind), CHECK (before_event_id <> after_event_id),
  FOREIGN KEY (before_event_id, project_id) REFERENCES events (id, project_id),
  FOREIGN KEY (after_event_id, project_id) REFERENCES events (id, project_id));

CREATE TABLE knowledge_states (
  id uuid PRIMARY KEY, project_id uuid NOT NULL, branch_id uuid NOT NULL,
  character_id uuid NOT NULL, assertion_id uuid NOT NULL,
  stance text NOT NULL CHECK (stance IN ('KNOWS','BELIEVES','SUSPECTS','MISUNDERSTANDS','CONCEALS')),
  learned_position int NOT NULL, learned_from text,
  revealed_position int NOT NULL,                                      -- P: lúc người đọc biết điều này
  added_commit_id uuid NOT NULL, retracted_commit_id uuid,
  supersedes_id uuid,                              -- nhánh con ghi đè hàng của nhánh cha
  UNIQUE (id, project_id),
  FOREIGN KEY (supersedes_id, project_id) REFERENCES knowledge_states (id, project_id),
  FOREIGN KEY (branch_id, project_id) REFERENCES canon_branches (id, project_id),
  FOREIGN KEY (character_id, project_id) REFERENCES entities (id, project_id),
  FOREIGN KEY (assertion_id, project_id) REFERENCES assertions (id, project_id),
  FOREIGN KEY (added_commit_id, branch_id) REFERENCES canon_commits (id, branch_id),
  FOREIGN KEY (retracted_commit_id, branch_id) REFERENCES canon_commits (id, branch_id));
CREATE INDEX ON knowledge_states (branch_id, character_id, learned_position);
CREATE UNIQUE INDEX ON knowledge_states (branch_id, character_id, assertion_id, learned_position)
  WHERE retracted_commit_id IS NULL;

CREATE TABLE threads (
  id uuid PRIMARY KEY, project_id uuid NOT NULL, branch_id uuid NOT NULL,
  kind text NOT NULL CHECK (kind IN ('THREAD','PROMISE','FORESHADOWING','MYSTERY')),
  description text NOT NULL, opened_commit_id uuid NOT NULL, closed_commit_id uuid,
  status text NOT NULL CHECK (status IN ('OPEN','CLOSED','DEFERRED','DROPPED')), due_hint text,
  revealed_position int NOT NULL, supersedes_thread_id uuid,           -- P
  UNIQUE (id, project_id),
  FOREIGN KEY (branch_id, project_id) REFERENCES canon_branches (id, project_id),
  FOREIGN KEY (opened_commit_id, branch_id) REFERENCES canon_commits (id, branch_id),
  FOREIGN KEY (closed_commit_id, branch_id) REFERENCES canon_commits (id, branch_id),
  CHECK ((status IN ('CLOSED','DROPPED')) = (closed_commit_id IS NOT NULL)));
CREATE INDEX ON threads (branch_id) WHERE closed_commit_id IS NULL;

CREATE TABLE canon_conflicts (
  id uuid PRIMARY KEY, project_id uuid NOT NULL, branch_id uuid NOT NULL,
  assertion_ids uuid[] NOT NULL CHECK (cardinality(assertion_ids) >= 2), kind text NOT NULL,
  status text NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN','RESOLVED','ACCEPTED_AMBIGUITY')),
  resolution text, resolved_by text, created_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (branch_id, project_id) REFERENCES canon_branches (id, project_id),
  CHECK (status = 'OPEN' OR resolved_by IS NOT NULL));
CREATE INDEX ON canon_conflicts (branch_id) WHERE status = 'OPEN';

CREATE TABLE narrative_summaries (                                     -- P: bảng ngoài contract
  id uuid PRIMARY KEY, project_id uuid NOT NULL, branch_id uuid NOT NULL,
  level smallint NOT NULL, first_position int NOT NULL, last_position int NOT NULL,
  built_at_seq bigint NOT NULL, artifact_sha256 char(64) NOT NULL,
  prompt_bundle_sha256 char(64) NOT NULL, invalidated_at_seq bigint,
  source_revision_ids uuid[] NOT NULL DEFAULT '{}',
  UNIQUE (branch_id, level, first_position, last_position, built_at_seq));

ALTER TABLE evidence_refs
  ADD FOREIGN KEY (knowledge_state_id, project_id) REFERENCES knowledge_states (id, project_id),
  ADD FOREIGN KEY (event_id, project_id) REFERENCES events (id, project_id),
  ADD FOREIGN KEY (thread_id, project_id) REFERENCES threads (id, project_id);
```

Hoãn được tới khi cần: `temporal_relations`, `event_participants`, `narrative_summaries` (và `llm_slots`: dùng semaphore trong process cho tới khi `exp-worker` chạy; channel `canary`/`experiment`: P6). Định nghĩa giữ ở đây; migration của các bảng này có thể thêm sau.

### 4.7 Context pack, draft, finding, approval

```sql
CREATE TABLE context_packs (
  id uuid PRIMARY KEY, project_id uuid NOT NULL, sha256 char(64) NOT NULL,
  branch_id uuid NOT NULL, snapshot_seq bigint NOT NULL, position int NOT NULL,
  items_json jsonb NOT NULL, retrieval_config_hash char(64) NOT NULL,
  artifact_sha256 char(64) NOT NULL,                                   -- P: bản render
  source_seq bigint,                       -- head_seq của nhánh SOURCE đã đọc (continuation)
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE (branch_id, sha256),
  FOREIGN KEY (branch_id, project_id) REFERENCES canon_branches (id, project_id));

CREATE TABLE drafts (
  id uuid PRIMARY KEY, project_id uuid NOT NULL, branch_id uuid NOT NULL,
  unit text NOT NULL CHECK (unit IN ('CHAPTER','SCENE')),
  chapter_number int NOT NULL, scene_index int, attempt int NOT NULL DEFAULT 1,
  parent_draft_id uuid REFERENCES drafts(id),
  status text NOT NULL CHECK (status IN ('PLANNED','CONTEXT_READY','DRAFTING','DRAFTED','REVIEWING',
        'REVISION_REQUIRED','REVISED','QUALITY_BLOCKED','HUMAN_REVIEW',
        'ACCEPTED','REJECTED','ABANDONED','BLOCKED_RIGHTS')),
  artifact_sha256 char(64), based_on_seq bigint NOT NULL, context_pack_id uuid, release_id char(64),
  run_id uuid, status_reason text, delta_artifact_sha256 char(64),     -- P
  author_kind text NOT NULL DEFAULT 'MODEL' CHECK (author_kind IN ('MODEL','USER')),  -- P
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (id, project_id),
  UNIQUE NULLS NOT DISTINCT (branch_id, chapter_number, unit, scene_index, attempt),
  FOREIGN KEY (branch_id, project_id) REFERENCES canon_branches (id, project_id),
  CHECK ((unit = 'SCENE') = (scene_index IS NOT NULL)),
  CHECK (artifact_sha256 IS NOT NULL OR status IN
        ('PLANNED','CONTEXT_READY','DRAFTING','REJECTED','ABANDONED','BLOCKED_RIGHTS')));
CREATE UNIQUE INDEX uq_draft_open_chapter ON drafts (branch_id, chapter_number)
  WHERE unit = 'CHAPTER' AND status NOT IN ('ACCEPTED','REJECTED','ABANDONED','BLOCKED_RIGHTS');
CREATE UNIQUE INDEX uq_draft_accepted_chapter ON drafts (branch_id, chapter_number)
  WHERE unit = 'CHAPTER' AND status = 'ACCEPTED';
-- trigger: artifact_sha256 đã khác NULL thì không được đổi (nội dung mới = dòng mới)
ALTER TABLE evidence_refs ADD FOREIGN KEY (draft_id, project_id) REFERENCES drafts (id, project_id);

CREATE TABLE findings (
  id uuid PRIMARY KEY, project_id uuid NOT NULL,
  draft_id uuid, chapter_id uuid,          -- chapter_id: chương đã commit (legacy, sửa chữ)
  source text NOT NULL CHECK (source IN ('GATE','AI_JUDGE','HUMAN','READER')),
  taxonomy_code text CHECK (taxonomy_code IN ('CANON_ERROR','TIMELINE_ERROR','CHARACTER_STATE_ERROR',
        'CHARACTER_VOICE_DRIFT','MOTIVATION_GAP','CAUSALITY_GAP','PACING_FAILURE','LOW_TENSION',
        'REPETITION','STYLE_DRIFT','UNSUPPORTED_INFERENCE','THREAD_DROPPED','PROMISE_UNPAID',
        'UNNATURAL_DIALOGUE','GENERIC_PROSE','READER_DISENGAGEMENT','TOOL_ORCHESTRATION_FAILURE',
        'RETRIEVAL_FAILURE','BUDGET_OR_LATENCY_FAILURE')),   -- 19 mã ở 09 mục 3
  taxonomy_version text NOT NULL,
  severity text NOT NULL CHECK (severity IN ('BLOCKER','MAJOR','MINOR','INFO')),
  span int4range, detail text NOT NULL,
  status text NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN','FIXED','DISMISSED_BY_USER')),
  dismissed_reason text,
  detector_id text NOT NULL, detector_version text NOT NULL,   -- canon.*, extract.*, format.*, review.*, V-*
  created_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (draft_id, project_id) REFERENCES drafts (id, project_id),
  FOREIGN KEY (chapter_id, project_id) REFERENCES chapters (id, project_id),
  CHECK (num_nonnulls(draft_id, chapter_id) >= 1),
  CHECK (taxonomy_code IS NOT NULL OR detector_id IN ('review.unavailable','review.schema_invalid')),
  CHECK (status <> 'DISMISSED_BY_USER' OR (dismissed_reason IS NOT NULL AND detector_id NOT IN
        ('review.unavailable','review.schema_invalid','V-BND-01','V-INJ-01'))));
CREATE INDEX ON findings (draft_id) WHERE status = 'OPEN' AND severity = 'BLOCKER';
CREATE INDEX ON findings (chapter_id) WHERE chapter_id IS NOT NULL;
CREATE INDEX ON findings (taxonomy_code, created_at);

CREATE TABLE approvals (
  id uuid PRIMARY KEY, project_id uuid,                                -- NULL cho candidate
  subject_type text NOT NULL CHECK (subject_type IN ('DRAFT','BRANCH_POLICY','STORY_BIBLE',
        'CONCEPT_SET','PLAN','BOUNDARY','STRATEGY','CONFLICT','CANDIDATE')),
  subject_id uuid NOT NULL, actor text NOT NULL,
  decision text NOT NULL CHECK (decision IN ('APPROVE','REJECT','REQUEST_CHANGES')),
  reason text, subject_sha256 char(64),                                -- P: khoá vào nội dung
  delta_sha256 char(64),                     -- hash canon delta đi cùng draft
  at timestamptz NOT NULL DEFAULT now(),
  CHECK (subject_type <> 'DRAFT' OR decision <> 'APPROVE'
         OR (subject_sha256 IS NOT NULL AND delta_sha256 IS NOT NULL)));
CREATE INDEX ON approvals (subject_type, subject_id, at DESC);          -- append-only

CREATE TABLE planning_artifacts (
  id uuid PRIMARY KEY, project_id uuid NOT NULL REFERENCES writing_projects(id), branch_id uuid,
  kind text NOT NULL CHECK (kind IN ('CONCEPT_SET','BIBLE','PLOT','BOUNDARY_SNAPSHOT',
        'STRATEGY_SET','STYLE_PROFILE','COVERAGE')),
  version int NOT NULL DEFAULT 1,
  status text NOT NULL DEFAULT 'DRAFT'
        CHECK (status IN ('DRAFT','APPROVED','REJECTED','SUPERSEDED')),          -- P giá trị
  artifact_sha256 char(64) NOT NULL, based_on_seq bigint NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (id, project_id), UNIQUE NULLS NOT DISTINCT (project_id, branch_id, kind, version),
  FOREIGN KEY (branch_id, project_id) REFERENCES canon_branches (id, project_id));
```

Một approval `APPROVE` cho draft khoá **cả** hash draft (`subject_sha256`) lẫn hash canon delta (`delta_sha256`); không có phê duyệt riêng cho delta.
`planning_artifacts` giữ concept, bible, plot, boundary snapshot, bộ strategy, style profile và coverage report. Chọn một phương án (concept, strategy) = tạo version mới chỉ chứa phương án đó, `APPROVED`, kèm một dòng `approvals` trỏ tới nó.

### 4.8 Workflow, gateway, release

```sql
CREATE TABLE workflow_runs (
  id uuid PRIMARY KEY, project_id uuid NOT NULL, branch_id uuid,
  kind text NOT NULL CHECK (kind IN ('STORY_SETUP','SOURCE_ANALYSIS','STRATEGY','PLAN_CHAPTERS',
        'WRITE_CHAPTERS','EXPERIMENT','EVALUATION')),
  status text NOT NULL CHECK (status IN ('CREATED','QUEUED','RUNNING','PAUSED','WAITING_FOR_INPUT',
        'REVIEW_REQUIRED','BLOCKED_BUDGET','BLOCKED_RIGHTS','SUCCEEDED','PARTIAL','FAILED','CANCELLED')),
  priority int NOT NULL DEFAULT 0, lease_owner text, lease_epoch bigint NOT NULL DEFAULT 0,
  lease_expires_at timestamptz, cancel_requested boolean NOT NULL DEFAULT false,
  release_id char(64), budget_account_id uuid, resumed_from_run_id uuid REFERENCES workflow_runs(id),
  error_code text, error_detail text,
  params_json jsonb NOT NULL DEFAULT '{}', wait_reason text,           -- P
  pause_requested boolean NOT NULL DEFAULT false, not_before timestamptz, takeovers int NOT NULL DEFAULT 0, -- P
  repro_level text,                                                    -- P (xem 10)
  created_at timestamptz NOT NULL DEFAULT now(), started_at timestamptz, finished_at timestamptz,
  UNIQUE (id, project_id),
  FOREIGN KEY (branch_id, project_id) REFERENCES canon_branches (id, project_id),
  CHECK (kind <> 'WRITE_CHAPTERS' OR branch_id IS NOT NULL),
  CHECK ((status = 'RUNNING') = (lease_owner IS NOT NULL)));
CREATE UNIQUE INDEX uq_run_active_branch ON workflow_runs (branch_id)
  WHERE branch_id IS NOT NULL AND status NOT IN ('SUCCEEDED','PARTIAL','FAILED','CANCELLED');
CREATE INDEX ix_run_claim ON workflow_runs (priority DESC, created_at) WHERE status IN ('QUEUED','RUNNING');

CREATE TABLE workflow_steps (
  id uuid PRIMARY KEY, run_id uuid NOT NULL REFERENCES workflow_runs(id), project_id uuid NOT NULL, -- project_id P
  step_key text NOT NULL, attempt int NOT NULL DEFAULT 1,
  status text NOT NULL CHECK (status IN
        ('PENDING','RUNNING','SUCCEEDED','FAILED_RETRYABLE','FAILED_FINAL','SKIPPED')),
  input_sha256 char(64) NOT NULL, output_artifact_sha256 char(64),
  idempotency_key char(64) NOT NULL UNIQUE,
  UNIQUE (id, project_id),
  FOREIGN KEY (run_id, project_id) REFERENCES workflow_runs (id, project_id),
  lease_epoch bigint, takeovers int NOT NULL DEFAULT 0, reused_from_step_id uuid,   -- P
  started_at timestamptz, finished_at timestamptz, error_code text);
CREATE INDEX ON workflow_steps (run_id, step_key);

CREATE TABLE llm_slots (slot_no int PRIMARY KEY, holder text, lease_expires_at timestamptz);

CREATE TABLE budget_accounts (
  id uuid PRIMARY KEY,
  scope text NOT NULL CHECK (scope IN ('PROJECT','RUN','GLOBAL_PRODUCTION','GLOBAL_EXPERIMENT','GLOBAL_EVALUATION')),
  project_id uuid, limit_usd numeric(12,6) NOT NULL, reserved_usd numeric(12,6) NOT NULL DEFAULT 0,
  spent_usd numeric(12,6) NOT NULL DEFAULT 0,
  period text NOT NULL DEFAULT 'LIFETIME',                             -- hoặc 'MONTH:2026-12'
  period_start date NOT NULL DEFAULT DATE '1970-01-01',                -- P
  parent_account_id uuid REFERENCES budget_accounts(id),               -- P: RUN -> PROJECT -> GLOBAL_*
  CHECK (limit_usd >= 0 AND reserved_usd >= 0 AND spent_usd >= 0));
CREATE UNIQUE INDEX ON budget_accounts (scope, project_id, period_start)
  NULLS NOT DISTINCT WHERE scope <> 'RUN';

CREATE TABLE model_invocations (
  id uuid PRIMARY KEY, step_id uuid REFERENCES workflow_steps(id),     -- NULL: dòng legacy, dòng P1
  step_attempt int NOT NULL DEFAULT 1,        -- = workflow_steps.attempt; trần retry tính theo nó
  project_id uuid NOT NULL, attempt_no int NOT NULL, role text NOT NULL, provider text NOT NULL,
  model_requested text NOT NULL, model_returned text, params_json jsonb NOT NULL DEFAULT '{}',
  prompt_template_id text, prompt_bundle_sha256 char(64),
  request_artifact_sha256 char(64), response_artifact_sha256 char(64), finish_reason text,
  tokens_in_hit int, tokens_in_miss int, tokens_out int,
  reserved_usd numeric(12,6) NOT NULL, cost_usd numeric(12,6), latency_ms int,
  status text NOT NULL CHECK (status IN ('RESERVED','OK','ERROR','OUTCOME_UNKNOWN')),
  egress_event_id uuid, budget_account_id uuid NOT NULL REFERENCES budget_accounts(id), release_id char(64),
  call_key text NOT NULL DEFAULT 'main', purpose text,                 -- P (từ đây, xem 08)
  error_code text, error_detail_code text, usage_estimated boolean NOT NULL DEFAULT false,
  system_fingerprint text, price_window text CHECK (price_window IN ('PEAK','OFF_PEAK')),
  provider_request_id text, settled_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (step_id, project_id) REFERENCES workflow_steps (id, project_id));
CREATE UNIQUE INDEX ON model_invocations (step_id, call_key, attempt_no) WHERE step_id IS NOT NULL;
CREATE INDEX ON model_invocations (project_id, created_at);
CREATE INDEX ON model_invocations (status) WHERE status = 'RESERVED';

-- Đường ghi duy nhất của ngân sách và hàng ledger RESERVED (thân hàm: 08 mục 9).
-- SECURITY DEFINER, chủ hàm nie_owner, cố định search_path; REVOKE ALL FROM PUBLIC, GRANT EXECUTE cho role runtime.
--   budget_reserve(...): khoá chuỗi account, kiểm trần, cộng reserved_usd, chèn model_invocations 'RESERVED'
--   budget_settle(inv, status, cost, ...): chỉ hàng còn 'RESERVED', đúng một lần, cost >= 0
-- Tạo ở 0005 (bản chưa có cột step), CREATE OR REPLACE ở 0006 khi ledger đủ cột.

CREATE TABLE decision_invocations (
  id uuid PRIMARY KEY, project_id uuid, step_id uuid, task_id text NOT NULL, provider text NOT NULL,
  model_version text, rubric_version text NOT NULL, input_sha256 char(64) NOT NULL,
  outcome_json jsonb NOT NULL, probabilities_json jsonb, confidence numeric(5,4),
  action_taken text NOT NULL, shadow boolean NOT NULL, latency_ms int, cost_usd numeric(12,6),
  label_json jsonb, invocation_id uuid REFERENCES model_invocations(id),   -- P (08)
  created_at timestamptz NOT NULL DEFAULT now());

CREATE TABLE artifacts (
  sha256 char(64) PRIMARY KEY, kind text NOT NULL, bytes bigint NOT NULL, data_class text NOT NULL,
  retention_class text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(), purged_at timestamptz); -- purged_at P

CREATE TABLE prompt_bundles (sha256 char(64) PRIMARY KEY, manifest_json jsonb NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now());                       -- cột: P
CREATE TABLE harness_releases (release_id char(64) PRIMARY KEY, manifest_json jsonb NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE release_channels (channel text PRIMARY KEY CHECK (channel IN ('stable','canary','experiment')),
  release_id char(64) NOT NULL REFERENCES harness_releases, previous_release_id char(64),
  changed_by text NOT NULL, changed_at timestamptz NOT NULL DEFAULT now(),
  scope_branch_id uuid REFERENCES canon_branches(id),     -- nhánh duy nhất dùng canary
  canary_start_seq bigint,
  CHECK (channel <> 'canary' OR (scope_branch_id IS NOT NULL AND canary_start_seq IS NOT NULL)));
CREATE TABLE release_status (id uuid PRIMARY KEY,        -- append-only; dòng mới nhất thắng (ack-drift thêm dòng ACTIVE)
  release_id char(64) NOT NULL REFERENCES harness_releases,
  status text NOT NULL CHECK (status IN ('ACTIVE','DRIFTED')),
  reason text NOT NULL, at timestamptz NOT NULL DEFAULT now());
```

`promotions` và `rollback_events` (mục 4.9) nằm ở DB `nie`, do `releases` sở hữu, nên rollback chỉ cần một database. Release tạo trong `nie_exp` chỉ vào `nie` qua bước tin cậy `releases import`: chép manifest, prompt bundle và bằng chứng gate, tính lại hash, sau đó mới đặt được canary (`10-experiment-versioning-and-promotion.md`).

`artifacts` là content-addressed nên không có `project_id`: mọi truy cập đi qua một dòng tham chiếu có `project_id`; không API nào nhận sha256 từ client rồi trả nội dung. Purge khi thu hồi quyền phải đếm tham chiếu trước khi xoá file; dòng `artifacts` ở lại, đặt `purged_at`.

### 4.9 Đánh giá và Evolution

Ý nghĩa cột, gate và quy trình: `09-evolution-engine.md`, `10-experiment-versioning-and-promotion.md`, `11-evaluation-and-human-benchmark.md`. Cột dưới đây là [PROPOSAL] trừ những cột contract đã nêu.

| Bảng | Cột chính | Ràng buộc |
|---|---|---|
| `evaluation_suites` | `id`, `name`, `version`, `manifest_json`, `content_sha256`, `frozen_at` | UNIQUE `(name, version)`; bất biến sau `frozen_at` |
| `benchmark_datasets` | `id`, `name`, `version`, `content_sha256`, `frozen_at` | như trên |
| `benchmark_cases` | `id`, `dataset_id`, `split`, `mode`, `genre`, `rights`, `difficulty`, `invariants_json`, `group_key`, `input_artifact_sha256` | `split IN (DEV,VALIDATION,HOLDOUT)`; một `group_key` chỉ ở một split |
| `experiments` | `id`, `candidate_id`, `baseline_release_id`, `candidate_release_id`, `suite_id`, `dataset_id`, `manifest_json`, `manifest_sha256`, `status`, `budget_account_id`, `conclusion`, `decision`, `decided_by`, `decided_at` | manifest bất biến; thí nghiệm bị loại vẫn phải ghi `conclusion` và `decision` |
| `evaluation_runs` | `id`, `kind`, `suite_id`, `dataset_id`, `release_id`, `workflow_run_id`, `status`, `created_at` | có từ P5, dùng được khi chưa có Evolution (đo baseline) |
| `evaluation_outputs` | `id`, `evaluation_run_id`, `case_id`, `seed`, `release_id`, `status`, `output_artifact_sha256` | UNIQUE `(evaluation_run_id, case_id, release_id, seed)` |
| `experiment_trials` | `id`, `experiment_id`, `arm`, `case_id`, `seed`, `release_id`, `status`, `output_id` (→ `evaluation_outputs`) | UNIQUE `(experiment_id, arm, case_id, seed)`; `arm IN (BASELINE,CANDIDATE)` |
| `scores` | `id`, `output_id`, `evaluator_id`, `evaluator_version`, `dimension`, `value`, `explanation_artifact_sha256` | UNIQUE `(output_id, evaluator_id, evaluator_version, dimension)`; append-only |
| `reader_studies` | `id`, `protocol_json`, `status`, `created_at` | |
| `reader_assignments` | `id`, `study_id`, `reader_pseudonym`, `output_a_id`, `output_b_id`, `order_seed` | UNIQUE `(study_id, reader_pseudonym, output_a_id, output_b_id)` |
| `reader_ratings` | `id`, `assignment_id`, `choice`, `dimensions_json`, `free_text`, `at` | không lưu tên, email |
| `hypotheses` | `id`, `statement`, `change_level`, `observation_artifact_sha256`, `created_at` | |
| `candidates` | `id`, `hypothesis_id`, `base_release_id`, `patch_json`, `release_id`, `change_level`, `status` | `status` theo `12-workflow-state-machines.md` |
| `gate_results` [PROPOSAL] | `id`, `experiment_id`, `gate`, `verdict`, `detail_json`, `computed_by`, `at` | ở `nie_exp`; append-only; chỉ `nie_ctl` ghi; `nie_exp` không ghi được |
| `holdout_evaluations` | `id`, `dataset_id`, `baseline_release_id`, `candidate_release_id`, `evaluation_run_id`, `verdict`, `at` | ở `nie_eval`; append-only; verdict G5 do `nie_eval` ghi, `nie_ctl` chỉ đọc pass/fail; đếm ngân sách holdout |
| `promotions` | `id`, `candidate_id` (NULL khi release do deploy), `channel`, `from_release_id`, `to_release_id`, `approval_id`, `gate_results_json`, `at` | ở `nie`; append-only |
| `rollback_events` | `id`, `channel`, `from_release_id`, `to_release_id`, `trigger`, `actor`, `at` | ở `nie`; append-only |
| `audit_events` | `id bigint identity`, `at`, `actor`, `action`, `subject_type`, `subject_id`, `project_id`, `detail jsonb` | append-only |

Chống rò split bằng ràng buộc, không bằng quy ước: `CREATE EXTENSION btree_gist; ALTER TABLE benchmark_cases ADD CONSTRAINT one_split_per_group EXCLUDE USING gist (dataset_id WITH =, group_key WITH =, split WITH <>);`

### 4.10 Database, role và ma trận bảng

Ba database `nie`, `nie_exp`, `nie_eval` trên cùng một server, **đều dựng bằng cùng một chuỗi Alembic** (mọi migration ở mục 8 chạy cho cả ba). Mọi bảng tồn tại ở cả ba; ma trận nói dữ liệu thật nằm ở đâu.

| Nhóm bảng (rev tạo) | `nie` | `nie_exp` | `nie_eval` |
|---|---|---|---|
| Project, quyền, egress, ngân sách, ledger (`0005`) | project của người dùng | project synthetic | project synthetic |
| Release, workflow, artifacts (`0006`) | có | có (release candidate sinh ở đây) | có |
| Source, canon, draft, findings, context pack (`0007`) | có | branch tạm của trial | branch tạm khi chạy holdout |
| `evaluation_suites`, `benchmark_*`, `evaluation_*`, `scores` (`0011`) | study và đo baseline | DEV, VALIDATION | HOLDOUT |
| `reader_*` (`0011`) | có | — | — |
| `holdout_evaluations` (`0011`) | — | — | có |
| `hypotheses`, `candidates`, `experiments`, `experiment_trials`, `gate_results` (`0012`) | — | có | — |
| `promotions`, `rollback_events` (`0006`) | có | — | — |
| `approvals` (`0007`) | có (gồm `CANDIDATE`) | standing approval của project synthetic | như `nie_exp` |

**Project synthetic.** Mỗi database experiment/benchmark seed một `writing_projects` cho mỗi phiên bản dataset, kèm `rights_grants` thật (`BENCHMARK_USE`, `EXTERNAL_PROCESSING`, liệt kê provider) và account ngân sách. `workflow_runs`, `model_invocations`, `egress_events` của trial, eval, judge, `HypothesisDesigner` dùng `project_id` đó, nên `project_id` giữ `NOT NULL` và gateway áp cùng quy tắc egress.

**Role** (tạo bằng script bootstrap trước `alembic upgrade`; grant đầy đủ: `09-evolution-engine.md` mục 7.2): `nie_owner` (chủ bảng, chạy migration), `nie_app` (runtime production), `nie_exp` (chỉ chèn trial thô; không `UPDATE` gate hay `candidates.status`; ngân sách chỉ qua hàm `SECURITY DEFINER` reserve/settle), `nie_ctl` (tính gate, sở hữu trạng thái candidate), `nie_eval` (ghi verdict G5 vào `holdout_evaluations` ở `nie_eval`, nơi `nie_exp` không `CONNECT` được). Ở DB `nie`, `nie_ctl` chỉ có `CONNECT` và `SELECT` trên `approvals` (đọc approval `CANDIDATE`).

## 5. Append-only

Hai lớp, vì một lớp là không đủ:

1. **Trigger** (chặn cả superuser và lỗi code).
2. **Quyền role**: runtime chuyển sang role `nie_app` không phải chủ bảng, không `DELETE`/`TRUNCATE` trên bảng append-only; migration chạy bằng role chủ (`nie_owner`). Hiện app dùng user chủ database nên chỉ có trigger là chưa đủ (`docker-compose.yml:11`). Role của runtime thí nghiệm: `09-evolution-engine.md` mục 7.

```sql
-- gắn dạng: AFTER UPDATE OR DELETE ... FOR EACH ROW (AFTER để cột GENERATED đã được tính;
-- BEFORE UPDATE thấy cột `search` là NULL và sẽ chặn nhầm). TRUNCATE chặn bằng quyền role.
-- Role nie_owner phải tồn tại TRƯỚC trigger này (script bootstrap, mục 4.10; DB scratch của test cũng
-- chạy script đó): pg_has_role báo lỗi nếu role không có. IF lồng nhau để chỉ gọi nó khi nie.purge bật.
CREATE FUNCTION nie_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE allowed text[] := TG_ARGV;   -- cột được phép đổi khi UPDATE
BEGIN
  IF coalesce(current_setting('nie.purge', true), '') = 'on' THEN
    IF pg_has_role(current_user, 'nie_owner', 'member') THEN
      IF TG_OP = 'DELETE' THEN RETURN OLD; ELSE RETURN NEW; END IF;
    END IF;
  END IF;
  IF TG_OP = 'UPDATE' AND (to_jsonb(NEW) - allowed) = (to_jsonb(OLD) - allowed) THEN RETURN NEW; END IF;
  RAISE EXCEPTION 'append-only: % on %', TG_OP, TG_TABLE_NAME USING ERRCODE = 'restrict_violation';
END $$;
```

| Bảng | UPDATE được phép | Ghi chú thêm (trigger riêng) |
|---|---|---|
| `canon_commits`, `evidence_refs`, `egress_events`, `approvals`, `context_packs`, `decision_log`, `audit_events`, `scores`, `promotions`, `rollback_events`, `events`, `event_participants`, `temporal_relations`, `chapters`, `chapter_revisions`, `source_passages`, `release_status`, `gate_results`, `holdout_evaluations` | không | |
| `assertions` | `lifecycle`, `added_commit_id`, `retracted_commit_id`, `pinned` | `added_commit_id`, `retracted_commit_id` chỉ NULL → giá trị; `lifecycle` theo `12` mục 6; đổi `pinned` ghi `audit_events` |
| `knowledge_states` | `retracted_commit_id` | ghi một lần |
| `threads` | `status`, `closed_commit_id` | `closed_commit_id` ghi một lần |
| `rights_grants` | `revoked_at` | ghi một lần |
| `model_invocations` | cột kết quả (`status`, `model_returned`, `response_artifact_sha256`, `finish_reason`, `tokens_*`, `cost_usd`, `latency_ms`, `error_code`, `error_detail_code`, `usage_estimated`, `system_fingerprint`, `price_window`, `provider_request_id`, `settled_at`) | chỉ khi `OLD.status = 'RESERVED'`, hoặc `OUTCOME_UNKNOWN` → `OK` khi đối soát |
| `entities` | `notes` | đổi tên = thêm/rút alias qua commit `CORRECTION`, không `UPDATE` |
| `entity_aliases`, `entity_merges` | `retracted_commit_id` | ghi một lần |
| `planning_artifacts` | `status` | nội dung mới = version mới |

Xoá vật lý chỉ xảy ra qua `purge_project(project_id)` (role chủ, `SET LOCAL nie.purge='on'`), dùng khi người dùng xoá project hoặc theo kết quả rà soát thu hồi quyền; `audit_events` được giữ.

## 6. Cô lập project

| # | Cơ chế |
|---|---|
| ISO-1 | Mọi bảng project-scoped có `project_id NOT NULL` (trừ `approvals` của candidate, `decision_invocations`/`audit_events` ngoài project); FK ghép `(child_ref, project_id)` về `UNIQUE (id, project_id)` của cha: tham chiếu chéo project bị DB từ chối |
| ISO-2 | FK ghép `(commit_id, branch_id)`: không gắn dòng vào commit của nhánh khác |
| ISO-3 | Repository chỉ nhận `ProjectScope(project_id)` hoặc `VisibleScope` (`06` mục 6); không có hàm đọc canon theo `id` trần |
| ISO-4 | Corpus chỉ đọc được qua revision đã gắn vào project ở `project_sources`, và chỉ khi revision đó còn grant |
| ISO-5 | Không dùng Row Level Security ở giai đoạn một người dùng [PROPOSAL]; cột `project_id` đã sẵn để bật sau |

Test: chèn assertion project A trỏ entity project B phải lỗi FK; chạy mọi endpoint đọc của project A với id của project B phải 404.

## 7. Tìm kiếm full-text và trigram

```sql
CREATE EXTENSION IF NOT EXISTS unaccent;
CREATE TEXT SEARCH CONFIGURATION nie_simple (COPY = simple);
ALTER TEXT SEARCH CONFIGURATION nie_simple
  ALTER MAPPING FOR hword, hword_part, word WITH unaccent, simple;

ALTER TABLE source_passages ADD search tsvector
  GENERATED ALWAYS AS (to_tsvector('nie_simple', text)) STORED;
ALTER TABLE chapters ADD search tsvector
  GENERATED ALWAYS AS (to_tsvector('nie_simple', title || ' ' || summary || ' ' || body)) STORED;
ALTER TABLE threads ADD search tsvector
  GENERATED ALWAYS AS (to_tsvector('nie_simple', description)) STORED;
CREATE INDEX ON source_passages USING gin (search);
CREATE INDEX ON source_passages USING gin (lower(text) gin_trgm_ops);
CREATE INDEX ON chapters USING gin (search);
CREATE INDEX ON threads USING gin (search);
-- chapter_revisions có cột `search` và index cùng công thức; chỉ bản nhìn thấy mới nhất được trả về
```

- Tiếng Việt: âm tiết tách bằng dấu cách nên `simple` hoạt động ở mức âm tiết; tên nhiều âm tiết tìm bằng `phraseto_tsquery`. Bỏ dấu làm mất phân biệt (ví dụ "ma"/"má"), nên kết quả khớp đúng dấu (qua `alias_norm`/trigram) được xếp trên. [ASSUMPTION] luật mặc định của `unaccent` đổi `đ` thành `d`; phải có test.
- Tiếng Trung: `simple` coi cả chuỗi Hán liền là một token nên FTS vô dụng; `pg_trgm` chỉ dùng được index từ 3 ký tự, trong khi tên thường 2 ký tự. Tên tra bằng `entity_aliases` khớp chính xác. Nếu OD-11 mở rộng sang `zh`: thêm cột bigram do app sinh [PROPOSAL]. Database phải UTF8 với ctype khác `C` [ASSUMPTION, kiểm trước khi migrate].
- Mọi truy vấn FTS đi qua `retrieval` và bị lọc bởi `VisibleScope`; không truy vấn passage trực tiếp.
- Không dùng cột vector nào (OD-09). Kích thước GIN trên passage của một bộ truyện rất dài chưa đo [ASSUMPTION]; nếu quá lớn, bỏ index trigram trên passage trước.

## 8. Chuỗi migration

| Rev | Phase | Nội dung | Loại | `downgrade` |
|---|---|---|---|---|
| `0005_safety_rights_budget` | P1 | (trước đó: script bootstrap tạo `nie_owner`); `rights_grants`, `egress_events`, `budget_accounts` (+ số dư từ `llm_usage`); `model_invocations` tối thiểu (reservation + invocation, chưa có `step_id`); hàm `budget_reserve`/`budget_settle`; `writing_runs` thêm `lease_epoch`, `lease_expires_at`, `held_chapter_json` [PROPOSAL], trạng thái `waiting_for_input`, và unique một-run-hoạt-động tính cả `waiting_for_input`; `writing_projects.data_class`, `is_dry_run`; `source_chapters` thêm `volume_index/chapter_index/position`, backfill `position` rồi đổi PK; `source_revisions` unique mới | expand | được, trừ khi đã có hai chương trùng `number`; mất grant, ledger, chương đang giữ |
| `0006_traceability` | P2 | `artifacts`, `prompt_bundles`, `harness_releases`, `canon_branches` tối thiểu (một nhánh `main` mỗi project), `release_channels`, `release_status`, `promotions`, `rollback_events`, `workflow_runs`, `workflow_steps`, `llm_slots`, `model_invocations` đủ cột + FK step, `decision_invocations`, `audit_events`; app chuyển sang role `nie_app`; backfill `llm_usage`, `writing_runs` | expand | được |
| `0007_canon_expand` | P3 (từ P3a) | các bảng còn lại mục 4.3–4.7 và cột còn lại của `canon_branches`; cột mới nullable ở `writing_projects`, `chapters`, `chapter_plans`, `source_notes`; `unaccent`, `nie_simple` | expand | được |
| `0008_canon_backfill` | P3 | SQL idempotent mục 9 | data | xoá dòng đã backfill |
| `0009_canon_enforce` | P3 | `NOT NULL`, unique theo nhánh, bỏ `uq_chapter_plans_project_id_number`, trigger append-only, index | enforce | nới ràng buộc; từ chối nếu đã có hai nhánh trùng số chương |
| `0010_retire_legacy` | cuối P4 | xuất rồi `DROP` `canon_facts`, `canon_threads`, `writing_runs`, `scene_drafts`, `llm_usage` | contract | **không** (`raise`), chỉ restore |
| `0011_quality` | P5 | bảng đánh giá (gồm `evaluation_runs`, `evaluation_outputs`, `holdout_evaluations`), `btree_gist` | expand | được |
| `0012_evolution` | P6 | `hypotheses`, `candidates`, `experiments`, `experiment_trials` (trỏ `evaluation_outputs`), `gate_results` | expand | được |

Trình tự triển khai mỗi bậc (ứng dụng một người dùng nên **dừng hẳn, không dual-write**): dừng `api`, `worker` → backup (mục 10) → `alembic upgrade` → `nie backfill` (nếu có phần cần file) → `nie verify-migration` → khởi động code mới.

`0007` dựng index trên bảng còn nhỏ nên không cần `CONCURRENTLY`. `NOT NULL` ở `0009` đặt qua `CHECK ... NOT VALID` rồi `VALIDATE`.

## 9. Quy tắc backfill

Nguyên tắc: giữ id cũ (`assertions.id = canon_facts.id`, `threads.id = canon_threads.id`, `workflow_runs.id = writing_runs.id`); `INSERT ... ON CONFLICT DO NOTHING` để chạy lại được; **không bịa** evidence, quyền hay phê duyệt.

### 9.1 `writing_projects`

| Điều kiện | `mode` | `data_class` | `approval_policy_default` |
|---|---|---|---|
| `source_revision_id IS NOT NULL` | `NOVEL_CONTINUATION` | `UNVERIFIED_SOURCE` | `HUMAN` |
| còn lại | `ORIGINAL_CREATION` | `UNPUBLISHED_DRAFT` | `HUMAN` |

`genre_profile`: `tien_hiep` + `vi` → `xianxia_vi` (nguồn: `packages/nie_core/db/models/writing.py:44-45`); app kiểm lúc khởi động rằng mọi giá trị có file trong `configs/genre_profiles`. Mỗi project có nguồn nhận một hàng `project_sources` `PRIMARY`. `AUTO_GATED` là phê duyệt đứng đã ghi nhận của chủ dự án nên migration không tự bật; bật sau bằng một dòng `approvals(subject_type='BRANCH_POLICY')` [OPEN OD-01].

### 9.2 Project continuation đã tồn tại

Không tạo `rights_grants` → trạng thái dẫn xuất `UNKNOWN` → không analyze, không viết tiếp, không gửi ra ngoài (`data_class = UNVERIFIED_SOURCE` chặn thêm ở egress). Run `queued`/`running` bị huỷ. Chương đã sinh vẫn đọc được tại máy. Project original cũ cũng chưa có grant nên cần một grant `OWN_WORK` trước lệnh gọi ngoài kế tiếp (`13-security-rights-and-data-flow.md`). Muốn mở lại: chủ dự án ghi grant và đổi `data_class` [OPEN OD-02].

### 9.3 Nhánh, commit, chương

1. Continuation: tạo nhánh `SOURCE` (tên `source`, `head_seq = 1`) với một commit `IMPORT/IMPORT`; nhánh `main` (đã có từ `0006`) thành `CONTINUATION` có `parent = SOURCE`, `fork_commit_seq = 1`, `boundary_position = ordinal_chương_nguồn_cuối * 10000 + 9999`. Các commit phân tích lại sau này trên `SOURCE` vẫn hiện trong continuation: snapshot đọc nhánh `SOURCE` tới head, chặn bởi boundary/horizon (`06` mục 6).
2. Original: nhánh `main` là `ORIGINAL`, không parent. Cả hai: `approval_policy = HUMAN`.
3. Mỗi `chapters` theo thứ tự `number` → commit `seq = k`, `kind = IMPORT`, `approval_mode = LEGACY_AUTO`, `content_sha256 = sha256(body)`; gán `branch_id`, `commit_id`, `position`. Ordinal: `number` (original) hoặc `ordinal_boundary + number - first_chapter + 1`.
4. `chapter_plans`: `branch_id` = nhánh `main`, `version = 1`, `status = 'APPROVED'`.

### 9.4 Chương bị gắn cờ (`flags_json.accepted_with_flags = true`)

Đây là chương không qua gate nhưng đã vào canon (`packages/nie_core/writing/engine.py:477-499`). Từ P1, fact/thread của các chương này đã bị loại khỏi context (`15-implementation-roadmap.md`).

- Giữ nguyên văn bản trong `chapters` (không xoá công sức người dùng), commit `LEGACY_AUTO`.
- Fact của chương đó nhập ở `PROPOSED` (ngoài snapshot); thread mở bởi chương đó ở `DEFERRED`; thread mà chương đó "đóng" thì vẫn mở (lệnh đóng cũng chưa được duyệt, `15-implementation-roadmap.md` mục 1.10).
- **Không** tạo draft và không chèn hàng `chapters` thứ hai: `findings` từ `flags_json.issues` gắn vào chương đã có (`draft_id` NULL, `chapter_id`; `blocking` → `BLOCKER`, còn lại `MINOR`; `detector_id='legacy.flag'`).
- Nhánh chứa ít nhất một chương như vậy được đặt `FROZEN`. Mở lại: với từng chương, chủ dự án thực hiện "acknowledge legacy chapter" — một commit `CORRECTION` do người, được phép trên nhánh `FROZEN`, dismiss finding kèm lý do, nâng fact lên `ACCEPTED`; chương cuối cùng được acknowledge thì nhánh về `ACTIVE` trong cùng transaction. Cách khác: tạo nhánh retcon fork trước chương đó (`06` mục 7).

### 9.5 `canon_facts` → `assertions`

| Fact | `origin` | `epistemic_status` | `lifecycle` | Nhánh / commit |
|---|---|---|---|---|
| Từ sách nguồn (`source_chapter < first_chapter`, ghi tại `packages/nie_core/source/study.py:341-345`) | `SOURCE` | `HYPOTHESIS` | `PROPOSED` | `SOURCE`, chưa commit |
| Từ chương sinh không gắn cờ | `GENERATED` | `INFERRED` | `ACCEPTED` | `main`, commit của chương `source_chapter` |
| Từ chương gắn cờ, hoặc không tìm thấy chương | `GENERATED` | `HYPOTHESIS` | `PROPOSED` | `main`, chưa commit |

Fact của project continuation (nguồn lẫn sinh) mang `source_revision_ids = {source_revision_id}`; project original để rỗng.

Chung: `subject_entity_id = NULL`, `predicate = 'legacy.statement'`, `value_json = {"text": fact}`, `fingerprint = sha256('legacy:' || id)` (giữ mọi dòng, không gộp), không có `evidence_refs` (miễn trừ ADR-021 chỉ cho predicate này; code mới không được tạo nó, trừ giai đoạn chuyển tiếp P3a → P3b, khi engine hiện có vẫn ghi fact dạng này qua `CommitService`, xem `15-implementation-roadmap.md`). `revealed_position = position chương + 9999`. Fact nguồn ở `PROPOSED` sẽ được thay bằng kết quả phân tích lại có evidence.

### 9.6 `canon_threads` → `threads`

- `kind = 'THREAD'`; `opened_commit_id` = commit của `opened_chapter`; có `closed_chapter` thì `CLOSED` + commit tương ứng, ngược lại `OPEN`.
- Thread từ nguồn (`opened_chapter < first_chapter`): nằm ở nhánh `SOURCE`, commit `IMPORT`, `status = DEFERRED` (chưa có evidence nên không vào tier T2).
- Chương viết tiếp đã đóng một thread nguồn: tạo bản ghi ở nhánh `main` với `supersedes_thread_id` trỏ thread nguồn, `CLOSED`. Không sửa dòng của nhánh `SOURCE`.

### 9.7 `writing_runs` → `workflow_runs`

| Cũ | Mới |
|---|---|
| `queued`, `running`; `waiting_for_input` không có chương giữ | `CANCELLED`, `error_detail = 'migrated'` |
| `waiting_for_input` có `held_chapter_json` | `WAITING_FOR_INPUT` (`wait_reason = 'QUALITY_BLOCKED'`) ở P2 (`writing_runs` và `held_chapter_json` được giữ nguyên); sang P3a, khi đã có bảng `drafts` (`0007`), `nie backfill` tạo draft `HUMAN_REVIEW` (artifact = chương giữ, findings `legacy.flag`); delta được trích và verify trước khi duyệt |
| `succeeded` | `SUCCEEDED` |
| `failed` | `FAILED`, `error_code = 'INTERNAL_DEFECT'` |
| `budget_exhausted` | `PARTIAL` nếu có chương tạo trong khoảng `started_at..finished_at`, ngược lại `FAILED`; `error_code = 'BUDGET_EXHAUSTED'` |
| `cancelled` | `CANCELLED` |

`kind = 'WRITE_CHAPTERS'`, `params_json = {"target_chapter": target_chapters}`; `release_id` NULL (không tái lập được). Trước khi `DROP writing_runs`: số draft `HUMAN_REVIEW` từ backfill phải bằng số `held_chapter_json` khác NULL.

### 9.8 `scene_drafts` → `drafts`

Cần ghi file artifact nên chạy bằng `nie backfill` (Python), không bằng SQL. Mỗi dòng → `drafts(unit='SCENE', status='ABANDONED', status_reason='LEGACY_CHECKPOINT')`. Không tái sử dụng khi viết lại vì không có context pack.

### 9.9 `llm_usage` → `model_invocations`

```sql
INSERT INTO model_invocations (id, project_id, attempt_no, role, provider, model_requested,
  tokens_in_hit, tokens_in_miss, tokens_out, reserved_usd, cost_usd, status, purpose,
  budget_account_id, created_at)
SELECT md5('llm_usage:' || u.id)::uuid, u.project_id, 1, u.role,
       CASE WHEN u.model LIKE 'mock%' THEN 'mock' ELSE 'legacy_openai_compat' END, u.model,
       NULL, u.tokens_in, u.tokens_out, u.usd, u.usd, 'OK', u.purpose,
       a.id, u.created_at
FROM llm_usage u JOIN budget_accounts a
  ON a.scope = 'PROJECT' AND a.project_id = u.project_id
ON CONFLICT (id) DO NOTHING;
```

Từ `0005` code ghi chi phí chỉ vào `model_invocations` (`llm_usage` không nhận dòng mới), nên backfill không đếm đôi. Số dư đặt ở `0005` từ `llm_usage` rồi cộng dồn qua reserve/settle: `PROJECT.spent_usd = SUM(usd) theo project`; `GLOBAL_PRODUCTION.spent_usd = SUM(usd) toàn bộ`, `limit_usd` = `NIE_LLM_BUDGET_USD` (mặc định 5), `period = 'LIFETIME'`. Bỏ bước này là trần ngân sách bị reset về 0. `project.limit_usd = COALESCE(budget_usd, trần global)` (`packages/nie_core/llm/budget.py:18-20`).

### 9.10 Source đã nạp (D8)

- Chạy trong `0005`, trước khi đổi PK. Backfill tạm: `volume_index` = thứ tự xuất hiện của `volume` (`dense_rank`), `chapter_index = number`, `position = row_number() OVER (PARTITION BY revision_id ORDER BY number) * 10000`.
- Chương đã bị gộp **không khôi phục được bằng SQL**. `nie reparse <revision>` đọc lại `data/originals/<sha>.epub` bằng parser mới (chỉ cục bộ); nếu số chương hoặc nội dung khác thì tạo `source_revisions` mới (`parser_version = '2'`, `revision_label = '<sha12>-p2'`) và để project cũ trỏ revision cũ cho tới khi chủ dự án chuyển.
- `source_notes`: `boundary_position` = vị trí cuối của `last_chapter`; `first_chapter/last_chapter` đổi từ số chương sang ordinal. Notes không theo sang revision mới.
- `source_passages` sinh từ `body` bằng code tất định (cả cho revision cũ).

### 9.11 Kiểm tra sau backfill (`nie verify-migration`, thất bại thì không khởi động code mới)

| Kiểm | Điều kiện |
|---|---|
| Chương | `count(chapters WHERE commit_id IS NULL) = 0` |
| Fact, thread | số `assertions` có `legacy.statement` = số `canon_facts`; số `threads` ≥ số `canon_threads` |
| Chi phí | tổng `cost_usd` của các dòng backfill = `SUM(llm_usage.usd)`; số dư account khớp |
| Nhánh | mỗi project có nhánh `main`; `head_seq = max(canon_commits.seq)` |
| Chương giữ | draft `HUMAN_REVIEW` từ backfill = số `held_chapter_json` khác NULL; không có `(branch_id, number)` trùng |
| Quyền | không project continuation nào có grant được tạo bởi migration |

## 10. Downgrade và backup

1. Trước **mọi** migration: `pg_dump -Fc` của cả `nie`, `nie_exp`, `nie_eval` (database nào đã có) ghi ra file **trong container** rồi `docker compose cp` ra ổ thứ hai (không dùng redirect của shell); copy `data/originals` và toàn bộ cây `data/artifacts`.
2. Trước `0008` và `0010`: restore thử bản dump vào database scratch và chạy `nie verify-migration` trên đó. Chưa restore được thì chưa có backup.
3. `downgrade` của bậc expand chỉ an toàn khi code mới **chưa** ghi dữ liệu. Sau khi đã có commit mới, đường lui là restore dump (mất dữ liệu từ lúc dump).
4. Code cũ không chạy được sau `0009` (`chapters.commit_id NOT NULL`).
5. `0010` không có downgrade; trước khi drop, xuất 5 bảng cũ thành artifact `legacy_export` (JSONL).
6. Không bao giờ `docker compose down -v`. Lịch backup, RPO/RTO: `14-observability-cost-and-operations.md`.

## 11. Ý tưởng test

| Test | Kỳ vọng |
|---|---|
| Upgrade `0004` → head trên DB seed có: chương gắn cờ, continuation project, run đang chạy, run giữ chương, usage | Mục 9.11 đạt; nhánh có chương cờ ở `FROZEN`; acknowledge không tạo chương trùng |
| Gộp hai entity rồi tách; đổi tên hiển thị sau boundary | Kiểm tri thức dùng chung sau gộp; tên mới không lọt về trước boundary |
| `UPDATE` được phép khi chưa từng đặt `nie.purge`, trên DB scratch mới | Không lỗi role |
| Dismiss finding `review.unavailable` | Vi phạm CHECK |
| Chạy `0008` hai lần | Không tạo dòng trùng |
| `UPDATE canon_commits`, `DELETE FROM chapters` bằng `nie_app` | Lỗi quyền hoặc trigger |
| `UPDATE assertions SET value_json` | Lỗi trigger |
| Hai run cùng nhánh | Run thứ hai vi phạm `uq_run_active_branch` |
| Nhánh con gán `retracted_commit_id` cho dòng nhánh cha | Lỗi FK `(retracted_commit_id, branch_id)` |
| EPUB tổng hợp 2 quyển đánh số lại | Giữ đủ chương, `position` tăng đơn điệu |
| Hai case cùng `group_key` khác split | Lỗi exclusion constraint |

## Mở/Chưa xác minh

- OD-01: `approval_policy_default` cho project mới; backfill luôn đặt `HUMAN`.
- OD-02: quyền của sách đã nạp; tới khi có grant, project continuation giữ `UNKNOWN`.
- OD-07: bỏ Redis (bảng `llm_slots` giả định bỏ).
- OD-09: không có cột embedding.
- OD-11: nếu mở `zh` cần cột bigram.
- Trần ngân sách `GLOBAL_*` và `llm_slots` nằm theo từng database, không có trần chung cho ba database: rủi ro chấp nhận.
- Chưa có OD: DDL, trigger, index chưa được chạy trên PostgreSQL; hành vi `unaccent` với `đ`, ctype của database, kích thước GIN, thời gian backfill trên dữ liệu thật đều chưa đo.
- Chưa có OD: các cột/bảng gắn [PROPOSAL] (đặc biệt `horizon_position`, `revealed_position` ở `knowledge_states`/`threads`, `gate_results`, `narrative_summaries`, `params_json`/`wait_reason` ở `workflow_runs`) cần được chốt vào contract.
