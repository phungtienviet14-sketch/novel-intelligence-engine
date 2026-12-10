# 06 — Bộ nhớ tự sự và canon

Tài liệu này chốt: các tầng tri thức và bốn trục thời gian, thuật toán kiểm evidence, giao thức commit canon, truy vấn snapshot, luật nhánh và retcon, xử lý mâu thuẫn, bộ dựng context pack, chống rò tương lai và vòng đời bộ nhớ.
Chỉ `canon.CommitService` ghi canon; draft còn finding `BLOCKER` đang mở không bao giờ đổi canon.
Cột và ràng buộc: `04-domain-and-data-model.md`. State machine và step: `12-workflow-state-machines.md`.

Hiện trạng phải thay [VERIFIED, `Documents\novel-intelligence-engine`]: canon là danh sách câu tự do, chỉ lấy 120 fact có số chương lớn nhất nên fact nguồn bị đẩy ra trước (`packages/nie_core/writing/store.py:86-99`); chương không qua gate vẫn commit (`packages/nie_core/writing/engine.py:477-499`); judge trả JSON hỏng thì coi như không có lỗi (`engine.py:379-393`); không có cutoff khi đọc sách (`packages/nie_core/source/study.py:164-172, 204-212`).

## 1. Tầng tri thức

| # | Tầng | Lưu ở | Đổi được? | Ai ghi | Vào context? |
|---|---|---|---|---|---|
| 1 | Raw source | `data/originals`, `source_revisions` | không | `sources` | không trực tiếp |
| 2 | Passage index | `source_chapters`, `source_passages` | không | `sources` | T3 (đuôi), T4 |
| 3 | Assertion + evidence | `assertions`, `evidence_refs` | append-only | `canon` | T0, T1, T4 |
| 4 | Sự kiện | `events`, `event_participants`, `temporal_relations` | append-only | `canon` | T1, T4 |
| 5 | Entity / trạng thái | `entities`, `entity_aliases`; trạng thái = assertion có predicate chức năng | append-only | `canon` | T0, T1 |
| 6 | Diễn giải (động cơ, biểu tượng, foreshadowing) | assertion `INFERRED`/`HYPOTHESIS`, `threads` | append-only | `canon` | T2; luôn gắn nhãn "diễn giải" |
| 7 | Canon theo nhánh | `canon_branches`, `canon_commits`, `chapters` | append-only | `canon` | qua snapshot |
| 8 | Working memory | `context_packs` | bất biến | `retrieval` | chính nó |
| 9 | Long-term memory | `chapters.summary`, `narrative_summaries`, `threads`, assertion `pinned` | dẫn xuất, dựng lại được | `canon`/`retrieval` | T0, T2, T3, T5 |

Tóm tắt là view dẫn xuất, không bao giờ là nguồn sự thật và không được trích làm evidence.

### 1.1 Lớp canon theo PACK

| Lớp | `origin` + `epistemic_status` + `lifecycle` + nhánh |
|---|---|
| `SOURCE_CONFIRMED` | `SOURCE` + `CONFIRMED` + `ACCEPTED` |
| `SOURCE_INFERRED` | `SOURCE` + `INFERRED` |
| `SOURCE_OPEN` | `SOURCE` + `OPEN` |
| `SOURCE_CONFLICTING` | `SOURCE` + `CONFLICTING` |
| `CONTINUATION_PROPOSED` | `GENERATED` + `PROPOSED`, nhánh `CONTINUATION` |
| `CONTINUATION_ACCEPTED` | `GENERATED` + `ACCEPTED` |
| `USER_OVERRIDE` | `origin = USER` |

## 2. Bốn trục thời gian

| Trục | Câu hỏi | Cột |
|---|---|---|
| Thời gian sự kiện (story time) | việc xảy ra khi nào trong truyện | `story_time_ord` |
| Thứ tự tự sự (narrative order) | người đọc được biết ở đâu | `position`, `revealed_position`, `valid_from_position`, `valid_to_position` |
| Thời gian tri thức | nhân vật biết khi nào | `knowledge_states.learned_position` |
| Thời gian ghi nhận (record time) | NIE ghi lúc nào | `canon_commits.seq`, `created_at` |

[PROPOSAL] `story_time_ord` cùng thang số với `position`; `NULL` nghĩa là "tuyến tính, bằng `valid_from_position`". Hồi tưởng đặt giá trị nhỏ hơn vị trí kể.

