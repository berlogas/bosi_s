"""Подключение к БД (SQLite + WAL) и фабрика сессий."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Engine, create_engine, event, inspect
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.db.models import Base

_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def _apply_sqlite_pragmas(dbapi_connection, _connection_record) -> None:  # noqa: ANN001
    cursor = dbapi_connection.cursor()
    # WAL — устойчивость и параллельное чтение во время долгих RAG-запросов;
    # на dev-машине (slow inference) это заметно снижает блокировки.
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA synchronous=NORMAL")
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA busy_timeout=15000")
    cursor.close()


def get_engine(url: str | None = None, *, echo: bool = False) -> Engine:
    global _engine
    if _engine is not None and url is None:
        return _engine
    settings = get_settings()
    db_url = url or settings.resolved_db_url
    engine = create_engine(
        db_url,
        echo=echo,
        future=True,
        pool_pre_ping=True,
        connect_args=({"check_same_thread": False, "timeout": 30}
                       if db_url.startswith("sqlite") else {}),
    )
    if db_url.startswith("sqlite"):
        event.listen(engine, "connect", _apply_sqlite_pragmas)
    if url is None:
        _engine = engine
    return engine


def get_session_factory(engine: Engine | None = None) -> sessionmaker[Session]:
    global _session_factory
    if _session_factory is not None and engine is None:
        return _session_factory
    factory = sessionmaker(bind=engine or get_engine(), expire_on_commit=False, future=True)
    if engine is None:
        _session_factory = factory
    return factory


def init_db(engine: Engine | None = None) -> None:
    """Создать отсутствующие таблицы.

    Это удобно для dev-базы с нуля и тестов, но не заменяет миграции: новые
    колонки в существующих таблицах `create_all` не добавляет. Актуальность
    схемы проверяет :func:`schema_drift` (см. startup в `app.main`), а
    миграции накатываются `make migrate` / `alembic upgrade head`.
    """
    Base.metadata.create_all(bind=engine or get_engine())


def schema_drift(engine: Engine | None = None) -> list[str]:
    """Расхождения фактической схемы БД с моделями (таблицы и колонки).

    Проверяет только наличие таблиц/колонок — типы и индексы намеренно не
    сравниваются, иначе проверка ломалась бы на диалектных мелочах. Пустой
    список означает, что схема содержит всё, что ожидает код.
    """
    target = engine or get_engine()
    inspector = inspect(target)
    existing_tables = set(inspector.get_table_names())
    problems: list[str] = []
    for table_name, table in Base.metadata.tables.items():
        if table_name not in existing_tables:
            problems.append(f"нет таблицы {table_name}")
            continue
        db_columns = {column["name"] for column in inspector.get_columns(table_name)}
        expected = {column.name for column in table.columns}
        missing = sorted(expected - db_columns)
        if missing:
            problems.append(f"{table_name}: нет колонок {', '.join(missing)}")
    return problems


@contextmanager
def session_scope() -> Iterator[Session]:
    """Транзакционный scope для фоновых задач и скриптов."""
    session = get_session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@contextmanager
def atomic(db: Session) -> Iterator[Session]:
    """Выполнить несколько операций как одну транзакцию.

    Сервисы и репозитории по историческим причинам вызывают ``db.commit()``
    сами. Внутри этого контекста такие вызовы становятся ``flush()``, а
    фиксация происходит один раз на выходе; при любом исключении откатывается
    вся группа изменений (включая аудит и обновление сессии).
    """
    depth = int(db.info.get("_atomic_depth", 0))
    if depth:
        # Вложенный atomic не фиксирует транзакцию — это делает внешний.
        db.info["_atomic_depth"] = depth + 1
        try:
            yield db
        finally:
            db.info["_atomic_depth"] = depth
        return

    original_commit = db.commit
    db.commit = db.flush  # type: ignore[method-assign]
    db.info["_atomic_depth"] = 1
    try:
        yield db
        original_commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.info.pop("_atomic_depth", None)
        del db.commit


def get_db() -> Iterator[Session]:
    """FastAPI-зависимость: синхронная сессия (выполняется в threadpool).

    При исключении в обработчике незакоммиченные изменения откатываются
    явно, чтобы сессия не возвращалась в пул с «грязной» транзакцией.
    """
    session = get_session_factory()()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def dispose_engine() -> None:
    global _engine, _session_factory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _session_factory = None