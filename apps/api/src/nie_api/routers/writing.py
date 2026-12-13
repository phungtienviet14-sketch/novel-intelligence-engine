"""Writing Project endpoints: create, run, monitor and read."""

from __future__ import annotations

import uuid
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, Path, Query, Response
from sqlalchemy.orm import Session

from nie_api.dependencies import (
    get_session,
    get_settings_dep,
    require_json,
    require_same_origin_for_writes,
)
from nie_core.config import Settings
from nie_core.schemas.writing import (
    BibleOut,
    BibleUpdate,
    CanonCommitOut,
    ChapterCorrection,
    ChapterItem,
    ChapterOut,
    ChapterRevisionOut,
    DecisionOut,
    DirectionChoice,
    DraftOut,
    ExportFormat,
    HeldDecision,
    InvocationOut,
    MergeRequest,
    ProfileOut,
    ProjectOut,
    ProviderOut,
    ReleaseOut,
    RightsGrantCreate,
    RightsGrantOut,
    RightsRevokedOut,
    RunCreate,
    RunOut,
    UsageOut,
    WritingProjectCreate,
    WritingProjectUpdate,
)
from nie_core.services import rights as rights_service
from nie_core.services import writing as service

# The API has no login: every write refuses what a page on another origin could make the owner's
# browser send. The check sits on the router so that a new route cannot miss it.
router = APIRouter(
    prefix="/writing", tags=["writing"], dependencies=[Depends(require_same_origin_for_writes)]
)


