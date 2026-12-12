"""FastAPI dependencies."""

from __future__ import annotations

from collections.abc import Iterator

from fastapi import Request
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from nie_core.config import Settings
from nie_core.errors import ForbiddenError, UnsupportedMediaType

_READ_ONLY_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def get_settings_dep(request: Request) -> Settings:
    return request.app.state.settings


def get_engine_dep(request: Request) -> Engine:
    return request.app.state.engine


def get_session(request: Request) -> Iterator[Session]:
    """One session per request. Services commit their own units of work."""
    session: Session = request.app.state.session_factory()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def require_same_origin(request: Request) -> None:
    """Refuse a write that a browser sends for another site.

    Browsers put ``Origin`` on every cross-origin POST and DELETE (``null`` when they hide it),
    so only pages this API serves itself and non-browser clients, which send none, get through.
    The CORS allow list is deliberately not trusted here.
    """
    origin = request.headers.get("origin")
    own = f"{request.url.scheme}://{request.headers.get('host', '')}"
    if origin is not None and origin != own:
        raise ForbiddenError("Yêu cầu từ trang web khác bị từ chối.")


def require_same_origin_for_writes(request: Request) -> None:
    """Router-level guard: every method that can change state gets the origin check.

    Declared once on each router, so a route added later cannot forget it.
    """
    if request.method not in _READ_ONLY_METHODS:
        require_same_origin(request)


def require_json(request: Request) -> None:
    """A page can send some content types across origins without asking the server first."""
    media_type = request.headers.get("content-type", "").partition(";")[0]
    if media_type.strip().lower() != "application/json":
        raise UnsupportedMediaType("Chỉ nhận Content-Type: application/json.")