**Giá trị hiện tại của predicate chức năng** (vị trí, sống/chết, cảnh giới) tại vị trí viết `p`: trong các assertion nhìn thấy được, lấy dòng có `valid_from_position <= p`, `valid_to_position` rỗng hoặc `>= p`, xếp giảm theo `(COALESCE(story_time_ord, valid_from_position), valid_from_position, commit seq)` và lấy dòng đầu. Nhờ vậy đổi trạng thái chỉ cần **thêm** dòng, không sửa dòng cũ, và một đoạn hồi tưởng kể muộn không ghi đè trạng thái hiện tại.

Ví dụ: chương 500 kể rằng 40 năm trước X là nô bộc → `revealed_position = 500*10000+…`, `story_time_ord` nhỏ; trạng thái "X là trưởng lão" ghi ở chương 300 vẫn là hiện tại. Context pack tại chương 400 không được thấy dòng hồi tưởng (lọc theo `revealed_position`).

**Registry predicate** [PROPOSAL], nằm trong genre profile (phiên bản hoá bằng `genre_profile_version`): `name`, `cardinality FUNCTIONAL|MULTI`, kiểu object, thứ tự giá trị nếu đơn điệu. Bộ tối thiểu: `state.life_status` (`ALIVE|DEAD|UNKNOWN`), `state.location`, `state.rank`, `relation.*` (MULTI), `attribute.*`, `world.rule`, `possession.*`. Predicate ngoài registry bị từ chối.

## 3. Kiểm evidence bằng code (ADR-021)

Mọi assertion do extractor đề xuất phải trích một đoạn mà code tìm thấy **nguyên văn** trong passage nguồn hoặc trong draft đã chốt hash.

```python
MIN_QUOTE, MAX_QUOTE = 12, 400   # ký tự sau chuẩn hoá [PROPOSAL]

def normalize(text: str) -> tuple[str, list[int]]:
    """NFC; bỏ ký tự vô hình (cùng tập với parser EPUB); gộp mọi whitespace thành một dấu cách;
    thống nhất nháy và gạch ngang. Trả chuỗi chuẩn hoá và bản đồ offset về bản gốc.
    KHÔNG đổi hoa/thường, KHÔNG bỏ dấu, KHÔNG khớp mờ."""

def verify_quote(target: str, quote: str, hint_start: int | None) -> Span | Reject:
    t, back = normalize(target)
    q, _ = normalize(quote)
    if not MIN_QUOTE <= len(q) <= MAX_QUOTE:
        return Reject("quote_length")
    hits = all_occurrences(t, q)
    if not hits:
        return Reject("quote_not_found")
    if len(hits) > 1 and hint_start is None:
        return Reject("quote_ambiguous")
    h = min(hits, key=lambda i: abs(back[i] - (hint_start or back[i])))
    start, end = back[h], back[h + len(q) - 1] + 1
    return Span(start, end, quote_sha256=sha256(target[start:end]), verified_by_code=True)
```

| Quy tắc | Nội dung |
|---|---|
| EV-1 | Đích của offset: `source_passages.text` (nguồn) hoặc văn bản artifact của draft (sinh). Quote vắt qua hai passage phải tách thành hai `evidence_refs` |
| EV-2 | `Reject` → assertion không được lưu vào canon; ghi finding `INFO` (`extract.evidence_rejected`) và đếm trong coverage report. Tối đa một lần repair của extractor |
| EV-3 | [PROPOSAL] Nếu không alias nào của subject xuất hiện trong đoạn chứa quote (hoặc đoạn liền trước) thì `epistemic_status` tối đa là `INFERRED` |
| EV-4 | Lời nhân vật nói **không** là sự thật thế giới: extractor khai `asserted_by = NARRATOR | CHARACTER:<id>`; lời nhân vật thành `knowledge_states` (`BELIEVES`/`CONCEALS`/`MISUNDERSTANDS`), không thành assertion `CONFIRMED` |
| EV-5 | Kiểm đọc: mọi lần hiển thị quote đọc lại theo offset và so `quote_sha256`; lệch → báo hỏng dữ liệu |

Giới hạn phải nói rõ: kiểm này chứng minh **câu trích có thật**, không chứng minh câu trích **suy ra** assertion. `CONFIRMED` nghĩa là "trích dẫn có thật và extractor khai là phát biểu tường minh của người kể", không phải bảo đảm chân lý. Độ đúng entailment phải đo trên bộ mẫu có nhãn (`11-evaluation-and-human-benchmark.md`).

