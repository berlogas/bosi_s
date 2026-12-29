"""SSE-канал задач: авторизация EventSource и порядок статических маршрутов.

EventSource не умеет задавать HTTP-заголовки, поэтому `/api/tasks/events`
принимает access-токен в query. Здесь же фиксируем регрессию, из-за которой
поток не открывался вообще: `GET /{task_id}` регистрировался раньше `/events`
и перехватывал его (404 «Задача не найдена») даже с валидным Bearer.
"""

from __future__ import annotations

import asyncio
import json

import pytest

# Импортируем модуль, а не имя: подмена атрибута модуля (monkeypatch) иначе
# не видна в уже импортированной ссылке — тесты читали бы настоящий поток.
from app.api import tasks as tasks_api
from app.services.tasks import Task, TaskRegistry, TaskStatus, event_manager
from tests.conftest import login_headers

SSE_URL = "/api/tasks/events"


@pytest.fixture(autouse=True)
def clean_subscribers():
    """Глобальный pub/sub и буфер replay не должны протекать между тестами."""
    yield
    event_manager._subscribers.clear()
    event_manager._history.clear()


@pytest.fixture
def finite_stream(monkeypatch):
    """Для HTTP-тестов авторизации поток должен завершиться сам.

    Бесконечный SSE нельзя прочитать через ASGITransport: транспорт
    буферизует тело до конца. Авторизацию и роутинг проверяем на конечной
    заглушке, а бесконечность — прямой проверкой генератора ниже.
    """

    # Сигнатура совпадает с вызовом эндпоинта: он передаёт ещё и last_seq.
    async def stream(user_id: str, last_seq: int | None = None):
        yield 'data: {"id": "t-sse"}\n\n'

    monkeypatch.setattr("app.api.tasks._task_event_stream", stream)


async def _read_stream(client, url: str, user_id: str, headers: dict[str, str] | None = None):
    """Прочитать конечный поток (см. `finite_stream`)."""
    response = await client.get(url, headers=headers or {}, timeout=10.0)
    return response, response.content


async def _collect_events(user_id: str, tasks: list[Task], count: int) -> list[str]:
    """Прямой проход по генератору: поток не должен закрыться на `finished`."""
    stream = tasks_api._task_event_stream(user_id)

    async def publish_when_subscribed() -> None:
        for _ in range(200):
            if await event_manager.get_queue(user_id) is not None:
                break
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.02)
        for task in tasks:
            await event_manager.publish(task)
            await asyncio.sleep(0.02)

    pump = asyncio.create_task(publish_when_subscribed())
    events: list[str] = []
    try:
        async for event in stream:
            # Кадр SSE — это "id: …\ndata: …\n\n": номер нужен для
            # Last-Event-ID, поэтому ищем "data: " внутри кадра, а не в начале.
            if "data: " not in event:
                continue
            events.append(event)
            if len(events) >= count:
                break
        return events
    finally:
        await stream.aclose()
        pump.cancel()


