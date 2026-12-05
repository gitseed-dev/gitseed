import React from 'react'
import { useQuery } from '@tanstack/react-query'
import { Loader2 } from 'lucide-react'
import { api } from '../api/client'
import { VIEWS } from '../constants'
import { useData } from '../context/DataContext'
import { PageBreadcrumb } from '../components/common/PageBreadcrumb'
import { SessionsList } from '../components/sessions/SessionsList'
import { SessionDetail } from '../components/sessions/SessionDetail'

/** Top-level Sessions: everything running (or recently run) across projects, plus one-click start. */
export const SessionsView: React.FC = () => {
  const { activeDetailId, activeDetailTab, selectedProject, projects, setActiveView, navigateToDetail } = useData()
  const kind = activeDetailId === 'chat' || activeDetailId === 'terminal' ? activeDetailId : null
  const sessionId = kind ? activeDetailTab : null

  const { data: item, isLoading, error } = useQuery({
    queryKey: ['sessions', 'item', kind, sessionId],
    queryFn: () => api.sessions.get(kind as 'chat' | 'terminal', sessionId as string),
    enabled: Boolean(kind && sessionId),
  })

  if (kind && sessionId) {
    const project = item ? projects.find((p) => p.id === item.project_id) || null : null
    return (
      <div className="flex flex-col gap-3 pb-4">
        <PageBreadcrumb
          items={[
            { label: 'Sessions', onClick: () => setActiveView(VIEWS.SESSIONS) },
            ...(item
              ? [
                  {
                    label: item.project_name,
                    onClick: () => navigateToDetail(VIEWS.PROJECTS, item.project_slug || item.project_id, 'run'),
                  },
                ]
              : []),
          ]}
          currentLabel={item?.name || 'Session'}
        />
        {isLoading ? (
          <div className="py-16 flex items-center justify-center gap-2 text-sm text-zinc-500">
            <Loader2 size={16} className="animate-spin" />
            Loading session…
          </div>
        ) : error || !item || !project ? (
          <div className="py-16 text-center text-sm text-zinc-500">This session no longer exists or you don't have access.</div>
        ) : (
          <SessionDetail
            key={`${kind}-${sessionId}`}
            project={project}
            kind={kind}
            sessionId={sessionId}
            onDeleted={() => setActiveView(VIEWS.SESSIONS)}
          />
        )}
      </div>
    )
  }

  return <SessionsList projectId={selectedProject} />
}