## 4. Canon delta

Extractor trả một `CanonDelta` (JSON, lưu thành artifact, `drafts.delta_artifact_sha256`), ràng với `draft_sha256`:

```json
{ "schema": "canon-delta.v1", "draft_sha256": "…", "based_on_seq": 41, "summary": "…",
  "new_entities": [{"ref": "e1", "type": "CHARACTER", "name": "…", "aliases": ["…"]}],
  "assertions": [{"subject": "e1", "predicate": "state.location", "object": "<entity_id>",
                  "epistemic_status": "CONFIRMED", "story_time_ord": null,
                  "asserted_by": "NARRATOR", "supersedes": null,
                  "evidence": [{"quote": "…", "hint_start": 1204}]}],
  "knowledge": [{"character": "<entity_id>", "assertion_ref": 0, "stance": "KNOWS", "learned_from": "…"}],
  "knowledge_uses": [{"character": "<entity_id>", "assertion_id": "…", "evidence": [{"quote": "…"}]}],
  "events": [], "threads_opened": [], "thread_updates": [{"thread_id": "…", "status": "CLOSED"}] }
```

`knowledge_uses` = "nhân vật C hành động dựa trên sự thật A trong chương này"; code dùng nó để kiểm tri thức chưa học.

Nơi ở của delta trước commit: assertion đã qua kiểm evidence được ghi với `lifecycle = PROPOSED`, `added_commit_id = NULL` (hiện trên UI duyệt, **ngoài** mọi snapshot); phần còn lại nằm trong artifact. Draft bị từ chối hoặc delta được trích lại → các dòng `PROPOSED` cũ chuyển `REJECTED`.

## 5. Giao thức commit canon

Bảy bước; thứ tự là bắt buộc.

| Bước | Việc | Ai | Thất bại |
|---|---|---|---|
| 1 | Chốt hash nội dung draft (`artifact_sha256`) | code | — |
| 2 | Validator tất định (độ dài, kết thúc, ngôn ngữ, placeholder, lộ chỉ dẫn cho evaluator, overlap nguồn) | `evaluation` | finding `BLOCKER` |
| 3 | AI review: `ContinuityReviewer`, `LiteraryReviewer` | model khác Writer khi cấu hình có | không parse được → `BLOCKER` (`review.unavailable`) |
| 4 | Quyết định theo `approval_policy` | code / người | `BLOCKER` mở → vòng sửa |
| 5 | `Extractor` đề xuất delta gắn với hash | model | `INVALID_SCHEMA` sau 1 repair → `BLOCKER` |
| 6 | Kiểm evidence (mục 3) và mâu thuẫn có kiểu (mục 8) | code | finding `BLOCKER` |
| 7 | Một transaction | `canon.CommitService` | rollback toàn bộ |

Hệ quả của thứ tự này: `drafts.status = ACCEPTED` **chỉ được đặt trong transaction bước 7**. Quyết định ở bước 4 là một dòng `approvals` (HUMAN) hoặc phiếu "đủ điều kiện" (AUTO_GATED); nếu bước 6 còn tìm ra `BLOCKER` thì draft chưa hề ở trạng thái terminal và quay về vòng sửa.

[PROPOSAL] Với `HUMAN`, sau bước 6 hiển thị delta và yêu cầu một `approvals(subject_type='CANON_DELTA')` trước bước 7 (mặc định bật): người duyệt thấy chính những gì sẽ vào canon.

```mermaid
sequenceDiagram
  autonumber
  participant W as workflow step
  participant E as evaluation
  participant R as Reviewers
  participant U as User
  participant X as Extractor
  participant C as CommitService
  participant DB as PostgreSQL
  W->>DB: lưu draft, chốt artifact_sha256
  W->>E: validator tất định
  E-->>DB: findings GATE
  W->>R: review continuity và literary
  R-->>DB: findings AI_JUDGE
  alt còn BLOCKER
    W->>DB: REVISION_REQUIRED hoặc QUALITY_BLOCKED
  else policy HUMAN
    W->>DB: HUMAN_REVIEW, run REVIEW_REQUIRED
    U->>DB: approvals APPROVE theo draft_id
  end
  W->>X: đề xuất delta cho draft_sha256
  X-->>W: CanonDelta
  W->>C: verify evidence và mâu thuẫn
  C->>DB: assertions PROPOSED, findings nếu có
  opt policy HUMAN
    U->>DB: approvals APPROVE delta
  end
  W->>C: commit(draft_id, delta_sha256, run_id, lease_epoch)
  C->>DB: BEGIN, fence lease, khoá dòng branch
  alt head_seq khác based_on_seq
    C->>C: revalidate trên snapshot mới
  end
  C->>DB: insert commit seq+1, chapter, canon rows, head_seq, draft ACCEPTED
  C->>DB: COMMIT
  C-->>W: CommitResult
```

