"""Importing this package registers every model on ``Base.metadata``."""

from nie_core.db.models.projects import NovelProject, NovelSource, SourceRevision
from nie_core.db.models.source import SourceChapter, SourceNote
from nie_core.db.models.system import WorkerHeartbeat
from nie_core.db.models.writing import (
    BudgetAccount,
    CallCheckpoint,
    CanonBranch,
    CanonCommit,
    CanonFact,
    CanonThread,
    Chapter,
    ChapterPlan,
    ChapterRevision,
    DecisionLog,
    EgressEvent,
    HarnessRelease,
    LlmUsage,
    ModelInvocation,
    ReleaseChannel,
    RightsGrant,
    SceneDraft,
    WritingProject,
    WritingRun,
)

__all__ = [
    "BudgetAccount",
    "CallCheckpoint",
    "CanonBranch",
    "CanonCommit",
    "EgressEvent",
    "RightsGrant",
    "CanonFact",
    "CanonThread",
    "Chapter",
    "ChapterPlan",
    "ChapterRevision",
    "DecisionLog",
    "LlmUsage",
    "ModelInvocation",
    "HarnessRelease",
    "ReleaseChannel",
    "NovelProject",
    "NovelSource",
    "SceneDraft",
    "SourceChapter",
    "SourceNote",
    "SourceRevision",
    "WorkerHeartbeat",
    "WritingProject",
    "WritingRun",
]
