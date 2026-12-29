"""Починить схему legacy-БД: FK style_guide_document_id и временные таблицы.

Revision ID: b8f1c2d3e4a5
Revises: add_style_guide_to_project
Create Date: 2026-12-29

Старые dev-БД создавались через `Base.metadata.create_all`, и миграция
`add_style_guide_to_project` видела уже существующую колонку — она добавляла
только индекс, но не FK `ON DELETE SET NULL`. Такие же БД могли остаться с
`_alembic_tmp_*` после прерванной batch-миграции. Ревизия идемпотентна:
на свежей БД (FK уже есть) ничего не делает.
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b8f1c2d3e4a5"
down_revision: str | None = "add_style_guide_to_project"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _drop_alembic_tmp_tables(bind: sa.Connection) -> None:
    rows = bind.execute(
        sa.text(
            "SELECT name FROM sqlite_master "
            "WHERE type = 'table' AND name LIKE '\\_alembic\\_tmp\\_%' ESCAPE '\\'"
        )
    ).scalars()
    for name in list(rows):
        quoted = '"' + name.replace('"', '""') + '"'
        op.execute(sa.text(f"DROP TABLE {quoted}"))


def _has_style_guide_fk(bind: sa.Connection) -> bool:
    inspector = sa.inspect(bind)
    for fk in inspector.get_foreign_keys("projects"):
        if "style_guide_document_id" in (fk.get("constrained_columns") or []):
            return True
    return False


def _rebuild_projects_with_fk(bind: sa.Connection) -> None:
    """Пересобрать таблицу projects: batch-режим падает на DEFAULT "ru".

    Старый create_all оставлял `DEFAULT "ru"` (идентификатор в кавычках),
    который SQLAlchemy при копировании таблицы превращает в выражение и
    SQLite отвергает. Здесь DDL задаётся явно, заодно нормализуется
    `DEFAULT 'ru'`.

    ВАЖНО: вызывается только при выключенных foreign_keys (движок Alembic CLI
    по умолчанию их не включает), иначе DROP TABLE каскадно удалит дочерние
    строки проектов.
    """
    op.execute(
        sa.text(
            """
            CREATE TABLE _projects_fk_fix (
                id VARCHAR(36) NOT NULL,
                session_id VARCHAR(36) NOT NULL,
                title VARCHAR(512) NOT NULL,
                target_journal VARCHAR(255),
                status VARCHAR(9) NOT NULL,
                sections JSON NOT NULL,
                created_at DATETIME NOT NULL,
                updated_at DATETIME NOT NULL,
                language VARCHAR(10) NOT NULL DEFAULT 'ru',
                style_guide_document_id VARCHAR(36),
                "order" INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (id),
                FOREIGN KEY(session_id) REFERENCES research_sessions (id)
                    ON DELETE CASCADE,
                CONSTRAINT fk_projects_style_guide_document_id_documents
                    FOREIGN KEY(style_guide_document_id) REFERENCES documents (id)
                    ON DELETE SET NULL
            )
            """
        )
    )
    op.execute(
        sa.text(
            """
            INSERT INTO _projects_fk_fix (
                id, session_id, title, target_journal, status, sections,
                created_at, updated_at, language, style_guide_document_id, "order"
            )
            SELECT
                id, session_id, title, target_journal, status, sections,
                created_at, updated_at, language, style_guide_document_id, "order"
            FROM projects
            """
        )
    )
    op.execute(sa.text("DROP TABLE projects"))
    op.execute(sa.text("ALTER TABLE _projects_fk_fix RENAME TO projects"))
    op.execute(
        sa.text("CREATE INDEX IF NOT EXISTS ix_projects_session_id ON projects (session_id)")
    )
    op.execute(
        sa.text(
            "CREATE INDEX IF NOT EXISTS ix_projects_style_guide_document_id "
            "ON projects (style_guide_document_id)"
        )
    )


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "sqlite":
        return
    _drop_alembic_tmp_tables(bind)
    inspector = sa.inspect(bind)
    columns = {column["name"] for column in inspector.get_columns("projects")}
    if "style_guide_document_id" in columns and not _has_style_guide_fk(bind):
        fk_enabled = bind.execute(sa.text("PRAGMA foreign_keys")).scalar()
        if fk_enabled:
            raise RuntimeError(
                "Миграция b8f1c2d3e4a5 пересобирает projects и требует "
                "PRAGMA foreign_keys=OFF; запустите alembic CLI отдельно от backend."
            )
        _rebuild_projects_with_fk(bind)


def downgrade() -> None:
    # Ревизия ремонтная: возвращать отсутствующий FK и мусорные таблицы не нужно.
    pass