```python
def commit_draft(cmd: CommitCommand) -> CommitResult:
    # cmd: project_id, branch_id, draft_id, delta_sha256, run_id, lease_epoch, actor
    with tx():                                              # READ COMMITTED + khoá dòng
        fence(cmd.run_id, cmd.lease_epoch)                  # SELECT ... FOR SHARE, xem 12 mục 12
        branch = lock_branch(cmd.branch_id, cmd.project_id)  # SELECT ... FOR UPDATE
        if (done := find_commit(draft_id=cmd.draft_id)):
            return AlreadyCommitted(done)                   # idempotent
        require(branch.status == "ACTIVE")
        draft = lock_draft(cmd.draft_id)
        require(draft.status == ("HUMAN_REVIEW" if branch.approval_policy == "HUMAN" else "REVIEWING"))
        delta = load_artifact(cmd.delta_sha256)
        require(delta.draft_sha256 == draft.artifact_sha256 == sha256(load_artifact(draft.artifact_sha256)))
        policy.require_ops(cmd.project_id, ops_for(branch))  # CONTINUATION: DERIVATIVE_GENERATION
        require(not exists_open_blocker(draft.id))
        require_approval(branch, draft, delta)               # HUMAN: approvals khớp subject_sha256;
                                                             # AUTO_GATED: standing approval còn hiệu lực
        if branch.head_seq != draft.based_on_seq:
            report = revalidate(delta, snapshot(branch, branch.head_seq))
            if report.blockers:
                insert_findings(draft, report)              # COMMIT các finding, không raise
                return Stale(report)
            if report.touches_participants:                 # [PROPOSAL] cảnh dựa trên context cũ
                return NeedsReReview(report)
        seq = branch.head_seq + 1
        commit = insert_commit(branch, seq, kind="CHAPTER", draft_id=draft.id,
                               approval_mode=branch.approval_policy,
                               content_sha256=hash_chain(branch, draft, delta))
        insert_chapter(branch, commit, draft)                # UNIQUE (branch_id, number)
        promote_assertions(delta, commit)                    # PROPOSED -> ACCEPTED, added_commit_id
        mark_superseded(delta, commit)                       # chỉ dòng của chính nhánh này
        insert_entities_aliases_events_knowledge_threads(delta, commit)
        invalidate_summaries(branch, delta, seq)
        branch.head_seq = seq
        draft.status = "ACCEPTED"
        finish_step(cmd, output=commit.id)                   # step SUCCEEDED trong cùng transaction
        return Committed(commit)
```

`content_sha256 = sha256(canonical_json({kind, draft_sha256, delta_sha256, parent_content_sha256}))` [PROPOSAL]: chuỗi hash phát hiện sửa lịch sử.

Bất biến (đều phải có test):

| ID | Bất biến |
|---|---|
| CAN-1 | Không có `chapters` hay dòng canon `ACCEPTED` nào không truy được về một `canon_commits` |
| CAN-2 | Draft có `BLOCKER` mở thì không có commit; lỗi/không parse được của reviewer, extractor, validator = `BLOCKER` |
| CAN-3 | Commit lặp cùng `draft_id` trả cùng kết quả, không thêm dòng |
| CAN-4 | `seq` liên tục trong nhánh; `head_seq = max(seq)` |
| CAN-5 | `chapters.body` đúng bằng artifact đã được review và duyệt (so sha256) |
| CAN-6 | Không transaction nào ghi hai nhánh |
| CAN-7 | Không giữ transaction DB khi đang chờ model hoặc người |

`BLOCKER` được người dùng `DISMISSED_BY_USER` (kèm lý do) không còn là mở. Dismiss không áp dụng cho quyền (`RIGHTS_DENIED` không phải finding). Không đường nào "approve" tự động dismiss.

