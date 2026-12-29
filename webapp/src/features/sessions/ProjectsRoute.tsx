/** Маршрут вкладки «Проекты» (`/s/:id/projects`). */

import { useOutletContext, useParams } from 'react-router-dom'

import { ProjectsTab } from '../projects/ProjectsTab'
import type { SessionOutletContext } from './sessionOutlet'

export function ProjectsRoute() {
  const { readOnly } = useOutletContext<SessionOutletContext>()
  const { sessionId } = useParams<{ sessionId: string }>()
  if (!sessionId) return null
  return <ProjectsTab sessionId={sessionId} readOnly={readOnly} />
}
