/**
 * E2E основного пользовательского пути и ключевых сценариев проектов.
 *
 * Сценарии:
 * 1. Загрузка документа → вопрос в чате → создание проекта → генерация
 *    раздела → ручное сохранение → экспорт Word.
 * 2. История версий: дерево, семантический diff, откат к выбранной версии.
 * 3. Переключение проектов и мобильный вид (390×844) с сохранением выбора
 *    в localStorage.
 *
 * Сеть замокана целиком через `page.route` — бэкенд и Ollama не нужны.
 */

import { expect as baseExpect, test, type Page, type Request } from '@playwright/test'

// Основной путь длинный: вход + загрузка + чат + генерация + экспорт.
// На CI Vite собирает ленивые чанки медленнее, поэтому запас по времени больше.
const expect = baseExpect.configure({ timeout: 15_000 })
test.describe.configure({ timeout: 90_000 })

const HEALTH = {
  status: 'ok',
  llm_model: 'test-model',
  embedding_model: 'test-embed',
  ollama: { reachable: false, models: [], reason: 'mock' },
  build: { build: 'e2e', commit: null, built_at: null, ui: null },
}

const USER = {
  id: 'u-1',
  username: 'ivanov',
  full_name: 'Иванов',
  role: 'admin',
  is_active: true,
}

const TOKENS = {
  access_token: 'e2e-access',
  refresh_token: 'e2e-refresh',
  expires_in: 900,
  refresh_expires_in: 86400,
}

const SESSION = {
  id: 's-1',
  user_id: 'u-1',
  owner_username: 'ivanov',
  owner_full_name: null,
  title: 'Сессия основного пути',
  status: 'active',
  created_at: '2026-10-01T00:00:00+00:00',
  expires_at: '2026-12-30T00:00:00+00:00',
}

const DETAIL = {
  ...SESSION,
  writable: true,
  days_left: 84,
  usage: { sources: 0, messages: 0, downloads: 0, export_count: 0, minutes_used: 0 },
  summary: {
    title: '',
    sources: 0,
    documents: 1,
    documents_limit: 50,
    storage_bytes: 1024,
    storage_limit_bytes: 524288000,
    projects: 1,
    projects_limit: 10,
    messages: 0,
    links: 0,
    read_only: false,
  },
  settings: { k: 10, category: 'all', scope: 'best', no_cache: false },
  upstream: [],
  questions: [],
  history: [],
  recent_sources: [],
  recent_documents: [],
}

const JOURNAL_STYLES = [
  {
    key: 'multidisciplinary_breakthrough',
    title: 'Мультидисциплинарный прорыв',
    summary: 'Nature, Science, Cell, PNAS: широкая аудитория.',
    journals: ['Nature', 'Science'],
    description: 'Читатель: междисциплинарные учёные.',
    description_lines: ['Читатель: междисциплинарные учёные.'],
    highlights: ['TARGET AUDIENCE: Multidisciplinary scientists.'],
    templates: [{ label: 'Обзор', sections: ['Introduction', 'Results'] }],
  },
]

const DOC = {
  id: 'd-1',
  dockey: 'abcd1234efgh',
  docname: 'otchet',
  title: 'Отчёт 2025',
  category: 'temp_literature',
  status: 'ready',
  size_bytes: 2048,
  chunk_count: 7,
  tags: ['смок'],
}

const NEW_DOC = {
  ...DOC,
  id: 'd-2',
  dockey: 'newdoc123456',
  docname: 'biomass',
  title: 'Биомасса Баренцева моря',
}

const SOURCE = {
  index: 1,
  marker: '📁',
  source_scope: 'session',
  dockey: NEW_DOC.dockey,
  title: NEW_DOC.title,
  category: NEW_DOC.category,
  score: 0.91,
}

const ANSWER = 'Биомассу измеряют методами гидробиологии [1].'

const ANSWER_MESSAGE = {
  id: 'm-answer',
  session_id: 's-1',
  role: 'assistant',
  content: ANSWER,
  sources: [SOURCE],
  checks: {},
  created_at: '2026-10-01T00:01:00+00:00',
}

