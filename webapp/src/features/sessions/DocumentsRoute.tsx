/** Маршрут вкладки «Документы» (`/s/:id/documents`). */

import { useOutletContext, useParams } from 'react-router-dom'

import { DocumentsTab } from '../documents/DocumentsTab'
import type { SessionOutletContext } from './sessionOutlet'

export function DocumentsRoute() {
  const { readOnly } = useOutletContext<SessionOutletContext>()
  const { sessionId } = useParams<{ sessionId: string }>()
  if (!sessionId) return null
  return <DocumentsTab sessionId={sessionId} readOnly={readOnly} />
}
