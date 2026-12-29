/**
 * Контекст Outlet для вкладок сессии.
 *
 * Вынесен из маршрутов вкладок, чтобы каждая вкладка грузилась отдельным
 * ленивым чанком и не тянула за собой остальные.
 */

import type { SessionDetail } from '../../api/types'

export interface SessionOutletContext {
  session: SessionDetail
  readOnly: boolean
}