const QUESTION_MESSAGE = {
  id: 'm-question',
  session_id: 's-1',
  role: 'user',
  content: 'Какими методами измеряют биомассу?',
  created_at: '2026-10-01T00:00:00+00:00',
}

const DONE_CHAT_TASK = {
  id: 't-answer',
  kind: 'chat',
  title: 'Вопрос: Какими методами измеряют биомассу?',
  status: 'done',
  progress: 100,
  step: 'готово',
  error: null,
  cancel_requested: false,
  session_id: 's-1',
  project_id: null,
  created_at: '2026-10-01T00:00:00+00:00',
  started_at: '2026-10-01T00:00:00+00:00',
  finished_at: '2026-10-01T00:01:00+00:00',
  seconds: 60,
  stage_seconds: null,
  result: { answer: ANSWER },
}

const VERSION_1 = {
  id: 'v-1',
  section_plan_id: 'plan-1',
  project_id: 'p-1',
  session_id: 's-1',
  content_md: '## Введение\n\nПервоначальный текст о приливах [1].',
  language: 'ru',
  source_language: null,
  word_count: 6,
  citation_map: [
    {
      index: 1,
      marker: '[1]',
      source_scope: 'session',
      dockey: 'abc123',
      docname: 'Smith 2019',
    },
  ],
  generation_params: {},
  seconds: 12,
  cost_usd: null,
  token_counts: { prompt_tokens: 100, completion_tokens: 50 },
  quality_report: { citations_ok: true, warnings: [] },
  status: 'draft',
  parent_version_id: null,
  created_by: 'u-1',
  created_at: '2026-10-01T00:00:00+00:00',
  updated_at: '2026-10-01T00:00:00+00:00',
}

const VERSION_2 = {
  ...VERSION_1,
  id: 'v-2',
  content_md: '## Введение\n\nОбновлённый текст о приливах и биомассе [1].',
  word_count: 8,
  status: 'review',
  created_at: '2026-10-02T00:00:00+00:00',
  updated_at: '2026-10-02T00:00:00+00:00',
}

const GENERATED_TEXT = '## Введение\n\nСгенерированный раздел про биомассу [1].'
const SAVED_TEXT =
  '## Введение\n\nСгенерированный раздел про биомассу [1].\n\nУточнено вручную.'

const PROJECT_1 = {
  id: 'p-1',
  session_id: 's-1',
  title: 'Статья о приливах',
  target_journal: 'ICES',
  status: 'planning',
  sections: [],
  order: 0,
  created_at: '2026-10-01T00:00:00+00:00',
  updated_at: '2026-10-02T00:00:00+00:00',
}

const PROJECT_2 = {
  ...PROJECT_1,
  id: 'p-2',
  title: 'Статья о биомассе',
  order: 1,
  updated_at: '2026-10-01T00:00:00+00:00',
}

const PROJECT_NEW = {
  ...PROJECT_1,
  id: 'p-new',
  title: 'Новая статья о биомассе',
  sections: [],
}

const PLAN_1 = {
  id: 'plan-1',
  project_id: 'p-1',
  name: 'Introduction',
  kind: 'standard',
  order: 1,
  required: true,
  word_target: 600,
  word_min: 300,
  word_max: 2400,
  notes: '',
  language: 'ru',
  depends_on: [],
  status: 'review',
  current_version_id: VERSION_2.id,
  current_version: VERSION_2,
  created_at: '2026-10-01T00:00:00+00:00',
  updated_at: '2026-10-02T00:00:00+00:00',
}

const PLAN_2 = {
  ...PLAN_1,
  id: 'plan-2',
  project_id: 'p-2',
  name: 'Methods',
  status: 'pending',
  current_version_id: null,
  current_version: null,
  updated_at: '2026-10-01T00:00:00+00:00',
}

