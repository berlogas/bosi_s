# boasi_s

Локальная научная RAG-платформа на **PaperQA2** + **Ollama** + **FastAPI** +
**React** (webapp/). Работает офлайн, данные не покидают машину.

Исследователь загружает документы (литература, CSV с данными, черновики),
получает ответы со ссылками на источники, готовит статью по плану разделов
и выгружает её в Word.

> Ответ занимает минуты — это следствие CPU-инференса, а не дефект.
> Скорость сознательно не оптимизируется, качество тоже: dev-модель слабая,
> в бою меняется одно значение в `.env`.

## Быстрый старт

```bash
cp .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(48))"   # в SECRET_KEY
./scripts/start.sh                                            # или ./scripts/start.sh docker
```

Полная первичная установка на новом сервере (`.env`, ключ, модели, стек,
первый администратор) — одной командой `make bootstrap`. Смотрите
`make reset-plan` (сброс данных), `make reset-data`, `make reset-all`.

UI: <http://127.0.0.1:5173> (React) · API: <http://127.0.0.1:8000/api/docs>

## Документация

Вся документация — в каталоге [`docs/`](docs/).

| Файл | Содержание |
|---|---|
| [`docs/LAUNCH.md`](docs/LAUNCH.md) | Быстрый запуск |
| [`docs/USER_GUIDE.md`](docs/USER_GUIDE.md) | Руководство исследователя |
| [`docs/ADMIN_GUIDE.md`](docs/ADMIN_GUIDE.md) | Руководство администратора |
| [`docs/API_REFERENCE.md`](docs/API_REFERENCE.md) | HTTP API |
| [`docs/OPERATIONS.md`](docs/OPERATIONS.md) | Эксплуатация, бэкапы, миграции |
| [`docs/DEPLOY.md`](docs/DEPLOY.md) | Развёртывание в Docker |

Документация должна описывать фактическое поведение кода.

## Что внутри

* **Сессии** со сроком жизни 90 дней, автосохранением состояния и
  «точкой возврата».
* **RAG fusion**: пересечение базы и документов сессии с приоритетным
  ранжированием и разметкой источников 📚 / 📁.
* **Проекты статей**: план разделов, генерация с обязательными ссылками,
  сверка собственных данных, версии с diff.
* **Экспорт** в Word, Markdown, ZIP с библиографией и источниками; ссылки
  в тексте и список литературы приводятся к сквозной нумерации.
* **Фоновые задачи** с прогрессом и отменой.

## Разработка

Создать окружение один раз:

```bash
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r backend/requirements.lock   # Windows
# или: .venv/bin/python -m pip install -r backend/requirements.lock   # Linux/macOS
```

Полная проверка перед коммитом (backend: ruff, mypy, pytest с покрытием ≥80%;
webapp: codegen, ESLint, Prettier, tsc, Vitest, сборка):

```bash
make check
```

Отдельно: `make audit` (pip-audit и npm audit) и E2E в браузере —
`cd webapp && npm run test:e2e`.

Опционально быстрые хуки перед коммитом (ruff и prettier для изменённых
файлов; mypy, тесты и сборку не заменяют):

```bash
pip install pre-commit
pre-commit install
```

Подробнее о запуске — [docs/LAUNCH.md](docs/LAUNCH.md).

Тесты не ходят в сеть: LLM подменяется заглушкой, эмбеддинги локальные.

## Бэкап и восстановление

```bash
make backup
make backup-verify ARCHIVE=backups/xxx.tar.gz
make restore ARCHIVE=backups/xxx.tar.gz
```

На Windows `make` нет в стандартной постановке: используйте `scripts\boasi.bat <команда>` —
тот же набор (включая `backup`, `restore`, `reset-*`, `up`, `down`, `health`).

## Команды разработки

- `make help` — список всех целей.
- `make bootstrap` — первичная установка.
- `make up` / `make down` — стек Docker.
- `make create-admin` — первый администратор.
- `make reset-*` — сброс состояний.
- `make migrate` — миграции Alembic.
- `make pull-models` — модели Ollama.
- `make reindex` / `make reindex-all` — переиндексация.
- `make metrics` / `make health` / `make profile` — наблюдаемость и профилирование.