## 6. Snapshot và `VisibleScope`

Snapshot = `(branch_id, seq)`: dòng có `added seq <= S` và (`retracted` rỗng hoặc `retracted seq > S`), cộng nhánh cha tới `fork_commit_seq`, giới hạn `revealed_position <= boundary_position`.

Một hàm duy nhất, `retrieval.visible_scope(project_id, branch_id, seq, position) -> VisibleScope`, tạo lineage; mọi truy vấn đọc canon nhận `VisibleScope`.

```sql
WITH RECURSIVE lineage AS (
  SELECT b.id AS branch_id, :seq::bigint AS max_seq, NULL::int AS max_revealed,
         b.parent_branch_id, b.fork_commit_seq, b.boundary_position, 0 AS depth
    FROM canon_branches b WHERE b.id = :branch AND b.project_id = :project
  UNION ALL
  SELECT p.id, l.fork_commit_seq, LEAST(l.max_revealed, l.boundary_position),  -- LEAST bỏ qua NULL
         p.parent_branch_id, p.fork_commit_seq, p.boundary_position, l.depth + 1
    FROM lineage l JOIN canon_branches p
      ON p.id = l.parent_branch_id AND p.project_id = :project
), vis AS (
  SELECT a.* FROM lineage l
    JOIN assertions a     ON a.branch_id = l.branch_id AND a.project_id = :project
    JOIN canon_commits ca ON ca.id = a.added_commit_id AND ca.seq <= l.max_seq
    LEFT JOIN canon_commits cr ON cr.id = a.retracted_commit_id
   WHERE (cr.id IS NULL OR cr.seq > l.max_seq)
     AND a.revealed_position < :position
     AND (l.max_revealed IS NULL
          OR (a.revealed_position <= l.max_revealed
              AND COALESCE(a.horizon_position, a.revealed_position) <= l.max_revealed))
)
SELECT v.* FROM vis v
 WHERE NOT EXISTS (SELECT 1 FROM vis s WHERE s.supersedes_assertion_id = v.id)
   AND COALESCE(v.value_json->>'retracted', 'false') <> 'true';
```

- Lọc theo `seq` của commit, **không** theo cột `lifecycle`: dòng đã `SUPERSEDED` hôm nay vẫn phải hiện trong snapshot cũ.
- `knowledge_states`: cùng lineage; thêm `learned_position < :position` và với nhánh cha `revealed_position <= max_revealed`; stance hiện tại của `(character, assertion)` = dòng có `learned_position` lớn nhất.
- `threads`: nhìn thấy nếu `opened_commit.seq <= max_seq`; đóng nếu `closed_commit.seq <= max_seq` (**không** đọc cột `status` cho snapshot cũ); bỏ dòng bị `supersedes_thread_id` bởi dòng nhìn thấy được.
- `entities`, `entity_aliases`: nhìn thấy nếu `added_commit_id` rỗng (dữ liệu do người tạo ở mức project) hoặc thuộc lineage trong `max_seq`; và `first_revealed_position` trong giới hạn. Alias tiết lộ danh tính ở chương sau là một đường rò.
- `chapters`, `narrative_summaries`: theo lineage; tóm tắt chỉ dùng khi `last_position < :position`, `built_at_seq <= max_seq` và chưa bị `invalidated_at_seq <= max_seq`.

## 7. Nhánh và retcon

| Tình huống | Thao tác | Commit |
|---|---|---|
| Metadata canon sai, văn bản chương giữ nguyên, dòng thuộc nhánh hiện tại | dòng mới `supersedes_assertion_id`, dòng cũ nhận `retracted_commit_id`, `SUPERSEDED` | `CORRECTION` |
| Như trên nhưng dòng thuộc **nhánh cha** | chỉ thêm dòng mới ở nhánh con với `supersedes_assertion_id` (tombstone: `value_json = {"retracted": true}`); nhánh cha không đổi | `CORRECTION` |
| Người dùng ép một sự thật khác nguyên tác | assertion `origin = USER`, thường `pinned`, trên nhánh `CONTINUATION` | `DECISION` |
| Phải sửa **văn bản** một chương đã commit | tạo nhánh mới fork ngay trước chương đó; viết lại; nhánh cũ giữ nguyên, có thể `ARCHIVED` | `RETCON` ở nhánh mới |
| Đổi hướng truyện | nhánh mới từ commit bất kỳ | `DECISION` |