const MANUSCRIPT = {
  project_id: 'p-1',
  language: 'ru',
  full_text: VERSION_2.content_md,
  stats: { sections_count: 1, total_words: 8, sources_count: 1, language: 'ru' },
  sections: [{ id: 'plan-1', name: 'Introduction', word_count: 8 }],
  bibliography: [
    { index: 1, title: 'Smith 2019', dockey: 'abc123', citation: 'Smith, 2019' },
  ],
  warnings: [],
}

const DIFF = {
  from_version_id: 'v-1',
  to_version_id: 'v-2',
  added_claims: [{ index: 1, text: 'Утверждение про биомассу', citations: [1] }],
  removed_claims: [],
  modified_claims: [],
  citation_changes: { added: [1], removed: [] },
  terminology_changes: {},
  word_count_delta: 2,
  summary: 'Добавлено 1 утверждение',
}

function planFor(
  projectId: string,
  planId: string,
  currentVersion: typeof VERSION_1 | null,
  overrides: Record<string, unknown> = {},
) {
  return {
    id: planId,
    project_id: projectId,
    name: 'Introduction',
    kind: 'standard',
    order: 1,
    required: true,
    word_target: 600,
    word_min: 300,
    word_max: 2400,
    notes: '',
    language: 'ru',
    depends_on: [],
    status: currentVersion ? 'review' : 'pending',
    current_version_id: currentVersion?.id ?? null,
    current_version: currentVersion,
    created_at: '2026-10-01T00:00:00+00:00',
    updated_at: '2026-10-01T00:00:00+00:00',
    ...overrides,
  }
}

function progressFor(projectId: string, done: boolean) {
  return {
    project_id: projectId,
    status: done ? 'reviewing' : 'planning',
    sections: 1,
    written: done ? 1 : 0,
    words: done ? 8 : 0,
    percent: done ? 100 : 0,
  }
}

type Body = unknown | ((url: URL, req: Request) => unknown)

type Route = {
  status?: number
  body?: Body
  file?: { bytes: Buffer; filename: string; contentType: string }
}

type LoggedRequest = {
  method: string
  pathname: string
  search: string
  body: string
}

async function mockApi(
  page: Page,
  overrides: Record<string, Route> = {},
): Promise<{ requests: LoggedRequest[] }> {
  const requests: LoggedRequest[] = []

  const routes: Record<string, Route> = {
    'GET /api/health': { body: HEALTH },
    'GET /api/auth/me': { status: 401, body: { detail: 'Not authenticated' } },
    'POST /api/auth/refresh': { body: TOKENS },
    'POST /api/auth/login': { body: { user: USER, tokens: TOKENS } },
    'GET /api/sessions': { body: [SESSION] },
    'GET /api/sessions/s-1': { body: DETAIL },
    'GET /api/tasks': { body: { tasks: [], active: 0 } },
    'GET /api/chat/messages': { body: { messages: [], total: 0, offset: 0 } },
    'GET /api/chat/quick-history': { body: [] },
    'GET /api/documents': { body: [] },
    'GET /api/documents/stats': {
      body: { total: 0, storage_bytes: 0, by_category: {} },
    },
    'GET /api/journal-styles': { body: JOURNAL_STYLES },
    'GET /api/sessions/s-1/documents': { body: [DOC] },
    'GET /api/sessions/s-1/projects': { body: [PROJECT_1] },
    'GET /api/sessions/s-1/projects/p-1/section-plans': { body: [PLAN_1] },
    'GET /api/sessions/s-1/projects/p-1/section-versions': { body: [VERSION_2] },
    'GET /api/sessions/s-1/projects/p-1/section-plans/plan-1/history': {
      body: {
        section_plan_id: 'plan-1',
        section_name: 'Introduction',
        roots: [{ version: VERSION_2, children: [] }],
        all_versions: [VERSION_2],
      },
    },
    'GET /api/sessions/s-1/projects/p-1/documents': { body: [] },
    'GET /api/sessions/s-1/projects/p-1/progress': {
      body: progressFor('p-1', true),
    },
    'GET /api/sessions/s-1/projects/p-1/glossary': { body: [] },
    'GET /api/sessions/s-1/projects/p-1/manuscript': { body: MANUSCRIPT },
    'GET /api/sessions/s-1/projects/p-1/terminology-check': {
      body: {
        project_id: 'p-1',
        glossary_terms: {},
        section_terminology: [],
        consistent: true,
      },
    },
    'GET /api/sessions/s-1/projects/p-1/section-versions/diff': { body: DIFF },
    ...overrides,
  }

  await page.route(
    (url) => url.pathname === '/api' || url.pathname.startsWith('/api/'),
    async (route) => {
      const req = route.request()
      const url = new URL(req.url())
      const key = `${req.method()} ${url.pathname}`
      requests.push({
        method: req.method(),
        pathname: url.pathname,
        search: url.search,
        body: req.postData() ?? '',
      })

      let handler = routes[key]
      if (key === 'GET /api/auth/me' && req.headers()['authorization']) {
        handler = { body: USER }
      }
      if (!handler) {
        await route.fulfill({
          status: 404,
          contentType: 'application/json',
          body: JSON.stringify({ detail: `Неизвестный e2e-запрос: ${key}` }),
        })
        return
      }

      if (handler.file) {
        const file = handler.file
        await route.fulfill({
          status: handler.status ?? 200,
          headers: {
            'Content-Type': file.contentType,
            'Content-Disposition':
              `attachment; filename="article.docx"; ` +
              `filename*=UTF-8''${encodeURIComponent(file.filename)}`,
          },
          body: file.bytes,
        })
        return
      }

      const raw =
        typeof handler.body === 'function'
          ? (handler.body as (u: URL, r: Request) => unknown)(url, req)
          : handler.body
      await route.fulfill({
        status: handler.status ?? 200,
        contentType: 'application/json',
        body: JSON.stringify(raw ?? null),
      })
    },
  )

  return { requests }
}

