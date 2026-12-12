"""A write another origin could send is refused on every router, not route by route.

The guard answers before any database work, so these tests need no database.
"""

from __future__ import annotations

import re
import uuid

import pytest
from fastapi.testclient import TestClient

from nie_api.main import create_app
from nie_core.config import Settings
from nie_core.db.session import make_engine

BASE = "/api/v1"
# On the CORS allow list, which the origin check deliberately does not trust.
FOREIGN = {"Origin": "http://localhost:5173"}
SAFE = {"GET", "HEAD", "OPTIONS"}
NOWHERE = "postgresql+psycopg://nobody:none@127.0.0.1:1/none_test"


@pytest.fixture(scope="module")
def app_client() -> TestClient:
    settings = Settings(database_url=NOWHERE, llm_provider="mock")  # type: ignore[call-arg]
    return TestClient(create_app(settings, make_engine(NOWHERE)))


def test_a_foreign_origin_cannot_start_cancel_decide_or_delete(app_client):
    pid, other = uuid.uuid4(), uuid.uuid4()
    writing = f"{BASE}/writing/projects/{pid}"
    attempts = [
        ("post", f"{BASE}/writing/projects", {"title": "Truyện ngoài"}),
        ("post", f"{writing}/runs", {"chapters": 1}),
        ("post", f"{writing}/runs/cancel", None),
        ("post", f"{writing}/runs/held", {"action": "accept"}),
        ("delete", f"{writing}/chapters/1", None),
        ("post", f"{BASE}/projects", {"title": "Dự án ngoài"}),
        ("patch", f"{BASE}/projects/{other}", {"title": "Đổi tên"}),
    ]
    for method, path, body in attempts:
        kwargs = {"json": body} if body is not None else {}
        response = getattr(app_client, method)(path, headers=FOREIGN, **kwargs)
        assert response.status_code == 403, (method, path, response.text)
        assert response.json()["error"]["code"] == "forbidden"


def test_every_write_route_refuses_a_foreign_origin(app_client):
    """A route added later cannot forget the guard: the check is on the router."""
    seen = 0
    for template, operations in app_client.app.openapi()["paths"].items():
        for method in operations:
            if method.upper() in SAFE:
                continue
            path = re.sub(
                r"\{(\w+)\}", lambda m: "1" if m[1] == "number" else str(uuid.uuid4()), template
            )
            seen += 1
            response = app_client.request(method, path, headers=FOREIGN, json={})
            assert response.status_code == 403, (method, template, response.status_code)
    assert seen >= 15


@pytest.mark.parametrize("suffix", ["/runs", "/runs/held"])
def test_a_body_must_be_json(app_client, suffix):
    response = app_client.post(
        f"{BASE}/writing/projects/{uuid.uuid4()}{suffix}",
        content=b'{"chapters": 1, "action": "accept"}',
        headers={"Content-Type": "text/plain"},
    )
    assert response.status_code == 415, response.text


@pytest.mark.parametrize("path", [f"{BASE}/writing/projects", f"{BASE}/projects"])
def test_creating_a_project_must_be_sent_as_json(app_client, path):
    response = app_client.post(
        path, content=b'{"title": "x"}', headers={"Content-Type": "text/plain"}
    )
    assert response.status_code == 415, response.text
