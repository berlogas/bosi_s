"""Точка входа boasi_s backend."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api import (
    admin,
    auth,
    chat,
    documents,
    health,
    history,
    metrics,
    projects,
    session_documents,
    sessions,
    tasks,
    users,
)
from app.config import get_settings
from app.core.errors import register_exception_handlers
from app.core.leases import leases
from app.core.logging import setup_logging
from app.db.session import dispose_engine, init_db, schema_drift
from app.services.pqa_registry import get_registry, reset_registry
from app.workers.heartbeat import heartbeat_loop
from app.workers.reaper import reaper_loop, reaper_once

logger = logging.getLogger("boasi")


@asynccontextmanager
async def lifespan(app: FastAPI):  # noqa: ANN201
    settings = get_settings()
    setup_logging(settings.log_level)
    for message in settings.validate_runtime():
        logger.warning("Конфигурация: %s", message)
    settings.ensure_dirs()
    init_db()
    # `create_all` не добавляет колонки в уже существующие таблицы: если схема
    # отстала от моделей, в prod падаем сразу с понятной подсказкой, а в dev
    # предупреждаем — иначе ошибка всплыла бы позже как «no such column».
    problems = schema_drift()
    if problems:
        message = (
            "Схема БД расходится с моделями: "
            + "; ".join(problems)
            + ". Примените миграции: make migrate (alembic upgrade head)."
        )
        if settings.environment == "prod":
            raise RuntimeError(message)
        logger.error(message)
    logger.info("boasi_s backend started", extra=settings.public_summary())

    # Восстанавливаем состояние PaperQA из БД (глобальная коллекция + сессии).
    # Ошибка восстановления не должна ронять старт: платформа остаётся рабочей,
    # просто индекс пуст и его можно пересобрать (Фаза 4: реиндексация).
    registry = get_registry()
    app.state.registry = registry
    try:
        restored = await registry.global_service().restore_state()
        logger.info("PaperQA: восстановлено документов=%d", restored)
    except Exception:
        logger.exception("PaperQA: не удалось восстановить состояние глобальной базы")

    # Прогон массового добавления, оставшийся `running`, означает обрыв
    # процесса посреди обработки inbox: закрываем его с причиной и убираем
    # незавершённые файлы `*.inbox-partial` (см. services/inbox.py).
    try:
        from app.db.session import get_session_factory
        from app.services.inbox import InboxService

        session_factory = get_session_factory()
        if session_factory is not None:
            with session_factory() as scan_db:
                closed = InboxService(settings).reconcile_interrupted(scan_db)
            if closed:
                logger.warning(
                    "Inbox: закрыто прерванных прогонов — %d (файлы ждут повторного запуска)",
                    closed,
                )
    except Exception:
        logger.exception("Inbox: не удалось проверить прерванные прогоны")

    # Фоновые задачи: heartbeat (TTL открытых сессий) и reaper (архив/purge).
    # Первый проход reaper'а выполняем сразу — протухшее архивируется без задержки.
    background = [
        asyncio.create_task(heartbeat_loop(), name="heartbeat"),
        asyncio.create_task(reaper_loop(), name="reaper"),
    ]
    app.state.background = background
    try:
        await reaper_once()
    except Exception:
        logger.exception("Reaper: первоначальный проход не удался")

    try:
        yield
    finally:
        for task in background:
            task.cancel()
        for task in background:
            try:
                await task
            except asyncio.CancelledError:
                pass
            except Exception:
                logger.exception("Фоновая задача %s упала при остановке", task.get_name())
        leases.clear()

    try:
        await registry.persist_global()
    except Exception:
        logger.exception("PaperQA: не удалось сохранить состояние")
    dispose_engine()
    logger.info("boasi_s backend stopped")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="boasi_s API",
        version=__version__,
        description="Локальная научная RAG-платформа на PaperQA2",
        lifespan=lifespan,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
    )
    # Приватность: API слушает только локально, CORS — только для React dev-сервера
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    register_exception_handlers(app)
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(admin.router)
    app.include_router(sessions.router)
    app.include_router(users.router)
    app.include_router(documents.router)
    app.include_router(documents.knowledge_router)
    app.include_router(session_documents.router)
    app.include_router(chat.router)
    app.include_router(history.router)
    app.include_router(projects.router)
    app.include_router(projects.journals_router)
    app.include_router(tasks.router)
    app.include_router(metrics.router)
    return app


def _reset_state() -> None:  # pragma: no cover - только для тестов
    reset_registry()


app = create_app()