async function login(page: Page): Promise<void> {
  await page.goto('/login')
  await page.getByLabel('Логин').fill('ivanov')
  await page.getByLabel('Пароль').fill('e2e-pass-123')
  await page.getByRole('button', { name: 'Войти' }).click()
  await expect(page).toHaveURL(/\/$/, { timeout: 30_000 })
}

test('основной путь: загрузка документа → вопрос → генерация раздела → сохранение → экспорт Word', async ({
  page,
}) => {
  let uploaded = false
  let asked = false
  let projectCreated = false
  let generated = false
  let saved = false

  const generatedVersion = {
    ...VERSION_2,
    id: 'v-gen',
    project_id: 'p-new',
    section_plan_id: 'plan-new',
    content_md: GENERATED_TEXT,
    status: 'draft',
  }

  const savedVersion = {
    ...generatedVersion,
    id: 'v-saved',
    content_md: SAVED_TEXT,
    word_count: 11,
    status: 'review',
  }

  const { requests } = await mockApi(page, {
    'GET /api/sessions/s-1/documents': {
      body: () => (uploaded ? [DOC, NEW_DOC] : [DOC]),
    },
    'POST /api/sessions/s-1/documents/upload-async': {
      body: () => {
        uploaded = true
        return { task_id: 't-idx', total: 1 }
      },
    },
    'GET /api/tasks': {
      body: () =>
        uploaded
          ? {
              tasks: [
                {
                  id: 't-idx',
                  kind: 'indexing',
                  title: 'Индексация: Биомасса Баренцева моря',
                  status: 'done',
                  progress: 100,
                  step: 'готово',
                  error: null,
                  cancel_requested: false,
                  session_id: 's-1',
                  project_id: null,
                  created_at: '2026-10-01T00:00:00+00:00',
                  started_at: '2026-10-01T00:00:01+00:00',
                  finished_at: '2026-10-01T00:00:08+00:00',
                  seconds: 8,
                  stage_seconds: null,
                  result: { added: [NEW_DOC], duplicates: [], failed: [], total: 1 },
                },
              ],
              active: 0,
            }
          : { tasks: [], active: 0 },
    },
    'POST /api/chat/query-async': {
      body: () => {
        asked = true
        return { task_id: 't-answer' }
      },
    },
    'GET /api/tasks/t-answer': { body: DONE_CHAT_TASK },
    'GET /api/chat/messages': {
      body: () =>
        asked
          ? {
              messages: [ANSWER_MESSAGE, QUESTION_MESSAGE],
              total: 2,
              offset: 0,
            }
          : { messages: [], total: 0, offset: 0 },
    },
    'GET /api/sessions/s-1/projects': {
      body: () => (projectCreated ? [PROJECT_NEW] : []),
    },
    'POST /api/sessions/s-1/projects': {
      body: () => {
        projectCreated = true
        return PROJECT_NEW
      },
    },
    'GET /api/sessions/s-1/projects/p-new/section-plans': {
      body: () => {
        const version = saved ? savedVersion : generated ? generatedVersion : null
        return [planFor('p-new', 'plan-new', version)]
      },
    },
    'GET /api/sessions/s-1/projects/p-new/section-versions': {
      body: () => {
        if (saved) return [savedVersion, generatedVersion]
        if (generated) return [generatedVersion]
        return []
      },
    },
    'GET /api/sessions/s-1/projects/p-new/section-plans/plan-new/history': {
      body: () => {
        const version = saved ? savedVersion : generated ? generatedVersion : null
        return {
          section_plan_id: 'plan-new',
          section_name: 'Introduction',
          roots: version ? [{ version, children: [] }] : [],
          all_versions: version ? [version] : [],
        }
      },
    },
    'GET /api/sessions/s-1/projects/p-new/documents': { body: [] },
    'GET /api/sessions/s-1/projects/p-new/progress': {
      body: () => progressFor('p-new', generated),
    },
    'GET /api/sessions/s-1/projects/p-new/glossary': { body: [] },
    'GET /api/sessions/s-1/projects/p-new/manuscript': {
      body: () => ({
        ...MANUSCRIPT,
        project_id: 'p-new',
        full_text: saved ? SAVED_TEXT : generated ? GENERATED_TEXT : '',
        sections: [{ id: 'plan-new', name: 'Introduction', word_count: 8 }],
      }),
    },
    'GET /api/sessions/s-1/projects/p-new/terminology-check': {
      body: {
        project_id: 'p-new',
        glossary_terms: {},
        section_terminology: [],
        consistent: true,
      },
    },
    'POST /api/sessions/s-1/projects/p-new/generate-v2': {
      body: () => {
        generated = true
        return generatedVersion
      },
    },
    'PUT /api/sessions/s-1/projects/p-new/section-plans/plan-new/content': {
      body: () => {
        saved = true
        return savedVersion
      },
    },
    'GET /api/sessions/s-1/projects/p-new/export': {
      file: {
        bytes: Buffer.from('PK\u0003\u0004 e2e docx'),
        filename: 'Новая статья о биомассе.docx',
        contentType:
          'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
      },
    },
  })

  await login(page)

  // 1. Загрузка документа в сессию.
  await page.goto('/s/s-1/documents')
  await expect(page.getByText('Временная литература (1)')).toBeVisible()
  await page.getByTestId('doc-file-input').setInputFiles({
    name: 'biomass.txt',
    mimeType: 'text/plain',
    buffer: Buffer.from('Биомасса определяется по хлорофиллу.'),
  })
  await page.getByRole('button', { name: 'Загрузить файлы' }).click()
  await expect(page.getByText('Проиндексировано: 1')).toBeVisible({
    timeout: 15_000,
  })

  // 2. Вопрос по загруженному документу в чате.
  await page.goto('/s/s-1/chat')
  await page.getByLabel('Ваш вопрос').fill('Какими методами измеряют биомассу?')
  await page.getByRole('button', { name: '➤' }).click()
  await expect(page.getByText(ANSWER)).toBeVisible({ timeout: 15_000 })
  await expect(page.getByText(/Биомасса Баренцева моря/).first()).toBeVisible()

  // 3. Создание проекта и генерация раздела.
  await page.goto('/s/s-1/projects')
  await expect(page.getByText('Проектов пока нет')).toBeVisible()
  await page.getByLabel('Название').fill(PROJECT_NEW.title)
  await page.getByRole('combobox', { name: 'Стиль журнала' }).click()
  await page.getByRole('option', { name: /Мультидисциплинарный прорыв/ }).click()
  await page.getByRole('button', { name: 'Создать', exact: true }).click()
  await expect(page.getByText(PROJECT_NEW.title).first()).toBeVisible({
    timeout: 30_000,
  })

  await page.getByRole('combobox', { name: 'Раздел' }).click()
  await page.getByRole('option', { name: 'Introduction' }).click()
  await page.getByLabel('Вопрос или тема').fill('Методы оценки биомассы')
  await page.getByRole('button', { name: 'Запустить' }).click()

  await expect(page.getByText('Результат генерации')).toBeVisible({
    timeout: 15_000,
  })
  await expect(
    page
      .getByRole('tabpanel', { name: 'Генерация' })
      .getByText(/Сгенерированный раздел про биомассу/),
  ).toBeVisible()
  const generateCall = requests.find((r) => r.pathname.endsWith('/generate-v2'))
  expect(generateCall?.method).toBe('POST')
  expect(JSON.parse(generateCall?.body ?? '{}')).toMatchObject({
    section: 'Introduction',
    question: 'Методы оценки биомассы',
  })

  // 4. Ручная правка и сохранение раздела.
  const editor = page.locator('.cm-content').first()
  await editor.click()
  await page.keyboard.press('Control+End')
  await page.keyboard.type('\n\nУточнено вручную.')
  await page.getByRole('button', { name: 'Сохранить' }).click()
  await expect
    .poll(
      () =>
        requests.filter(
          (r) => r.method === 'PUT' && r.pathname.endsWith('/plan-new/content'),
        ).length,
    )
    .toBe(1)

  // 5. Экспорт статьи в Word.
  await page.getByRole('button', { name: 'Экспорт' }).click()
  const downloadPromise = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Выгрузить' }).click()
  const download = await downloadPromise
  expect(download.suggestedFilename()).toBe('Новая статья о биомассе.docx')
  await expect(
    page.getByText('Файл скачан: Новая статья о биомассе.docx'),
  ).toBeVisible()
  expect(requests.some((r) => r.pathname.endsWith('/p-new/export'))).toBe(true)
})

