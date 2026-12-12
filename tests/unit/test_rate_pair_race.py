"""A double submit that loses the race for the unique rating gets a 409, not a server error."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy.exc import IntegrityError

from nie_core.errors import ConflictError
from nie_core.schemas.evaluation import RatingIn
from nie_core.services import evaluation


class RacedSession:
    """The check passes, then another request's rating lands first and the insert collides."""

    def __init__(self, pair: object) -> None:
        self.pair = pair
        self.rolled_back = False

    def get(self, _model: object, _id: object) -> object:
        return self.pair

    def scalar(self, _query: object) -> None:
        return None

    def add(self, _row: object) -> None:
        pass

    def commit(self) -> None:
        raise IntegrityError("INSERT", {}, Exception("uq_evaluation_ratings_pair_id"))

    def rollback(self) -> None:
        self.rolled_back = True


def test_losing_the_race_to_rate_a_pair_is_a_conflict():
    project_id = uuid.uuid4()
    session = RacedSession(SimpleNamespace(project_id=project_id))
    with pytest.raises(ConflictError, match="Cặp này đã được chấm."):
        evaluation.rate_pair(
            session,  # type: ignore[arg-type]
            project_id,
            uuid.uuid4(),
            RatingIn(choice="FIRST"),
        )
    assert session.rolled_back
