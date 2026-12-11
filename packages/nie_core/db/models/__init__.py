"""Importing this package registers every model on ``Base.metadata``."""

from nie_core.db.models.projects import NovelProject, NovelSource, SourceRevision
from nie_core.db.models.source import SourceChapter, SourceNote
from nie_core.db.models.system import WorkerHeartbeat
from nie_core.db.models.writing import (
    BudgetAccount,
    BudgetReservation,
    CanonFact,
    CanonThread,
    Chapter,
    ChapterPlan,
    DecisionLog,
    EgressEvent,
    LlmUsage,
    RightsGrant,
    SceneDraft,
    WritingProject,
    WritingRun,
)

__all__ = [
    "BudgetAccount",
    "BudgetReservation",
    "EgressEvent",
    "RightsGrant",
    "CanonFact",
    "CanonThread",
    "Chapter",
    "ChapterPlan",
    "DecisionLog",
    "LlmUsage",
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