test('история версий: diff двух версий и откат к выбранной', async ({ page }) => {
  const { requests } = await mockApi(page, {
    'GET /api/sessions/s-1/projects/p-1/section-plans/plan-1/history': {
      body: {
        section_plan_id: 'plan-1',
        section_name: 'Introduction',
        roots: [
          {
            version: VERSION_2,
            children: [{ version: VERSION_1, children: [] }],
          },
        ],
        all_versions: [VERSION_1, VERSION_2],
      },
    },
    'POST /api/sessions/s-1/projects/p-1/section-plans/plan-1/rollback': {
      body: VERSION_2,
    },
  })

  await login(page)
  await page.goto('/s/s-1/projects')
  await expect(page.getByText(PROJECT_1.title).first()).toBeVisible({
    timeout: 30_000,
  })

  const section = page.getByRole('region', { name: /Introduction/ })
  await section.getByRole('button', { name: 'История версий' }).click()
  await expect(page.getByText('Сравнение версий')).toBeVisible()

  // Выбираем версии для семантического сравнения. В DOM есть ещё скрытая
  // история из аккордеона проекта, поэтому берём видимые элементы.
  await page.locator('[aria-label="Версия: откуда"]:visible').click()
  await page.getByRole('option', { name: /6 слов/ }).click()
  await page.locator('[aria-label="Версия: куда"]:visible').click()
  await page.getByRole('option', { name: /8 слов/ }).click()

  await expect(page.getByText('Семантический Diff')).toBeVisible()
  await expect(page.getByText('Добавлено 1 утверждение')).toBeVisible()
  await expect(page.getByText('Утверждение про биомассу')).toBeVisible()
  expect(
    requests.some(
      (r) =>
        r.pathname.endsWith('/section-versions/diff') &&
        r.search.includes('from_version=v-1') &&
        r.search.includes('to_version=v-2'),
    ),
  ).toBe(true)

  // Откат к первой версии (черновик). Берём видимый бейдж в дереве версий,
  // а не подсказку «Как работать с проектом» и не скрытую копию истории.
  await page.locator('.mantine-Badge-label:visible', { hasText: /^Черновик$/ }).click()
  await page.locator('button:visible', { hasText: 'Откатить к этой версии' }).click()
  await expect
    .poll(
      () =>
        requests.filter((r) => r.method === 'POST' && r.pathname.endsWith('/rollback'))
          .length,
    )
    .toBeGreaterThan(0)
  const rollbackCall = requests.find(
    (r) => r.method === 'POST' && r.pathname.endsWith('/rollback'),
  )
  expect(JSON.parse(rollbackCall?.body ?? '{}')).toEqual({ version_id: 'v-1' })
  await expect(page.getByText('Раздел откатан')).toBeVisible()
})