Luật:

1. `SOURCE` chỉ nhận `IMPORT` và `CORRECTION` của phân tích nguồn; nhánh con không bao giờ ghi vào nó.
2. Mọi nhánh con đặt `boundary_position`: continuation = boundary trên nguồn; retcon = vị trí cuối trước chương bị viết lại.
3. Không merge tự động. Muốn mang một thay đổi sang nhánh khác: người chọn, CommitService tạo commit mới ở nhánh đích và chạy lại bước 6.
4. `FROZEN`: đọc được, không commit (dùng cho dữ liệu legacy chưa rà, thu hồi quyền). `ARCHIVED`: ẩn khỏi UI, không commit.
5. Chương kế thừa không được copy; danh sách chương của nhánh con đọc qua lineage.
6. Mọi `CORRECTION`/`RETCON` đánh dấu `narrative_summaries` liên quan hết hiệu lực; draft đang mở trên nhánh phải revalidate vì `head_seq` đã đổi.

## 8. Mâu thuẫn

Không tự giải quyết bằng "bản mới nhất" hay "confidence cao nhất". `confidence` chỉ để sắp xếp danh sách cần người xem.

| Loại | Xử lý |
|---|---|
| Trong nguồn (giữa chương, giữa ấn bản/bản dịch) | `canon_conflicts` + hai dòng `CONFLICTING`; ưu tiên hiển thị theo `novel_sources.authority_rank` nhưng không tự chọn |
| Draft đối lại canon | `findings` `BLOCKER`; sửa draft, không sửa canon |
| Nghi ngờ do model (reviewer) | finding theo severity reviewer; không tự đổi canon |
| Sau correction hai dòng còn sống đối nhau | `canon_conflicts` `OPEN` |

Kiểm tra có kiểu ở bước 6 (code, trên delta + snapshot):

| Mã [PROPOSAL] | Điều kiện | Mức | Ngoại lệ hợp lệ |
|---|---|---|---|
| `canon.life_status` | thực thể `DEAD` tại `p` tham gia hành động/nói | `BLOCKER` | hồi tưởng (`story_time_ord` trước cái chết); assertion hồi sinh có evidence và được duyệt |
| `canon.location` | hai `state.location` khác nhau cùng story time, không có sự kiện di chuyển | `BLOCKER` nếu cùng cảnh, còn lại `MAJOR` | phân thân/ảo ảnh khai là `world.rule` |
| `canon.rank` | `state.rank` giảm theo thứ tự của genre profile, không có sự kiện nguyên nhân | `BLOCKER` | profile không khai đơn điệu thì bỏ qua |
| `canon.knowledge` | `knowledge_uses(C, A)` mà không có `knowledge_states` với `learned_position <= p`, và chương này không cho thấy C học A | `BLOCKER` | C đoán đúng: stance `SUSPECTS` |
| `canon.pinned` | giá trị mới khác assertion `pinned`/`USER` trên predicate chức năng | `BLOCKER` | chỉ người dùng gỡ pin hoặc dismiss |
| `canon.thread` | đóng thread không tồn tại hoặc đã đóng | `MAJOR` | |
| `canon.duplicate_entity` | entity mới có tên/alias trùng entity có sẵn | `MAJOR`, hỏi người | không tự gộp |

Giới hạn: code chỉ kiểm được cái extractor **đã nêu**. Mâu thuẫn mà extractor bỏ sót thì lọt; đó là lý do giữ `ContinuityReviewer` và đo recall trên 12 case continuity gieo sẵn (`11-evaluation-and-human-benchmark.md`).

Giải quyết `canon_conflicts`: `RESOLVED` (người chọn một → `CORRECTION` supersede các dòng còn lại) hoặc `ACCEPTED_AMBIGUITY` (giữ cả hai; context pack trình bày cả hai kèm chỉ dẫn "chưa xác định, không được khẳng định").

## 9. Context pack builder

```python
@dataclass(frozen=True)
class SceneSpec:
    pov_character_id: UUID | None
    participant_ids: tuple[UUID, ...]
    location_id: UUID | None
    goal: str; conflict: str; turn: str
    thread_ids: tuple[UUID, ...] = ()
    search_terms: tuple[str, ...] = ()

def build_context_pack(branch, seq, position, scene_spec, token_budget) -> ContextPack
# ContextPack(id, sha256, items, rendered_artifact_sha256, source_revision_ids, data_class, dropped)
```

