import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.engine import make_url

from nie_api.main import create_app
from nie_core.config import Settings
from nie_core.db.session import make_engine


def test_health_reports_components(client):
    body = client.get("/api/v1/health").json()
    assert client.get("/api/v1/health").status_code == 200
    assert body["checks"]["api"]["status"] == "ok"
    assert body["checks"]["database"]["status"] == "ok"
    assert body["checks"]["redis"]["status"] == "ok"
    assert body["version"]


@pytest.mark.parametrize(
    "provider,key,status",
    [
        ("openai_compat", None, "not_configured"),
        ("openai_compat", "   ", "not_configured"),
        ("openai_compat", "sk-test-not-a-real-key", "ok"),
        ("mock", None, "ok"),
    ],
)
def test_models_check_reports_configuration_only(api_settings, engine, provider, key, status):
    settings = api_settings.model_copy(
        update={"llm_provider": provider, "llm_api_key": None if key is None else SecretStr(key)}
    )
    with TestClient(create_app(settings, engine)) as c:
        response = c.get("/api/v1/health")
        assert response.json()["checks"]["models"]["status"] == status
        assert "sk-test" not in response.text


def test_ready_is_200_when_database_and_redis_are_up(client):
    assert client.get("/api/v1/health/ready").status_code == 200


def test_database_down_is_reported_and_not_ready(api_settings):
    dead = Settings(
        database_url="postgresql+psycopg://x:y@127.0.0.1:1/z", env="test", log_level="WARNING"
    )  # type: ignore[call-arg]
    engine = make_engine(dead.database_url, connect_args={"connect_timeout": 1})
    with TestClient(create_app(dead, engine)) as c:
        health = c.get("/api/v1/health")
        assert health.status_code == 200
        assert health.json()["status"] == "down"
        assert health.json()["checks"]["database"]["status"] == "down"
        assert c.get("/api/v1/health/ready").status_code == 503
    engine.dispose()


def test_redis_down_is_degraded_and_not_ready(api_settings, engine):
    settings = api_settings.model_copy(update={"redis_url": "redis://127.0.0.1:1/0"})
    with TestClient(create_app(settings, engine)) as c:
        body = c.get("/api/v1/health").json()
        assert body["status"] == "degraded"
        assert body["checks"]["redis"]["status"] == "down"
        assert c.get("/api/v1/health/ready").status_code == 503


def test_health_never_leaks_credentials(client, test_database_url):
    password = make_url(test_database_url).password
    text = client.get("/api/v1/health").text
    assert password not in text
    assert "postgresql" not in text


def test_every_response_has_a_request_id(client):
    response = client.get("/api/v1/health", headers={"X-Request-ID": "abc-123"})
    assert response.headers["X-Request-ID"] == "abc-123"
    unsafe = client.get("/api/v1/health", headers={"X-Request-ID": "bad id\twith spaces"})
    assert unsafe.headers["X-Request-ID"] != "bad id\twith spaces"
