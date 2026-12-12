from pathlib import Path

import pytest
from pydantic import ValidationError

from nie_core.config import Settings, mask_url

DB = "postgresql+psycopg://nie:pw123@127.0.0.1:5432/nie"


def make(**kwargs) -> Settings:
    return Settings(_env_file=None, database_url=DB, **kwargs)


def test_database_url_is_required(monkeypatch):
    monkeypatch.delenv("NIE_DATABASE_URL", raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_defaults_match_blueprint_limits():
    s = make()
    assert s.max_llm_concurrency == 2
    assert s.max_deep_reasoning_jobs == 1
    assert s.max_extraction_workers == 2
    assert s.max_parser_workers == 2
    assert s.max_active_analysis_projects == 1


def test_log_level_is_case_insensitive():
    assert make(log_level="debug").log_level == "DEBUG"


def test_invalid_log_level_is_rejected():
    with pytest.raises(ValidationError):
        make(log_level="LOUD")


def test_limits_have_bounds():
    with pytest.raises(ValidationError):
        make(max_llm_concurrency=0)
    with pytest.raises(ValidationError):
        make(max_llm_concurrency=99)


def test_data_root_is_absolute_and_derived_dirs_live_under_it(tmp_path: Path):
    s = make(data_root=tmp_path / "d")
    assert s.data_root.is_absolute()
    assert s.originals_dir == s.data_root / "originals"
    assert s.exports_dir.parent == s.data_root


def test_mask_url_hides_password_only():
    masked = mask_url(DB)
    assert "pw123" not in masked
    assert masked.startswith("postgresql+psycopg://nie:***@")


def test_redacted_settings_never_contain_password():
    dumped = make().redacted()
    assert "pw123" not in str(dumped)
    assert dumped["database_url"].endswith("/nie")


def test_database_name_property():
    assert make().database_name == "nie"


def test_owner_url_falls_back_to_the_database_url():
    assert make(migration_database_url=None).owner_database_url == DB
    owner = "postgresql+psycopg://owner:ow456@127.0.0.1:5432/nie"
    assert make(migration_database_url=owner).owner_database_url == owner


def test_redacted_settings_hide_the_owner_url_and_the_app_password():
    dumped = str(
        make(
            migration_database_url="postgresql+psycopg://owner:ow456@127.0.0.1:5432/nie",
            app_db_password="app789",
        ).redacted()
    )
    assert "ow456" not in dumped and "app789" not in dumped


@pytest.mark.parametrize(
    "url", ["api.deepseek.com", "", "ftp://api.deepseek.com", "https://", "https:///v1", "//x.test"]
)
def test_a_base_url_without_scheme_or_host_is_refused(url):
    with pytest.raises(ValidationError):
        make(llm_base_url=url)


def test_a_base_url_with_a_scheme_and_host_is_kept():
    assert make(llm_base_url="https://api.test/v1").llm_base_url == "https://api.test/v1"
    assert make(llm_base_url="http://localhost:8080").llm_base_url == "http://localhost:8080"
