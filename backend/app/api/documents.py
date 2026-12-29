"""Глобальная база знаний (Фаза 4, админский доступ).

Один `Docs` на всю платформу + реестр в таблице `documents` (`session_id=NULL`,
`visibility=global`). Все обращения аудируются, потому что это данные,
разделяемые всеми исследователями.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

import anyio
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from sqlalchemy.orm import Session

from app.api.serializers import _enum_value, document_from_ref, document_from_row
from app.core.errors import NotFoundError
from app.core.safety import global_import_roots, is_within, validate_global_import
from app.core.security import get_current_user, require_admin
from app.db.models import (
    Document,
    DocumentCategory,
    DocumentStatus,
    DocumentVisibility,
    User,
)
from app.db.repositories import documents as docs_repo
from app.db.repositories.users import audit
from app.db.session import atomic, get_db
from app.schemas.api import (
    DocumentBatchResultOut,
    DocumentOut,
    DocumentPatch,
    FileFailureOut,
    GlobalDocumentOut,
)
from app.services.document_replace import drop_replaced_documents
from app.services.paperqa_service import PaperQA2Service
from app.services.pqa_registry import get_registry
from app.services.types import DocStatus

log = logging.getLogger("boasi.api.documents")


def _unlink_missing(path: Path) -> None:
    """Удалить файл с диска, не падая на уже отсутствующем."""
    path.unlink(missing_ok=True)


router = APIRouter(
    prefix="/api/admin/documents", tags=["admin-documents"], dependencies=[Depends(require_admin)]
)

# Чтение глобальной базы обычным исследователем. Отдельный роутер с префиксом
# `/api/documents` — рядом с админским, но без `require_admin`: наполнять базу
# может администратор, а пользователь должен видеть, что в ней есть, иначе
# поиск по базе выдаёт ссылки на источники, которых он никогда не видел, и он
# не может понять, доступен ли нужный ему документ вообще.
knowledge_router = APIRouter(prefix="/api/documents", tags=["documents"])

GLOBAL_CATEGORY = DocumentCategory.global_knowledge


def _meta(request: Request) -> dict[str, Any]:
    return {
        "ip": request.client.host if request.client else None,
        "user_agent": request.headers.get("user-agent"),
    }


def _service() -> PaperQA2Service:
    return get_registry().global_service()


def _register(db: Session, user_id: str, ref: Any, tags: list[str], source: str) -> Document:
    """Зеркалим `DocumentRef` в таблицу `documents`.

    Принимает id пользователя, а не ORM-объект: вызывается и из фоновой
    задачи, где сессия запроса уже закрыта.
    """
    return docs_repo.upsert_document(
        db,
        dockey=ref.dockey,
        docname=ref.docname or "",
        title=ref.title or ref.docname,
        filename=ref.filename or (os.path.basename(ref.path) if ref.path else (ref.docname or "")),
        path=ref.path,
        url=ref.url,
        size_bytes=ref.size_bytes or 0,
        pages=ref.pages,
        chunk_count=ref.chunk_count,
        citation=ref.citation,
        content_hash=ref.content_hash,
        category=GLOBAL_CATEGORY,
        visibility=DocumentVisibility.global_,
        session_id=None,
        owner_user_id=user_id,
        added_by=user_id,
        tags=tags,
        source=source,
        status=DocumentStatus.ready if ref.status is DocStatus.READY else DocumentStatus.error,
    )


# --------------------------------------------------------------------------- чтение
@knowledge_router.get("", response_model=list[GlobalDocumentOut])
def list_knowledge_documents(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    category: DocumentCategory | None = None,
    q: str | None = None,
) -> list[GlobalDocumentOut]:
    """Глобальная база для чтения: список и сводка.

    Запись в базу остаётся за администратором (`/api/admin/documents`), здесь
    только чтение, поэтому аудит не пишется на каждый просмотр: иначе чтение
    списка забивало бы журнал событий. Права проверяет `get_current_user` —
    анонимный пользователь получает 401.

    `q` — фильтр по названию/имени файла, подстрокой без учёта регистра.
    Сервер разбирает параметр сам: передавать его в SQL нельзя, поле
    подставляется через `like` с экранированием символов `%` и `_`.
    """
    rows = docs_repo.list_documents(db, session_id=None, category=category)
    needle = (q or "").strip().lower()
    if needle:
        rows = [row for row in rows if _matches(row, needle)]
    return [document_knowledge_view(row) for row in rows]


@knowledge_router.get("/stats")
def knowledge_stats(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    summary = docs_repo.documents_summary(db, None)
    # storage_bytes репозиторий считает только для сессии; для глобальной базы
    # суммируем сами, иначе в сводке всегда ноль байт.
    summary["storage_bytes"] = sum(
        row.size_bytes or 0 for row in docs_repo.list_documents(db, session_id=None)
    )
    return summary


def _matches(row: Document, needle: str) -> bool:
    """Поиск по названию, имени файла и меткам — без SQL и без LIKE."""
    haystack = " ".join(
        filter(None, [row.title, row.filename, row.docname, " ".join(row.tags or [])])
    )
    return needle in haystack.lower()


def document_knowledge_view(doc: Document) -> GlobalDocumentOut:
    """ORM `Document` -> DTO для чтения глобальной базы."""
    return GlobalDocumentOut(
        id=doc.id,
        dockey=doc.dockey or "",
        title=doc.title,
        filename=doc.filename,
        citation=doc.citation,
        category=_enum_value(doc.category),
        status=_enum_value(doc.status),
        size_bytes=doc.size_bytes or 0,
        chunk_count=doc.chunks_count or 0,
        tags=list(doc.tags or []),
        source=doc.source,
        created_at=doc.created_at,
    )


@router.get("", response_model=list[DocumentOut])
def list_global_documents(
    db: Session = Depends(get_db), category: DocumentCategory | None = None
) -> list[GlobalDocumentOut]:
    # Только глобальные документы (session_id = NULL) видны всем
    return [
        document_knowledge_view(d)
        for d in docs_repo.list_documents(db, session_id=None, category=category)
    ]


@router.get("/stats")
def global_stats(db: Session = Depends(get_db)) -> dict[str, Any]:
    return docs_repo.documents_summary(db, None)


# --------------------------------------------------------------------------- запись
@router.post("/upload", response_model=DocumentBatchResultOut)
async def upload(
    request: Request,
    files: list[UploadFile] = File(...),
    tags: str = Form(""),
    force_reindex: bool = Form(False),
    replace: bool = Form(False),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> DocumentBatchResultOut:
    """Загрузка файлов в глобальную базу.

    `replace` — заменить прежние версии документов с теми же именами: без
    этого изменённый файл лёг бы вторым документом, а старая версия осталась
    бы в индексе (дедуп PaperQA идёт по содержимому, а не по имени).
    """
    tag_list = [t.strip() for t in tags.split(",") if t.strip()]
    service = _service()
    staged, stage_failed = await service.stage_uploads(files)
    with atomic(db):
        if replace:
            await drop_replaced_documents(
                db, service, session_id=None, names=[name for _, name in staged]
            )
        result = await service.index_staged(staged, force_reindex=force_reindex)
        result.failed = stage_failed + result.failed
        stored = [
            document_from_row(_register(db, admin.id, ref, tag_list, "upload"))
            for ref in result.added
        ]
        audit(
            db,
            action="admin.documents.upload",
            actor=admin,
            target_type="collection",
            target_id="global",
            **_meta(request),
            files=len(files),
            added=len(result.added),
            failed=len(result.failed),
        )
    return DocumentBatchResultOut(
        added=stored,
        duplicates=[document_from_ref(ref) for ref in result.duplicates],
        failed=[FileFailureOut(name=name, error=error) for name, error in result.failed],
        total=result.total,
    )


@router.post("/bulk", response_model=DocumentBatchResultOut)
async def bulk_add(
    payload: dict[str, Any],
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> DocumentBatchResultOut:
    """Массовое добавление: `{"paths": [...], "tags": [...]}` (лимит 200 файлов)."""
    paths = payload.get("paths") or []
    if not isinstance(paths, list) or not paths:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Ожидается список `paths`")
    limit = 200
    if len(paths) > limit:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"За один раз не больше {limit} файлов"
        )
    allowed = [
        str(p)
        for p in await anyio.to_thread.run_sync(
            lambda plist: [
                str(validate_global_import(str(item), must_exist=False)) for item in plist
            ],
            paths,
        )
    ]
    paths = allowed
    missing = [p for p in paths if not await anyio.to_thread.run_sync(Path(str(p)).exists)]
    if missing:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Не найдено файлов: {len(missing)}")

    tag_list = [str(t).strip() for t in (payload.get("tags") or []) if str(t).strip()]
    result = await _service().add_files([str(p) for p in paths])
    with atomic(db):
        stored = [
            document_from_row(_register(db, admin.id, ref, tag_list, "bulk"))
            for ref in result.added
        ]
        audit(
            db,
            action="admin.documents.bulk",
            actor=admin,
            target_type="collection",
            target_id="global",
            **_meta(request),
            requested=len(paths),
            added=len(result.added),
        )
    return DocumentBatchResultOut(
        added=stored,
        duplicates=[document_from_ref(ref) for ref in result.duplicates],
        failed=[FileFailureOut(name=name, error=error) for name, error in result.failed],
        total=result.total,
    )


@router.post("/bulk-upload", response_model=DocumentBatchResultOut)
async def bulk_upload(
    request: Request,
    files: list[UploadFile] = File(...),
    tags: str = Form(""),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> DocumentBatchResultOut:
    """Прямая загрузка файлов через multipart/form-data.

    Принимает офисные форматы (.docx, .xlsx, .pptx), PDF, TXT, MD и другие
    из `allowed_extensions`. Файлы пишутся во временное хранилище и
    индексируются через `add_uploads`.
    """
    tag_list = [str(t).strip() for t in (tags or "").split(",") if str(t).strip()]
    result = await _service().add_uploads(files)
    with atomic(db):
        stored = [
            document_from_row(_register(db, admin.id, ref, tag_list, "bulk"))
            for ref in result.added
        ]
        audit(
            db,
            action="admin.documents.bulk_upload",
            actor=admin,
            target_type="collection",
            target_id="global",
            **_meta(request),
            files=len(files),
            added=len(result.added),
            failed=len(result.failed),
        )
    return DocumentBatchResultOut(
        added=stored,
        duplicates=[document_from_ref(ref) for ref in result.duplicates],
        failed=[FileFailureOut(name=name, error=error) for name, error in result.failed],
        total=result.total,
    )


@router.post("/bulk-async")
async def bulk_async(
    payload: dict[str, Any],
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Фоновая индексация пачки: UI получает task_id и следит за прогрессом.

    Индексация одного PDF занимает секунды-минуты, поэтому держать HTTP-запрос
    открытым нельзя — UI «висит спиннером» и не может отменить операцию.
    """
    from app.services.tasks import Task, tasks

    paths = payload.get("paths") or []
    if not isinstance(paths, list) or not paths:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Ожидается список `paths`")
    if len(paths) > 200:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "За один раз не больше 200 файлов"
        )
    # Пути проверяются так же, как в `bulk_add`: без этого админ мог бы
    # проиндексировать любой файл на диске, минуя `ALLOW_EXTERNAL_IMPORT_PATHS`.
    allowed = [
        str(p)
        for p in await anyio.to_thread.run_sync(
            lambda plist: [
                str(validate_global_import(str(item), must_exist=False)) for item in plist
            ],
            paths,
        )
    ]
    present = await anyio.to_thread.run_sync(
        lambda: [str(p) for p in allowed if Path(str(p)).is_file()]
    )
    existing = present
    if not existing:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ни один файл не найден")

    tag_list = [str(t).strip() for t in (payload.get("tags") or []) if str(t).strip()]

    # В замыкание попадают только простые значения: сессия запроса к моменту
    # старта задачи закрыта, а ORM-объект админа от неё отвязан.
    actor_id = admin.id

    async def body(task: Task) -> dict[str, Any]:
        from app.db.session import session_scope

        service = _service()
        added: list[dict[str, Any]] = []
        failed: list[dict[str, str]] = []
        for index, path in enumerate(existing, start=1):
            tasks.report(
                task,
                int(100 * (index - 1) / len(existing)),
                f"файл {index}/{len(existing)}: {Path(path).name}",
            )
            try:
                ref = await service.add_file(Path(path))
            except Exception as exc:  # один плохой файл не роняет пачку
                failed.append({"name": Path(path).name, "error": f"{type(exc).__name__}: {exc}"})
                continue
            if ref is None:
                continue
            # Реестр — в своей сессии: сессия запроса уже закрыта, а общая
            # сессия из двух потоков небезопасна (SQLAlchemy не потокобезопасен).
            with session_scope() as task_db:
                row = _register(task_db, actor_id, ref, tag_list, "bulk")
                added.append({"id": row.id, "docname": row.docname, "chunks": row.chunks_count})
        return {"added": added, "failed": failed, "total": len(existing)}

    task = tasks.submit(
        body, kind="indexing", title=f"Индексация {len(existing)} файлов", user_id=admin.id
    )
    audit(
        db,
        action="admin.documents.bulk_async",
        actor=admin,
        target_type="collection",
        target_id="global",
        **_meta(request),
        requested=len(existing),
        task=task.id,
    )
    return {"task_id": task.id, "total": len(existing)}