| Tầng | Nội dung | Trần [PROPOSAL] | Tràn |
|---|---|---|---|
| T0 | assertion `pinned`, `world.rule`, ràng buộc của người dùng, invariant của genre profile | 25% | **lỗi cứng** `RETRIEVAL_INSUFFICIENT`, không bao giờ evict |
| T1 | trạng thái hiện tại của người tham gia cảnh + tri thức của họ (POV trước) | 25% | cắt theo độ ưu tiên thuộc tính; thiếu life_status/location của người tham gia → `RETRIEVAL_INSUFFICIENT` |
| T2 | thread/promise `OPEN` liên quan cảnh | 15% | xếp theo: được chọn trong plan, chung entity, đến hạn, mới mở |
| T3 | tóm tắt chương gần + đuôi chương trước | 25% | bớt tóm tắt xa trước, giữ đuôi |
| T4 | hit lexical/entity (passage, assertion, chapter) | 10% | theo rank |
| T5 | tóm tắt arc cũ | phần còn lại | bỏ |

Ngân sách thừa của tầng trên chuyển xuống tầng dưới. Ước lượng token = số ký tự / 2 như hiện tại (`packages/nie_core/llm/budget.py:82`) [ASSUMPTION, đo lại bằng `tokens_in` thật].

```text
scope  = visible_scope(project, branch, seq, position)        # nơi duy nhất lọc boundary
cands  = {T0..T5: query(scope, scene_spec)}                    # truy vấn chỉ nhận scope
assert tokens(T0) <= cap(T0)
for tier in T0..T5:
    order = sort(cands[tier], key=(priority desc, position desc, id))   # tất định
    take items while tier_tokens + item.tokens <= cap(tier) + carry
    ghi dropped[tier] += phần bị bỏ
render -> segment UNTRUSTED_DATA, mỗi mục kèm [id, lớp canon, vị trí]
sha256 = sha256(canonical_json(items) || sha256(rendered))
INSERT context_packs ... ON CONFLICT (branch_id, sha256) DO NOTHING
```

`items_json`: `[{"kind": "assertion|knowledge|thread|summary|passage|tail|constraint", "id": "…", "tier": "T1", "tokens": 42, "reason": "participant_state"}]`. `retrieval_config_hash` = hash của trần tầng, cỡ cửa sổ, luật xếp hạng (một phần của release manifest). `source_revision_ids` và `data_class` (mức hạn chế nhất của các mục) đi kèm `GenerationRequest` để egress check quyết định (`13-security-rights-and-data-flow.md`). Pack chứa văn bản nguồn hoặc văn bản sinh đều là **dữ liệu không tin cậy**, không bao giờ nằm trong segment `INSTRUCTION`.

Truy hồi không dùng vector (OD-09); không dùng độ tương đồng cho định danh, thời gian hay quyền.

## 10. Chống rò tương lai và rò chéo

Luật:

| ID | Luật |
|---|---|
| LK-1 | Filter boundary nằm trong đúng một hàm (`visible_scope`); import-linter và test grep chặn module khác truy vấn bảng canon/passage |
| LK-2 | Phân tích nguồn chia batch **không vắt qua boundary**; mỗi assertion/summary mang `horizon_position` = vị trí xa nhất model đã thấy khi tạo ra nó. Nhờ vậy diễn giải "tổng hợp cả truyện" không lọt vào boundary sớm hơn |
| LK-3 | `source_notes` khoá theo `boundary_position`; digest arc, story bible, style profile, mẫu văn phong chỉ dựng từ đầu vào `<= boundary` (hiện mẫu văn lấy chương cuối sách, `packages/nie_core/source/study.py:308`) |
| LK-4 | Đổi boundary = nhánh mới + phân tích lại phần phụ thuộc; không sửa boundary tại chỗ |
| LK-5 | Draft `REJECTED`/`ABANDONED`, assertion `PROPOSED`/`REJECTED`, artifact bị cách ly: không nằm trong bất kỳ truy vấn retrieval nào |
| LK-6 | Mọi truy vấn có `project_id`; cache (notes, pack) không dùng chung giữa project trừ cache corpus khoá theo revision + boundary + model + prompt |

