/** Маршрут вкладки «Заметки» (`/s/:id/notes`). */

import { useOutletContext, useParams } from 'react-router-dom'

import { NotesTab } from './NotesTab'
import type { SessionOutletContext } from './sessionOutlet'

export function NotesRoute() {
  const { session, readOnly } = useOutletContext<SessionOutletContext>()
  const { sessionId } = useParams<{ sessionId: string }>()
  if (!sessionId) return null
  // detail из контекста уже содержит resume_note (SessionPage его читает)
  return <NotesTab session={session} readOnly={readOnly} snapshotTab="notes" />
}