@router.post("/path", response_model=DocumentOut)
async def add_path(
    payload: dict[str, Any],
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> DocumentOut:
    raw_path = str(payload.get("path") or "").strip()
    if not raw_path:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Не указан путь")
    path = await anyio.to_thread.run_sync(validate_global_import, raw_path)
    force_reindex = bool(payload.get("force_reindex"))
    ref = await _service().add_file(path, force_reindex=force_reindex)
    if ref is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Документ уже в базе (дедуп по содержимому). Для переиндексации укажите force_reindex.",
        )
    with atomic(db):
        document = _register(db, admin.id, ref, [], "path")
        audit(
            db,
            action="admin.documents.add",
            actor=admin,
            target_type="document",
            target_id=document.id,
            **_meta(request),
            filename=document.filename,
        )
    return document_from_row(document)


@router.patch("/{document_id}", response_model=DocumentOut)
def update_document(
    document_id: str,
    payload: DocumentPatch,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> DocumentOut:
    with atomic(db):
        document = docs_repo.update_document(
            db,
            document_id,
            title=payload.title,
            tags=payload.tags,
            category=DocumentCategory(payload.category) if payload.category else None,
        )
        audit(
            db,
            action="admin.documents.update",
            actor=admin,
            target_type="document",
            target_id=document_id,
            **_meta(request),
        )
    return document_from_row(document)


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(
    document_id: str,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> None:
    document = docs_repo.get_document(db, document_id)
    if document.session_id is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Это документ сессии, а не глобальной базы")
    if document.dockey:
        await _service().delete_document(dockey=document.dockey)
    with atomic(db):
        docs_repo.delete_document_row(db, document_id)
        audit(
            db,
            action="admin.documents.delete",
            actor=admin,
            target_type="document",
            target_id=document_id,
            **_meta(request),
            filename=document.filename,
        )
    # Файл глобальной базы убираем с диска, если документ удаляли (D12).
    if document.path:
        target = Path(document.path)
        if is_within(target, global_import_roots()):
            await anyio.to_thread.run_sync(lambda: target.unlink(missing_ok=True))


@router.delete("", response_model=DocumentBatchResultOut)
async def clear_all(
    request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)
) -> DocumentBatchResultOut:
    """Полная очистка глобальной базы (индекс + реестр + файлы)."""
    documents = docs_repo.list_documents(db, session_id=None)
    targets: list[Path] = []
    for document in documents:
        if document.path:
            target = Path(document.path)
            if is_within(target, global_import_roots()):
                targets.append(target)
    with atomic(db):
        for document in documents:
            docs_repo.delete_document_row(db, document.id)
    removed = len(documents)
    # При очистке базы файлы больше не нужны (D12).
    for target in targets:
        await anyio.to_thread.run_sync(_unlink_missing, target)
    await _service().clear_documents()
    audit(
        db,
        action="admin.documents.clear",
        actor=admin,
        target_type="collection",
        target_id="global",
        **_meta(request),
        removed=removed,
    )
    return DocumentBatchResultOut(total=removed)


# --------------------------------------------------------------------------- индекс
@router.post("/reindex")
async def reindex(request: Request, admin: User = Depends(require_admin)) -> dict[str, Any]:
    result = await _service().rebuild_index()
    audit_db = None
    try:
        from app.db.session import get_session_factory

        with get_session_factory()() as db:
            audit_db = audit(
                db,
                action="admin.documents.reindex",
                actor=admin,
                target_type="collection",
                target_id="global",
                **_meta(request),
                **result,
            )
    except Exception:  # аудит не должен ронять операцию
        log.exception("reindex: не удалось записать аудит")
    return {**result, "audited": audit_db is not None}


@router.post("/persist")
async def persist(request: Request, admin: User = Depends(require_admin)) -> dict[str, int]:
    saved = await _service().persist_state()
    return {"persisted": saved}


@router.get("/{document_id}", response_model=DocumentOut)
def get_document(document_id: str, db: Session = Depends(get_db)) -> DocumentOut:
    document = docs_repo.get_document(db, document_id)
    if document.session_id is not None:
        raise NotFoundError("Документ не найден в глобальной базе")
    return document_from_row(document)