async def _login(client, username: str, password: str) -> tuple[str, str]:
    """(user_id, access_token) — подписке нужно знать id пользователя."""
    response = await client.post(
        "/api/auth/login", json={"username": username, "password": password}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    return body["user"]["id"], body["tokens"]["access_token"]


# ------------------------------------------------------------------ авторизация
async def test_sse_requires_token(client, researcher_user) -> None:
    response = await client.get(SSE_URL)
    assert response.status_code == 401
    assert response.json()["detail"] == "Требуется авторизация"


async def test_sse_rejects_garbage_query_token(client, researcher_user) -> None:
    response = await client.get(SSE_URL, params={"access_token": "не-токен"})
    assert response.status_code == 401


async def test_sse_accepts_query_token(client, researcher_user, finite_stream) -> None:
    """Главный сценарий: EventSource шлёт токен в query и получает поток."""
    user_id, token = await _login(client, "ivanov", "researcher-pass-123")

    response, body = await _read_stream(client, f"{SSE_URL}?access_token={token}", user_id)

    assert response.status_code == 200, body
    assert response.headers["content-type"].startswith("text/event-stream")
    assert b'data: {"id": "t-sse"' in body


async def test_sse_accepts_bearer_header(client, researcher_user, finite_stream) -> None:
    """Заголовок тоже работает: curl и серверные клиенты не сломаны."""
    user_id, _ = await _login(client, "ivanov", "researcher-pass-123")
    headers = await login_headers(client, "ivanov", "researcher-pass-123")

    response, body = await _read_stream(client, SSE_URL, user_id, headers=headers)

    assert response.status_code == 200, body
    assert b'data: {"id": "t-sse"' in body


async def test_sse_passes_last_event_id_to_stream(client, researcher_user, monkeypatch) -> None:
    """Переподключение с Last-Event-ID передаёт last_seq в генератор потока."""
    user_id, token = await _login(client, "ivanov", "researcher-pass-123")

    seen: list[int | None] = []

    async def finite_with_replay(stream_user_id: str, last_seq: int | None = None):
        seen.append(last_seq)
        yield 'data: {"id": "replayed"}\n\n'

    monkeypatch.setattr("app.api.tasks._task_event_stream", finite_with_replay)
    response, body = await _read_stream(
        client,
        f"{SSE_URL}?access_token={token}",
        user_id,
        headers={"Last-Event-ID": "1"},
    )

    assert response.status_code == 200, body
    assert seen == [1]


async def test_event_stream_replays_latest_buffered_snapshot(client, researcher_user):
    """Прямой проход по генератору: пропущенные события идут до live-потока.

    Регрессия: `_task_event_stream` звал `get_events_since`, которого у
    менеджера не было, — переподключение EventSource падало с AttributeError.
    """
    user_id, _ = await _login(client, "ivanov", "researcher-pass-123")
    task = Task(
        id="t-missed",
        kind="chat",
        title="пропущенная",
        status=TaskStatus.running,
        user_id=user_id,
        seq=7,
    )
    await event_manager.publish(task)
    task.status = TaskStatus.done
    task.progress = 100
    await event_manager.publish(task)
    other_user_task = Task(
        id="t-foreign", kind="chat", title="чужая", status=TaskStatus.done, user_id="other", seq=8
    )
    await event_manager.publish(other_user_task)

    missed = await event_manager.get_events_since(user_id, 0)
    assert [(t.id, t.status, t.progress) for t in missed] == [("t-missed", TaskStatus.done, 100)]
    assert await event_manager.get_events_since(user_id, 7) == []

    stream = tasks_api._task_event_stream(user_id, last_seq=6)
    try:
        frame = await stream.__anext__()
    finally:
        await stream.aclose()

    assert frame.startswith("id: 7\ndata: ")
    payload = json.loads(frame.split("data: ", 1)[1])
    assert payload["id"] == "t-missed"
    assert payload["status"] == "done"
    assert payload["progress"] == 100
    assert "t-foreign" not in frame


async def test_sse_does_not_stop_after_first_finished_task(client, researcher_user) -> None:
    """Регрессия: break после `finished` терял события второй задачи."""
    user_id, _ = await _login(client, "ivanov", "researcher-pass-123")

    def task(task_id: str, status: TaskStatus) -> Task:
        return Task(id=task_id, kind="chat", title=task_id, status=status, user_id=user_id)

    tasks = [
        task("t-first", TaskStatus.running),
        task("t-first", TaskStatus.done),
        task("t-second", TaskStatus.running),
        task("t-second", TaskStatus.done),
    ]

    events = await _collect_events(user_id, tasks, len(tasks))
    body = "\n".join(events).encode()
    assert body.count(b"data: ") == 4
    assert b'"id": "t-first"' in body
    assert b'"id": "t-second"' in body
    assert b'"status": "done"' in body
    # После завершения первой задачи поток продолжил отдавать вторую.
    assert body.index(b'"id": "t-second"') > body.index(b'"id": "t-first"')


async def test_registry_publishes_progress_events(client, researcher_user) -> None:
    """Регрессия: `publish` не вызывался из жизни задачи — SSE молчал.

    Раньше тесты зеленели, потому что события публиковались вручную; в
    приложении прогресс ехал только поллингом. Здесь задача идёт через
    настоящий `TaskRegistry.submit` и публикует сама через `set_stage`.
    """
    user_id, _ = await _login(client, "ivanov", "researcher-pass-123")

    async def body(task: Task) -> None:
        for progress in (10, 50, 100):
            task.set_stage(progress, f"шаг {progress}")
            await asyncio.sleep(0.02)

    registry = TaskRegistry()
    stream = tasks_api._task_event_stream(user_id)

    async def pump() -> None:
        # Ждём, пока генератор подпишется, и только потом запускаем задачу.
        for _ in range(200):
            if await event_manager.get_queue(user_id) is not None:
                break
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.02)
        registry.submit(body, kind="chat", title="прогресс", user_id=user_id)

    pump_task = asyncio.create_task(pump())
    events: list[str] = []
    try:
        async for event in stream:
            # Кадр SSE начинается с "id: " (номер для Last-Event-ID).
            if "data: " not in event:
                continue
            events.append(event)
            if '"progress": 50' in event:
                break
    finally:
        await stream.aclose()
        pump_task.cancel()

    # `json.dumps` экранирует кириллицу, поэтому разбираем, а не ищем строку.
    # Кадр начинается с "id: " (номер для Last-Event-ID), поэтому JSON лежит
    # после первой подстроки "data: ".
    payloads = [json.loads(event.split("data: ", 1)[1]) for event in events]
    assert any(p["progress"] == 50 for p in payloads)
    assert any(p["step"] == "шаг 50" for p in payloads)


async def test_query_token_works_only_for_sse(client, researcher_user) -> None:
    """Токен в query не ослабляет остальные маршруты — им нужен заголовок."""
    _, token = await _login(client, "ivanov", "researcher-pass-123")

    response = await client.get("/api/tasks", params={"access_token": token})

    assert response.status_code == 401


# ------------------------------------------------------------------- роутинг
async def test_health_route_not_shadowed_by_task_id(client, researcher_user) -> None:
    """`/health` тоже стоял после `/{task_id}` — вернулся из 404."""
    headers = await login_headers(client, "ivanov", "researcher-pass-123")

    response = await client.get("/api/tasks/health", headers=headers)

    assert response.status_code == 200
    assert "statuses" in response.json()