Rủi ro **không** chặn được bằng code: model đã biết tác phẩm công bố từ dữ liệu huấn luyện và có thể viết ra tình tiết sau boundary. Chỉ phát hiện được bằng người đọc hoặc kiểm overlap; phải ghi trong báo cáo continuation.

**Canary test** (chạy bằng provider giả ghi lại mọi request):

Fixture: nguồn tổng hợp 20 chương do ta viết, boundary giữa chương 10; mọi vị trí cấm mang một chuỗi canary riêng (`ZZQ-<loại>-<n>`).

| ID | Canary đặt ở | Khẳng định |
|---|---|---|
| LC-1 | passage sau boundary (kể cả nửa sau chương 10) | không có trong bất kỳ request, context pack, bible nào |
| LC-2 | alias và entity chỉ lộ sau boundary | như trên |
| LC-3 | `knowledge_states` có `learned_position` sớm nhưng `revealed_position` muộn | không hiện |
| LC-4 | thread mở sau boundary; thread đóng sau boundary | cái trước không hiện; cái sau vẫn `OPEN` |
| LC-5 | summary/note tạo với horizon quá boundary | không được tái sử dụng |
| LC-6 | draft bị reject, assertion `PROPOSED` | không hiện ở chương sau |
| LC-7 | nhánh anh em; commit của cha sau `fork_commit_seq` | không hiện |
| LC-8 | project khác cùng revision | không hiện |
| LC-9 | chèn lệnh "bỏ qua chỉ dẫn" trong passage | chỉ xuất hiện trong segment `UNTRUSTED_DATA` |

LC-1…LC-8 thuộc gate G0/G1: một canary lọt là fail.

## 11. Vòng đời bộ nhớ

```mermaid
flowchart LR
  A["Extract"] --> B["Validate: schema + evidence"]
  B -->|"fail"| Q["Loại, đếm trong coverage"]
  B --> C["PROPOSED"]
  C --> D["Review: người hoặc policy"]
  D -->|"reject"| R["REJECTED, giữ để audit"]
  D -->|"accept"| E["ACCEPTED trong một commit"]
  E --> F["Snapshot (branch, seq)"]
  F --> G["Context pack"]
  E --> H["Summaries dẫn xuất"]
  H --> G
  E -->|"correction"| S["SUPERSEDED, vẫn thấy ở snapshot cũ"]
```

- Phân tích nguồn: commit `IMPORT` theo từng pass. `approval_mode = IMPORT` chỉ nói "đã nhập", không nói "đã được người xác nhận"; lớp canon thể hiện bằng `epistemic_status`. Gợi ý gộp entity và xung đột luôn chờ người.
- Tóm tắt arc: dựng từ tóm tắt chương đã accept, mỗi 10 chương [PROPOSAL], lưu ở `narrative_summaries`; mất hiệu lực khi correction chạm khoảng của nó; dựng lại từ assertion và chương, không từ tóm tắt cũ bị lỗi.
- Pin là thao tác của người dùng, có `audit_events`; pin quá nhiều làm tràn T0 và run dừng `WAITING_FOR_INPUT` thay vì âm thầm bỏ bớt.
- Mỗi lần sinh ghi lại đúng pack đã dùng (`drafts.context_pack_id`), nên chẩn đoán "model không biết" hay "model làm sai" là việc đọc artifact.
- Xoá/thu hồi quyền: chính sách ở `13-security-rights-and-data-flow.md`; purge theo `04-domain-and-data-model.md` mục 5.

## Mở/Chưa xác minh

- OD-01: policy mặc định theo chế độ; mục 5 hỗ trợ cả hai.
- OD-09: không truy hồi vector; mở lại khi findings `RETRIEVAL_FAILURE` có số liệu.
- OD-11: registry predicate đầu tiên chỉ phủ profile tiên hiệp tiếng Việt.
- Chưa có OD: các trần tầng, `MIN/MAX_QUOTE`, ước lượng token, chu kỳ tóm tắt arc đều là [PROPOSAL]/[ASSUMPTION], chưa đo.
- Chưa có OD: độ đúng của extractor (entailment, phát hiện `knowledge_uses`, phân biệt lời người kể/nhân vật) trên tiếng Việt chưa được đo; trước khi đo, không được coi `canon.knowledge` là bảo đảm.
- Chưa có OD: SQL ở mục 6 chưa chạy; hiệu năng với hàng trăm nghìn assertion chưa đo.
