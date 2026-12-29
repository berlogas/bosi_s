/** Маршрут вкладки «Чат» (`/s/:id/chat`). */

import { useOutletContext, useParams } from 'react-router-dom'

import { ChatTab } from '../chat/ChatTab'
import type { SessionOutletContext } from './sessionOutlet'

export function ChatRoute() {
  const { readOnly } = useOutletContext<SessionOutletContext>()
  const { sessionId } = useParams<{ sessionId: string }>()
  if (!sessionId) return null
  return <ChatTab sessionId={sessionId} readOnly={readOnly} />
}
