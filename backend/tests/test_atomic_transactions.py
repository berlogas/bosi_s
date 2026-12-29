"""Транзакционная целостность многошаговых операций.

Проверяем, что ``atomic(db)`` откладывает промежуточные ``db.commit()``
сервисов/репозиториев до выхода из блока и откатывает всю группу изменений
(реестр, план разделов, аудит, сессию), если падает любой следующий шаг.
"""

from __future__ import annotations

import pytest
from sqlalchemy import func, select

from tests.conftest import login_headers


@pytest.fixture
async def researcher(client, researcher_user):
    return await login_headers(client, "ivanov", "researcher-pass-123")


@pytest.fixture
async def admin(client, admin_user):
    return await login_headers(client, "admin", "admin-pass-123")


@pytest.fixture
async def session_id(client, researcher):
    response = await client.post("/api/sessions", json={"title": "Транзакции"}, headers=researcher)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _boom(*_args, **_kwargs):
    raise RuntimeError("второй шаг операции упал")


def test_atomic_defers_commit_until_exit_and_supports_nesting(
    db, db_engine, researcher_user
) -> None:
    from sqlalchemy.orm import sessionmaker

    from app.db.models import ResearchSession
    from app.db.repositories.users import create_research_session
    from app.db.session import atomic

    other = sessionmaker(bind=db_engine, expire_on_commit=False, future=True)()
    try:
        with atomic(db):
            create_research_session(db, researcher_user, "Первый")
            with atomic(db):
                create_research_session(db, researcher_user, "Второй")
            # Внутренний и внешний commit() превратились в flush():
            # из другого соединения записи ещё не видны.
            assert other.scalar(select(func.count()).select_from(ResearchSession)) == 0
        assert other.scalar(select(func.count()).select_from(ResearchSession)) == 2
    finally:
        other.close()


def test_atomic_rolls_back_all_changes_when_body_raises(db, researcher_user) -> None:
    from app.db.models import ResearchSession
    from app.db.repositories.users import create_research_session
    from app.db.session import atomic

    with pytest.raises(RuntimeError, match="конец"), atomic(db):
        create_research_session(db, researcher_user, "Откатится")
        db.commit()
        raise RuntimeError("конец")

    assert db.scalar(select(func.count()).select_from(ResearchSession)) == 0


async def test_create_project_rolls_back_when_audit_fails(client, researcher, monkeypatch) -> None:
    import app.api.projects as projects_api
    from app.db.models import Project, ResearchSession, SectionPlan
    from app.db.session import get_session_factory

    response = await client.post("/api/sessions", json={"title": "Проект"}, headers=researcher)
    session_id = response.json()["id"]
    monkeypatch.setattr(projects_api, "audit", _boom)

    with pytest.raises(RuntimeError):
        await client.post(
            f"/api/sessions/{session_id}/projects",
            json={"title": "Упадёт", "sections": [{"name": "Introduction"}, {"name": "Methods"}]},
            headers=researcher,
        )

    with get_session_factory()() as check_db:
        assert check_db.scalar(select(func.count()).select_from(Project)) == 0
        assert check_db.scalar(select(func.count()).select_from(SectionPlan)) == 0
        session = check_db.get(ResearchSession, session_id)
        assert session.last_action_type is None


async def test_admin_document_update_rolls_back_when_audit_fails(
    client, admin, monkeypatch
) -> None:
    import app.api.documents as documents_api
    from app.db.models import (
        DocumentCategory,
        DocumentVisibility,
        User,
    )
    from app.db.repositories import documents as docs_repo
    from app.db.session import get_session_factory

    with get_session_factory()() as db:
        actor = db.scalar(select(User).where(User.username == "admin"))
        document = docs_repo.upsert_document(
            db,
            dockey="atomic-global-doc",
            docname="manual.txt",
            title="Старое название",
            filename="manual.txt",
            category=DocumentCategory.global_knowledge,
            visibility=DocumentVisibility.global_,
            session_id=None,
            owner_user_id=actor.id,
            added_by=actor.id,
        )
        document_id = document.id

    monkeypatch.setattr(documents_api, "audit", _boom)

    with pytest.raises(RuntimeError):
        await client.patch(
            f"/api/admin/documents/{document_id}", json={"title": "Новое название"}, headers=admin
        )

    with get_session_factory()() as check_db:
        assert docs_repo.get_document(check_db, document_id).title == "Старое название"