test('переключение проектов и мобильный режим', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })

  const { requests } = await mockApi(page, {
    'GET /api/sessions/s-1/projects': { body: [PROJECT_1, PROJECT_2] },
    'GET /api/sessions/s-1/projects/p-1/section-plans': { body: [PLAN_1] },
    'GET /api/sessions/s-1/projects/p-2/section-plans': { body: [PLAN_2] },
    'GET /api/sessions/s-1/projects/p-2/section-versions': { body: [] },
    'GET /api/sessions/s-1/projects/p-2/section-plans/plan-2/history': {
      body: {
        section_plan_id: 'plan-2',
        section_name: 'Methods',
        roots: [],
        all_versions: [],
      },
    },
    'GET /api/sessions/s-1/projects/p-2/documents': { body: [] },
    'GET /api/sessions/s-1/projects/p-2/progress': {
      body: progressFor('p-2', false),
    },
    'GET /api/sessions/s-1/projects/p-2/glossary': { body: [] },
    'GET /api/sessions/s-1/projects/p-2/manuscript': {
      body: {
        ...MANUSCRIPT,
        project_id: 'p-2',
        full_text: '',
        sections: [],
        stats: { sections_count: 0, total_words: 0, sources_count: 0, language: 'ru' },
        bibliography: [],
      },
    },
    'GET /api/sessions/s-1/projects/p-2/terminology-check': {
      body: {
        project_id: 'p-2',
        glossary_terms: {},
        section_terminology: [],
        consistent: true,
      },
    },
  })

  await login(page)
  await page.goto('/s/s-1/projects')
  await expect(page.getByText(PROJECT_1.title).first()).toBeVisible({
    timeout: 30_000,
  })

  // На мобильном шириной 390px навигация свёрнута в бургер, а форма и
  // генерация остаются доступны.
  const burger = page.getByRole('button', { name: 'Меню навигации' })
  await expect(burger).toBeVisible()
  await expect(page.getByRole('button', { name: 'Создать', exact: true })).toBeVisible()
  await expect(page.getByLabel('Вопрос или тема')).toBeVisible()

  // Переключаемся на второй проект — панель показывает его план разделов.
  await page.getByText(PROJECT_2.title, { exact: true }).click()
  await expect(page.getByText('Methods', { exact: true }).first()).toBeVisible({
    timeout: 15_000,
  })
  expect(
    requests.some((r) => r.pathname === '/api/sessions/s-1/projects/p-2/section-plans'),
  ).toBe(true)
  expect(
    await page.evaluate(() => localStorage.getItem('boasi_last_active_project_s-1')),
  ).toBe('p-2')

  // Выбор переживает перезагрузку страницы.
  await page.reload()
  await expect(page.getByText('Methods', { exact: true }).first()).toBeVisible({
    timeout: 30_000,
  })
  expect(
    await page.evaluate(() => localStorage.getItem('boasi_last_active_project_s-1')),
  ).toBe('p-2')
})