@router.post(
    "/projects",
    response_model=ProjectOut,
    status_code=201,
    dependencies=[Depends(require_json)],
)
def create_project(
    body: WritingProjectCreate,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> ProjectOut:
    return service.create_project(session, settings, body)


@router.get("/projects", response_model=list[ProjectOut])
def list_projects(
    archived: bool = Query(default=False),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> list[ProjectOut]:
    return service.list_projects(session, settings.llm_budget_usd, archived=archived)


@router.get("/projects/{project_id}", response_model=ProjectOut)
def get_project(
    project_id: uuid.UUID,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> ProjectOut:
    return service.project_overview(session, project_id, settings.llm_budget_usd)


@router.patch(
    "/projects/{project_id}", response_model=ProjectOut, dependencies=[Depends(require_json)]
)
def update_project(
    project_id: uuid.UUID,
    body: WritingProjectUpdate,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> ProjectOut:
    return service.update_project(session, settings, project_id, body)


@router.post("/projects/{project_id}/archive", response_model=ProjectOut)
def archive_project(
    project_id: uuid.UUID,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> ProjectOut:
    return service.set_archived(session, settings, project_id, True)


@router.post("/projects/{project_id}/unarchive", response_model=ProjectOut)
def unarchive_project(
    project_id: uuid.UUID,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> ProjectOut:
    return service.set_archived(session, settings, project_id, False)


@router.get("/projects/{project_id}/export")
def export_project(
    project_id: uuid.UUID,
    format: ExportFormat = Query(default="txt"),  # noqa: A002 - the query name readers see
    session: Session = Depends(get_session),
) -> Response:
    content, media, filename = service.export_project(session, project_id, format)
    return Response(
        content=content,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post(
    "/projects/{project_id}/runs",
    response_model=RunOut,
    status_code=201,
    dependencies=[Depends(require_json)],
)
def start_run(
    project_id: uuid.UUID,
    body: RunCreate,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> RunOut:
    host = None if settings.llm_provider == "mock" else _provider_host(settings)
    return service.start_run(session, project_id, body.chapters, provider=host)


@router.post("/projects/{project_id}/runs/cancel", response_model=RunOut)
def cancel_run(
    project_id: uuid.UUID,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> RunOut:
    return service.cancel_run(session, project_id, stale_seconds=settings.run_stale_seconds)


@router.post(
    "/projects/{project_id}/runs/held",
    response_model=RunOut,
    dependencies=[Depends(require_json)],
)
def resolve_held(
    project_id: uuid.UUID, body: HeldDecision, session: Session = Depends(get_session)
) -> RunOut:
    return service.resolve_held(session, project_id, body.action, body.note)


@router.delete("/projects/{project_id}/chapters/{number}", status_code=204)
def reject_chapter(
    project_id: uuid.UUID,
    number: int = Path(ge=1, le=100_000),
    session: Session = Depends(get_session),
) -> None:
    service.reject_chapter(session, project_id, number)


@router.get("/projects/{project_id}/chapters", response_model=list[ChapterItem])
def list_chapters(
    project_id: uuid.UUID, session: Session = Depends(get_session)
) -> list[ChapterItem]:
    return service.list_chapters(session, project_id)


@router.get("/projects/{project_id}/chapters/{number}", response_model=ChapterOut)
def get_chapter(
    project_id: uuid.UUID,
    number: int = Path(ge=1, le=100_000),
    session: Session = Depends(get_session),
) -> ChapterOut:
    return service.get_chapter(session, project_id, number)


@router.get("/projects/{project_id}/decisions", response_model=list[DecisionOut])
def list_decisions(
    project_id: uuid.UUID,
    limit: int = Query(100, ge=1, le=500),
    session: Session = Depends(get_session),
) -> list[DecisionOut]:
    return service.list_decisions(session, project_id, limit)


@router.get("/projects/{project_id}/usage", response_model=UsageOut)
def get_usage(
    project_id: uuid.UUID,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> UsageOut:
    return service.usage(session, project_id, settings.llm_budget_usd)


@router.get("/projects/{project_id}/bible", response_model=BibleOut)
def get_bible(project_id: uuid.UUID, session: Session = Depends(get_session)) -> BibleOut:
    return service.bible(session, project_id)


# The API has no login: like the rights writes, refuse what another origin could send.
@router.put(
    "/projects/{project_id}/bible", response_model=BibleOut, dependencies=[Depends(require_json)]
)
def replace_bible(
    project_id: uuid.UUID, body: BibleUpdate, session: Session = Depends(get_session)
) -> BibleOut:
    return service.replace_bible(session, project_id, body.bible_md)


@router.put(
    "/projects/{project_id}/chapters/{number}",
    response_model=ChapterOut,
    dependencies=[Depends(require_json)],
)
def correct_chapter(
    project_id: uuid.UUID,
    body: ChapterCorrection,
    number: int = Path(ge=1, le=100_000),
    session: Session = Depends(get_session),
) -> ChapterOut:
    return service.correct_chapter(session, project_id, number, body)


@router.get(
    "/projects/{project_id}/chapters/{number}/revisions", response_model=list[ChapterRevisionOut]
)
def get_chapter_revisions(
    project_id: uuid.UUID,
    number: int = Path(ge=1, le=100_000),
    session: Session = Depends(get_session),
) -> list[ChapterRevisionOut]:
    return service.chapter_revisions(session, project_id, number)


@router.get("/projects/{project_id}/chapters/{number}/trace", response_model=list[InvocationOut])
def get_chapter_trace(
    project_id: uuid.UUID, number: int, session: Session = Depends(get_session)
) -> list[InvocationOut]:
    return service.chapter_trace(session, project_id, number)


@router.get("/projects/{project_id}/canon/commits", response_model=list[CanonCommitOut])
def get_canon_commits(
    project_id: uuid.UUID, session: Session = Depends(get_session)
) -> list[CanonCommitOut]:
    return service.canon_commits(session, project_id)


@router.post(
    "/projects/{project_id}/directions",
    status_code=204,
)
def request_directions(project_id: uuid.UUID, session: Session = Depends(get_session)) -> None:
    service.request_directions(session, project_id)


@router.post(
    "/projects/{project_id}/runs/direction",
    response_model=RunOut,
    dependencies=[Depends(require_json)],
)
def choose_direction(
    project_id: uuid.UUID, body: DirectionChoice, session: Session = Depends(get_session)
) -> RunOut:
    return service.choose_direction(session, project_id, body.pick, body.note)


@router.post(
    "/projects/{project_id}/assertions/{assertion_id}/retract",
    response_model=list[ProfileOut],
)
def retract_fact(
    project_id: uuid.UUID, assertion_id: uuid.UUID, session: Session = Depends(get_session)
) -> list[ProfileOut]:
    return service.retract_fact(session, project_id, assertion_id)


@router.get("/projects/{project_id}/entities", response_model=list[ProfileOut])
def list_profiles(
    project_id: uuid.UUID, session: Session = Depends(get_session)
) -> list[ProfileOut]:
    return service.list_profiles(session, project_id)


@router.post(
    "/projects/{project_id}/entities/{entity_id}/merge",
    response_model=list[ProfileOut],
    dependencies=[Depends(require_json)],
)
def merge_profiles(
    project_id: uuid.UUID,
    entity_id: uuid.UUID,
    body: MergeRequest,
    session: Session = Depends(get_session),
) -> list[ProfileOut]:
    return service.merge_profiles(session, project_id, entity_id, body.into_id)


@router.get("/projects/{project_id}/drafts", response_model=list[DraftOut])
def list_drafts(project_id: uuid.UUID, session: Session = Depends(get_session)) -> list[DraftOut]:
    return service.list_drafts(session, project_id)


@router.post(
    "/projects/{project_id}/chapters/{number}/acknowledge",
    response_model=ChapterOut,
)
def acknowledge_chapter(
    project_id: uuid.UUID,
    number: int = Path(ge=1, le=100_000),
    session: Session = Depends(get_session),
) -> ChapterOut:
    return service.acknowledge_chapter(session, project_id, number)


@router.get("/releases/{release_id}", response_model=ReleaseOut)
def get_release(release_id: str, session: Session = Depends(get_session)) -> ReleaseOut:
    return service.get_release(session, release_id)


def _provider_host(settings: Settings) -> str:
    # The same host name OpenAICompatClient hands to the rights gate.
    return urlparse(settings.llm_base_url).hostname or "unknown"


@router.get("/provider", response_model=ProviderOut)
def get_provider(settings: Settings = Depends(get_settings_dep)) -> ProviderOut:
    return ProviderOut(host=_provider_host(settings), external=settings.llm_provider != "mock")


# A grant opens the gate that lets a story leave the machine, and this API has no login: the
# writes refuse what a web page on another origin could make the owner's browser send.
@router.get("/projects/{project_id}/rights", response_model=list[RightsGrantOut])
def list_rights(
    project_id: uuid.UUID, session: Session = Depends(get_session)
) -> list[RightsGrantOut]:
    grants = rights_service.list_grants(session, project_id)
    return [RightsGrantOut.model_validate(grant) for grant in grants]


@router.post(
    "/projects/{project_id}/rights",
    response_model=RightsGrantOut,
    status_code=201,
    dependencies=[Depends(require_json)],
)
def grant_rights(
    project_id: uuid.UUID, body: RightsGrantCreate, session: Session = Depends(get_session)
) -> RightsGrantOut:
    grant = rights_service.grant(
        session,
        project_id,
        basis=body.basis,
        providers=body.providers,
        attestation=body.attestation,
        created_by="api",
        expires_days=body.expires_days,
        evidence_ref=body.evidence_ref,
    )
    return RightsGrantOut.model_validate(grant)


@router.delete(
    "/projects/{project_id}/rights",
    response_model=RightsRevokedOut,
)
def revoke_rights(
    project_id: uuid.UUID, session: Session = Depends(get_session)
) -> RightsRevokedOut:
    return RightsRevokedOut(revoked=rights_service.revoke(session, project_id))
