# webapp — интерфейс boasi_s на React (TypeScript)

SPA-интерфейс boasi_s на React (TypeScript). Заменил Streamlit-клиент,
`frontend/` удалён. Бэкенд не менялся: та же шина `/api/*`, контракт типов
генерируется из `openapi/spec.json` командой `npm run codegen`.

## Структура

```
src/
  api/          # fetch-клиент (refresh-очередь, ApiError) + schema.ts (codegen)
  app/          # общие провайдеры (Mantine, React Query, роутер)
  components/   # переиспользуемые: TaskPanel, AnswerView, MarkdownText, …
  features/     # auth/ layout/ dashboard/ chat/ sessions/ documents/
                # projects/ admin/ — по фичам
  routes.tsx    # маршруты; страницы сидят под AppLayout
  test/         # Vitest setup (jsdom-полифилы) и общие фикстуры
e2e/            # Playwright-приёмка (моки сети, бэкенд не нужен)
openapi/        # снимок спецификации бэкенда (генерируется, не править руками)
```

## Команды

Нужен Node.js `^22.12.0 || ^24.0.0 || >=26.0.0` (в CI и Docker — Node 24):
требование Vitest 5 и Vite 8, на Node 20 установка ругается `EBADENGINE`.

```bash
npm ci            # установка
npm run dev       # dev-сервер (проксирует /api → http://localhost:8000)
npm run lint      # ESLint
npm run typecheck # tsc --strict (strict + noUncheckedIndexedAccess)
npm test          # Vitest (RTL-тесты, jsdom)
npm run test:e2e   # Playwright (нужен `npx playwright install chromium`)
npm run build     # production-сборка в dist/
npm run format    # Prettier

npm run codegen       # перегенерировать src/api/schema.ts из openapi/spec.json
npm run codegen:check # CI: убедиться, что типы не устарели
```

Обновление снимка спецификации после правок бэкенда:

```bash
curl -s http://localhost:8000/api/openapi.json > openapi/spec.json
npm run codegen
```

## Как это работает

- **Dev**: Vite отдаёт код и проксирует `/api` на бэкенд — CORS не нужен.
  **Prod**: FastAPI монтирует `webapp/dist` (по плану, фаза 5) — один порт.
- **Токены**: access в памяти, refresh в `localStorage` — сессия переживает
  F5. При 401 — один общий refresh (параллельные запросы ждут очередь),
  повтор, при провале — выход на экран входа.
- **Ошибки**: любой сбой API → `ApiError` с русским текстом, `meta`
  (лимиты) доезжает до UI.

## Тесты

- `src/api/client.test.ts` — refresh-очередь, ротация токенов, разбор
  ошибок (паритет `_explain` из Streamlit-клиента), сетевые сбои;
- `src/features/auth/loginPage.test.tsx` — вход: ошибки формы, успех →
  пустой дашборд;
- `src/features/dashboard/dashboard.test.tsx` — приёмка Фазы 1:
  список/группы сессий с TTL, создание, архив в два шага с модалкой,
  активные задачи (поллинг, отмена), быстрый чат (ответ, источники,
  ошибки);
- `src/features/chat/chat.test.tsx` — чат сессии (Фазы 2): история
  пузырями, удаление пары, фоновая задача (панель → done/error), F5-
  восстановление, очистка в два шага, read-only архива;
- `src/components/answerView.test.tsx` — ответ: клик по цитате `[n]`
  подсвечивает источник, санитизация markdown, References, предупреждения
  grounding;
- `e2e/phase1.spec.ts` — приёмка в настоящем браузере: вход → создать
  сессию → заархивировать с подтверждением. API мокается на уровне
  сети (`page.route`), поэтому e2e не требует бэкенда — работает в CI.
- `e2e/phase2.spec.ts` — чат: долгий вопрос → панель этапов → отмена,
  предупреждения grounding, References + клик по цитате, восстановление
  поллинга после F5;
- `src/features/documents/documents.test.tsx` — документы (Фаза 3):
  добавление по пути (теги/категория, успех и ошибка), dropzone с
  валидацией типов и лимита файлов, прогресс отправки (XHR
  onprogress), панель индексации, пустой список,
  read-only архива;
- `src/features/projects/projects.test.tsx` — проект-редактор (Фаза 3):
  создание, прогресс и статус, черновик раздела в sessionStorage →
  PUT-сохранение, генерация с ⚠ warnings и References, привязка/
  отвязка документов, разбор черновика, read-only архива;
- `e2e/phase3.spec.ts` — документы и проекты в браузере: загрузка
  файла → панель прогресса индексации, добавление по пути, создание
  проекта → правка раздела → сохранение, привязка документа и отвязка;
- `e2e/main-path.spec.ts` — основной путь и ключевые сценарии проектов:
  загрузка документа → вопрос в чате → создание проекта → генерация
  раздела → сохранение → экспорт Word; история версий (дерево → diff →
  откат); переключение проектов и мобильная ширина 390px с бургер-меню;
- `src/features/sessions/notes.test.tsx` — заметки и точка возврата:
  PUT state (resume_note + снапшот), ошибка сохранения, read-only;
- `src/features/admin/admin.test.tsx` — админка (Фаза 4): guard роли,
  создание пользователя (валидация пароля ≥ 8), смена роли → PATCH,
  глобальная база (путь, массовая индексация с парсингом путей,
  переиндексация), задачи, таблицы сессий и аудита с сортировкой;
- `e2e/phase4.spec.ts` — админка в браузере: guard «Раздел доступен
  только администратору.», валидация + создание пользователя, путь и
  массовая индексация, вкладки Задачи/Сессии/Аудит.

Чтобы гонять e2e против живого API — уберите моки из спеки: Vite
проксирует `/api` на `localhost:8000`.

Полная проверка из корня репозитория: `make check` (backend и webapp; E2E и
аудит зависимостей запускаются отдельно).

CI: `.github/workflows/webapp.yml` (audit → codegen:check → lint → format →
typecheck → test → e2e → build).
