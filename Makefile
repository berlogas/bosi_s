# boasi_s — команды разработки
PY ?= .venv/Scripts/python.exe
PYTHON ?= .venv/Scripts/python      # Linux/macOS
BACKEND := backend

.PHONY: help venv install test test-cov test-integration lint format check check-backend check-webapp audit audit-backend audit-webapp warm-embedding run migrate models up down logs backup backup-verify backup-config restore restore-list pull-models reindex reindex-all profile metrics health bootstrap reset-plan reset-data reset-users reset-all

help:
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-12s\033[0m %s\n", $$1, $$2}'

venv: ## создать venv на Python 3.11
	py -3.11 -m venv .venv

install: ## установить зависимости
	$(PY) -m pip install -r $(BACKEND)/requirements.txt

test: ## тесты backend (без сети)
	cd $(BACKEND) && ../$(PY) -m pytest -q

test-cov: ## тесты backend с покрытием (порог 80%, см. pyproject.toml)
	cd $(BACKEND) && ../$(PY) -m pytest -q --cov=app --cov-report=term-missing

test-integration: ## интеграционные тесты с живым Ollama (медленные, минуты)
	cd $(BACKEND) && ../$(PY) -m pytest -m integration -q

lint: ## статическая проверка (ruff check + format --check)
	$(PY) -m ruff check $(BACKEND)/app $(BACKEND)/tests $(BACKEND)/scripts
	$(PY) -m ruff format --check $(BACKEND)/app $(BACKEND)/tests $(BACKEND)/scripts

format: ## форматирование backend (ruff format)
	$(PY) -m ruff format $(BACKEND)/app $(BACKEND)/tests $(BACKEND)/scripts

check: ## полная проверка перед коммитом: backend и webapp (как в CI)
	$(MAKE) check-backend
	$(MAKE) check-webapp

check-backend: lint ## backend: ruff, mypy, тесты с покрытием (порог 80%)
	cd $(BACKEND) && ../$(PY) -m mypy app
	cd $(BACKEND) && ../$(PY) -m pytest -q --cov=app --cov-report=term-missing

check-webapp: ## webapp: codegen, ESLint, Prettier, tsc, Vitest, сборка
	cd webapp && npm run codegen:check
	cd webapp && npm run lint
	cd webapp && npm run format:check
	cd webapp && npm run typecheck
	cd webapp && npm test
	cd webapp && npm run build

audit: audit-backend audit-webapp ## аудит зависимостей backend и webapp

audit-backend: ## pip-audit по backend/requirements.lock (см. scripts/audit_deps.py)
	$(PY) $(BACKEND)/scripts/audit_deps.py

audit-webapp: ## npm audit по webapp
	cd webapp && npm audit

warm-embedding: ## заранее скачать модель эмбеддингов в HF_HOME (для оффлайн-запуска)
	$(PY) -c "import os; from app.config import get_settings; from sentence_transformers import SentenceTransformer; name=get_settings().embedding_model.removeprefix('st-'); print('качаю', name); SentenceTransformer(name); print('ok')"

run: ## запустить backend локально
	cd $(BACKEND) && ../$(PY) -m uvicorn app.main:app --reload --port 8000

migrate: ## применить миграции
	cd $(BACKEND) && ../$(PY) -m alembic upgrade head

migrate-autogen: ## создать миграцию: make migrate-autogen m="описание"
	cd $(BACKEND) && ../$(PY) -m alembic revision --autogenerate -m "$(m)"

models: ## скачать модели Ollama для локальной разработки
	ollama pull qwen2.5:3b
	ollama pull nomic-embed-text

# Список моделей берётся из .env (LLM_MODEL / EMBEDDING_MODEL) или из MODELS.
pull-models: ## предзагрузить модели Ollama в том (для оффлайн-работы контура)
	docker compose up -d ollama
	@./scripts/pull_models.sh

reindex: ## переиндексация глобальной базы
	curl -fsS -X POST http://127.0.0.1:8000/api/admin/documents/reindex 	  -H "Authorization: Bearer $$ADMIN_TOKEN" || echo "нужен ADMIN_TOKEN"
	@echo "см. docs/OPERATIONS.md"

reindex-all: ## переиндексация всех коллекций (global + сессии), нужно после смены EMBEDDING_MODEL
	cd $(BACKEND) && ../$(PY) scripts/reindex.py

profile: ## разложить время ответа по этапам: make profile Q="вопрос" SESSION_ID=...
	cd $(BACKEND) && ../$(PY) scripts/profile_answer.py "$(Q)" --repeat $(or $(REPEAT),3) $(if $(SESSION_ID),--session-id $(SESSION_ID),)

metrics: ## показать метрики платформы
	@curl -fsS http://127.0.0.1:8000/api/metrics.json || echo "backend не запущен"

health: ## проверка состояния стека
	@curl -fsS http://127.0.0.1:8000/api/health || echo "backend не запущен"

up: ## поднять весь стек в Docker
	docker compose up -d --build
	@echo "API: http://127.0.0.1:8000/api/health"

down: ## остановить стек
	docker compose down

logs: ## логи сервисов
	docker compose logs -f --tail=100

backup: ## бэкап данных (БД + файлы + манифест): локальный data/ или том boasi_data
	./scripts/backup.sh

backup-config: ## ещё и .env с SECRET_KEY (отдельным файлом): CONFIG_BACKUP=1 make backup
	CONFIG_BACKUP=1 ./scripts/backup.sh

backup-verify: ## проверить архив без последствий (боевые данные не трогают): make backup-verify ARCHIVE=backups/xxx.tar.gz
	./scripts/verify_backup.sh "$(ARCHIVE)"

# режимы склиптов определяются сами (локальный каталог data/ или том докера);
# принудительно: make restore ARCHIVE=... RESTORE_ARGS=--force --target /tmp/proba
#
restore: ## восстановление из архива (платформа должна быть остановлена): make restore ARCHIVE=backups/xxx.tar.gz
	./scripts/restore.sh "$(ARCHIVE)" $(RESTORE_ARGS)

restore-list: ## состав архива и манифест, ничего не распаковывая: make restore-list ARCHIVE=backups/xxx.tar.gz
	./scripts/restore.sh "$(ARCHIVE)" --list

# --- Фаза 3 ---
.PHONY: create-admin
create-admin:
	cd backend && $(PYTHON) scripts/create_admin.py

# --- установка и сброс состояния ---
bootstrap: ## первичная установка на новом сервере (.env, ключ, модели, стек, админ)
	./scripts/bootstrap.sh

reset-plan: ## показать план сброса данных (ничего не удаляет)
	./scripts/reset_state.sh

reset-data: ## сбросить контент (сессии, документы, проекты), оставив пользователей
	./scripts/reset_state.sh --scope data --yes --confirm 'СБРОС ДАННЫХ'

reset-users: ## сбросить контент и все входы (refresh-токены), оставив пользователей
	./scripts/reset_state.sh --scope users --yes --confirm 'СБРОС СЕССИЙ'

reset-all: ## полностью пустая платформа (нет ни пользователей, ни контента)
	./scripts/reset_state.sh --scope all --yes --confirm 'ПОЛНЫЙ СБРОС'
