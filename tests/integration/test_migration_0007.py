from __future__ import annotations

from alembic import command
from sqlalchemy import text

from nie_core.db.session import make_engine
from tests.conftest import alembic_config, recreate_database

_SEED = """
INSERT INTO novel_projects (id, slug, title) VALUES
  ('00000000-0000-0000-0000-000000000001', 'n', 'N');
INSERT INTO novel_sources (id, novel_id, source_name, source_type) VALUES
  ('00000000-0000-0000-0000-000000000002', '00000000-0000-0000-0000-000000000001',
   'a.epub', 'translation');
INSERT INTO source_revisions (id, source_id, revision_label, file_path, file_sha256,
                              file_size_bytes) VALUES
  ('00000000-0000-0000-0000-000000000003', '00000000-0000-0000-0000-000000000002',
   'aaaa', 'originals/a.epub', repeat('a', 64), 1);
INSERT INTO writing_projects (slug, title, source_revision_id) VALUES
  ('continuation', 'C', '00000000-0000-0000-0000-000000000003'), ('original', 'O', NULL);
INSERT INTO rights_grants (project_id, basis, permitted_ops, allowed_providers,
                           attestation_text, created_by)
SELECT id, 'OWN_WORK', '["EXTERNAL_PROCESSING"]', '["x"]', 'seeded grant text', 't'
FROM writing_projects;
"""


def test_0007_marks_old_continuations_and_revokes_their_own_work_grants(
    test_database_url: str,
) -> None:
    url = test_database_url.replace("_test", "_mig7_test")
    recreate_database(url)
    cfg = alembic_config(url)
    command.upgrade(cfg, "0006")
    eng = make_engine(url)
    with eng.begin() as c:
        c.exec_driver_sql(_SEED)
    command.upgrade(cfg, "0007")
    with eng.connect() as c:
        rows = c.execute(
            text(
                "SELECT p.slug, p.data_class, g.revoked_at IS NOT NULL FROM writing_projects p "
                "JOIN rights_grants g ON g.project_id = p.id ORDER BY p.slug"
            )
        ).all()
    assert [tuple(r) for r in rows] == [
        ("continuation", "UNVERIFIED_SOURCE", True),
        ("original", "OWN_WORK", False),
    ]
    eng.dispose()
