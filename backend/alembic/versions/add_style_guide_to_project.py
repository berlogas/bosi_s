"""Add style_guide_document_id to projects table

Revision ID: add_style_guide_to_project
Revises: add_order_to_project
Create Date: 2026-12-28

"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'add_style_guide_to_project'
down_revision: str | None = 'add_order_to_project'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Прежние версии приложения поднимали схему через `create_all`, поэтому в
    # dev-БД колонка могла появиться раньше миграции (без индекса и FK).
    # Проверяем фактическое состояние, чтобы `upgrade head` был безопасен.
    inspector = sa.inspect(op.get_bind())
    columns = {column['name'] for column in inspector.get_columns('projects')}
    indexes = {index['name'] for index in inspector.get_indexes('projects')}
    column_name = 'style_guide_document_id'
    index_name = 'ix_projects_style_guide_document_id'
    fk_name = 'fk_projects_style_guide_document_id_documents'
    if column_name not in columns:
        # Обычный путь: колонки ещё нет — batch создаёт её вместе с индексом и FK.
        with op.batch_alter_table('projects', schema=None) as batch_op:
            batch_op.add_column(
                sa.Column(column_name, sa.String(length=36), nullable=True)
            )
            batch_op.create_index(
                batch_op.f(index_name),
                [column_name],
                unique=False,
            )
            batch_op.create_foreign_key(
                fk_name,
                'documents',
                [column_name],
                ['id'],
                ondelete='SET NULL',
            )
        return

    # Колонка уже есть (создана через create_all). Индекс добавляем напрямую:
    # пересборка старой таблицы через batch падает на SQLite из-за
    # нестандартного DEFAULT "ru" у language, который оставлял create_all.
    if index_name not in indexes:
        op.create_index(index_name, 'projects', [column_name], unique=False)


def downgrade() -> None:
    with op.batch_alter_table('projects', schema=None) as batch_op:
        batch_op.drop_constraint(
            'fk_projects_style_guide_document_id_documents', type_='foreignkey'
        )
        batch_op.drop_index(batch_op.f('ix_projects_style_guide_document_id'))
        batch_op.drop_column('style_guide_document_id')