async def test_session_document_update_rolls_back_when_touch_fails(
    client, researcher, session_id, monkeypatch
) -> None:
    import app.api.session_documents as session_documents_api
    from app.db.models import (
        DocumentCategory,
        DocumentVisibility,
        ResearchSession,
    )
    from app.db.repositories import documents as docs_repo
    from app.db.session import get_session_factory

    with get_session_factory()() as db:
        session = db.get(ResearchSession, session_id)
        document = docs_repo.upsert_document(
            db,
            dockey="atomic-session-doc",
            docname="data.csv",
            title="Старое название",
            filename="data.csv",
            category=DocumentCategory.temp_literature,
            visibility=DocumentVisibility.session,
            session_id=session_id,
            owner_user_id=session.user_id,
            added_by=session.user_id,
        )
        document_id = document.id

    monkeypatch.setattr(session_documents_api, "touch_session", _boom)

    with pytest.raises(RuntimeError):
        await client.patch(
            f"/api/sessions/{session_id}/documents/{document_id}",
            json={"title": "Новое название"},
            headers=researcher,
        )

    with get_session_factory()() as check_db:
        assert docs_repo.get_document(check_db, document_id).title == "Старое название"


async def test_login_rolls_back_token_and_last_login_when_audit_fails(
    client, admin_user, monkeypatch
) -> None:
    import app.api.auth as auth_api
    from app.db.models import RefreshToken, User
    from app.db.session import get_session_factory

    with get_session_factory()() as db:
        user = db.scalar(select(User).where(User.username == "admin"))
        before_tokens = db.scalar(select(func.count()).select_from(RefreshToken))
        before_login_at = user.last_login_at

    monkeypatch.setattr(auth_api, "audit", _boom)

    with pytest.raises(RuntimeError):
        await client.post(
            "/api/auth/login", json={"username": "admin", "password": "admin-pass-123"}
        )

    with get_session_factory()() as check_db:
        assert check_db.scalar(select(func.count()).select_from(RefreshToken)) == before_tokens
        user = check_db.scalar(select(User).where(User.username == "admin"))
        assert user.last_login_at == before_login_at


async def test_refresh_rolls_back_rotation_when_audit_fails(
    client, admin_user, monkeypatch
) -> None:
    import app.api.auth as auth_api
    from app.core.security import hash_token
    from app.db.models import RefreshToken
    from app.db.session import get_session_factory

    login = await client.post(
        "/api/auth/login", json={"username": "admin", "password": "admin-pass-123"}
    )
    assert login.status_code == 200, login.text
    refresh_token = login.json()["tokens"]["refresh_token"]

    monkeypatch.setattr(auth_api, "audit", _boom)

    with pytest.raises(RuntimeError):
        await client.post("/api/auth/refresh", json={"refresh_token": refresh_token})

    with get_session_factory()() as check_db:
        record = check_db.scalar(
            select(RefreshToken).where(RefreshToken.token_hash == hash_token(refresh_token))
        )
        assert record is not None
        assert record.revoked_at is None


async def test_admin_user_update_rolls_back_when_audit_fails(
    client, admin, admin_user, monkeypatch
) -> None:
    import app.api.admin as admin_api
    from app.db.models import User
    from app.db.session import get_session_factory

    with get_session_factory()() as db:
        user = db.scalar(select(User).where(User.username == "admin"))
        user_id = user.id
        old_name = user.full_name

    monkeypatch.setattr(admin_api, "audit", _boom)

    with pytest.raises(RuntimeError):
        await client.patch(
            f"/api/admin/users/{user_id}", json={"full_name": "Новое имя"}, headers=admin
        )

    with get_session_factory()() as check_db:
        user = check_db.get(User, user_id)
        assert user.full_name == old_name


async def test_session_update_rolls_back_when_audit_fails(
    client, researcher, session_id, monkeypatch
) -> None:
    import app.api.sessions as sessions_api
    from app.db.models import ResearchSession
    from app.db.session import get_session_factory

    with get_session_factory()() as db:
        session = db.get(ResearchSession, session_id)
        old_title = session.title
        old_action = session.last_action_type

    monkeypatch.setattr(sessions_api, "audit", _boom)

    with pytest.raises(RuntimeError):
        await client.patch(
            f"/api/sessions/{session_id}", json={"title": "Новое имя"}, headers=researcher
        )

    with get_session_factory()() as check_db:
        session = check_db.get(ResearchSession, session_id)
        assert session.title == old_title
        assert session.last_action_type == old_action
