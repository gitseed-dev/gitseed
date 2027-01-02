import React, { useMemo, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Bot, GitBranch, Loader2, Pencil, Terminal, Trash2 } from 'lucide-react'
import { api } from '../../api/client'
import { VIEWS } from '../../constants'
import { useAuth } from '../../context/AuthContext'
import { useData } from '../../context/DataContext'
import { dockKey, useOptionalSessionDock } from '../../context/SessionDockContext'
import { usePagination } from '../../hooks/usePagination'
import { formatRelativeTime } from '../../utils/format'
import { AgentProviderIcon } from '../common/ProviderIcon'
import { SegmentedControl } from '../common/SegmentedControl'
import {
  EntityPageLayout,
  EntityTableCard,
  EntityTableHeaderRow,
} from '../layout/EntityPageLayout'
import { canStartSessions, SessionStartControl } from './SessionStartControl'
import type { SessionListItem } from '../../types'

function minutesLeft(iso?: string | null): number | null {
  if (!iso) return null
  const ms = new Date(iso).getTime() - Date.now()
  return Number.isFinite(ms) ? Math.max(0, Math.round(ms / 60000)) : null
}

function formatLeft(mins: number | null): string {
  if (mins === null) return '-'
  if (mins >= 60) {
    const rem = mins % 60
    if (rem === 0 || (mins >= 60 && (rem < 5 || rem > 55))) {
      return `${Math.round(mins / 60)}h`
    }
    return `${Math.floor(mins / 60)}h ${rem}m`
  }
  return `${mins}m`
}

function statusLabel(item: SessionListItem): { label: string; className: string } {
  if (item.is_running) {
    const working = item.status === 'running_turn' || item.status === 'starting'
    return {
      label: working ? (item.status === 'starting' ? 'Starting' : 'Working') : 'Running',
      className: 'bg-teal-500/15 text-teal-700 dark:text-teal-300 border-teal-500/30',
    }
  }
  if (item.status === 'failed') return { label: 'Failed', className: 'bg-rose-500/10 text-rose-700 dark:text-rose-300 border-rose-500/30' }
  if (item.status === 'stopped' || item.status === 'timed_out' || item.status === 'sleeping' || item.status === 'idle') {
    return { label: 'Sleeping', className: 'bg-zinc-100 dark:bg-zinc-800 text-zinc-600 dark:text-zinc-400 border-zinc-200 dark:border-zinc-700' }
  }
  if (item.status === 'succeeded') return { label: 'Finished', className: 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 border-emerald-500/30' }
  return { label: 'Sleeping', className: 'bg-zinc-100 dark:bg-zinc-800 text-zinc-600 dark:text-zinc-400 border-zinc-200 dark:border-zinc-700' }
}

export interface SessionsListProps {
  /** Render embedded inside ProjectDetail without a top-level page header */
  embedded?: boolean
  /** Filter to one project (project page); omitted = all visible projects */
  projectId?: string | null
  /** Rendered on the right of the filter bar when embedded (e.g. New session ▾) */
  actions?: React.ReactNode
}

/** Table of interactive terminal and agent chat sessions: running first, then ended. */
export const SessionsList: React.FC<SessionsListProps> = ({
  embedded = false,
  projectId = null,
  actions,
}) => {
  const { user } = useAuth()
  const queryClient = useQueryClient()
  const {
    users,
    projects,
    agents,
    backends,
    selectedProjectObj,
    navigateToDetail,
  } = useData()
  const sessionDock = useOptionalSessionDock()
  const [scope, setScope] = useState<'mine' | 'everyone'>('mine')
  const [state, setState] = useState<'all' | 'running' | 'ended'>('all')
  const [searchQuery, setSearchQuery] = useState('')
  const [editingRowKey, setEditingRowKey] = useState<string | null>(null)
  const [rowTitleDraft, setRowTitleDraft] = useState('')
  const [confirmDeleteKey, setConfirmDeleteKey] = useState<string | null>(null)
  const [deletingKey, setDeletingKey] = useState<string | null>(null)

  const deleteRowSession = async (item: SessionListItem) => {
    const rowKey = `${item.kind}-${item.id}`
    setDeletingKey(rowKey)
    try {
      if (item.kind === 'chat') {
        await api.projects.deleteAgentSession(item.project_id, item.id)
      } else {
        await api.projects.deleteSandbox(item.project_id, item.id)
      }
      sessionDock?.undock(dockKey(item.kind, item.id))
      await queryClient.invalidateQueries({ queryKey: ['sessions'] })
    } catch {
      /* ignore transient delete failure; list stays on server truth */
    } finally {
      setDeletingKey(null)
      setConfirmDeleteKey(null)
    }
  }

  const saveRowTitle = async (item: SessionListItem) => {
    const trimmed = rowTitleDraft.trim()
    setEditingRowKey(null)
    if (!trimmed || trimmed === item.name) return
    try {
      if (item.kind === 'chat') {
        await api.projects.updateAgentSession(item.project_id, item.id, { title: trimmed })
      } else {
        await api.projects.updateSandbox(item.project_id, item.id, { title: trimmed })
      }
      await queryClient.invalidateQueries({ queryKey: ['sessions'] })
    } catch {
      /* ignore transient rename failure; list stays on server truth */
    }
  }

  const { data: items = [], isLoading } = useQuery({
    queryKey: ['sessions', projectId, scope, state],
    queryFn: () => api.sessions.list({ project_id: projectId, scope, state, limit: 200 }),
    refetchInterval: (q) =>
      ((q.state.data as SessionListItem[] | undefined) || []).some((i) => i.is_running) ? 5000 : 15000,
  })

  const startedBy = useMemo(() => {
    const map = new Map(users.map((u) => [u.id, u.preferred_name || u.name || u.email]))
    return (id: string | null) => (!id ? '-' : id === user?.id ? 'you' : map.get(id) || '-')
  }, [users, user?.id])

  const filteredItems = useMemo(() => {
    const q = searchQuery.trim().toLowerCase()
    if (!q) return items
    return items.filter((item) => {
      const actor = startedBy(item.started_by).toLowerCase()
      return (
        item.name.toLowerCase().includes(q) ||
        item.project_name.toLowerCase().includes(q) ||
        item.project_slug.toLowerCase().includes(q) ||
        (item.ref || '').toLowerCase().includes(q) ||
        (item.agent_handle || '').toLowerCase().includes(q) ||
        actor.includes(q)
      )
    })
  }, [items, searchQuery, startedBy])

  const { paginatedItems, paginationProps, resetPage } = usePagination({
    items: filteredItems,
    initialPageSize: 25,
  })

  const colCount = projectId ? 8 : 9
  const hasFiltersActive = state !== 'all' || Boolean(searchQuery.trim())

  return (
    <EntityPageLayout
      embedded={embedded}
      title="Sessions"
      subtitle={
        selectedProjectObj
          ? `Interactive terminals, editors, and live agent chats · ${selectedProjectObj.name}`
          : 'Interactive terminals, editors, and live coding agent chats across your projects'
      }
      count={filteredItems.length}
      storageKey="gitseed_sessions_view_mode"
      primaryAction={
        embedded ? (
          actions
        ) : (
          <SessionStartControl projectId={projectId} tone="primary" />
        )
      }
      filterTabs={
        <div className="flex items-center gap-2">
          <SegmentedControl<'mine' | 'everyone'>
            selectedId={scope}
            onSelect={(next) => {
              setScope(next)
              resetPage()
            }}
            items={[
              { id: 'mine', label: 'Mine' },
              { id: 'everyone', label: 'Everyone' },
            ]}
          />
          <SegmentedControl<'all' | 'running' | 'ended'>
            selectedId={state}
            onSelect={(next) => {
              setState(next)
              resetPage()
            }}
            items={[
              { id: 'all', label: 'All' },
              { id: 'running', label: 'Running' },
              { id: 'ended', label: 'Ended' },
            ]}
          />
        </div>
      }
      searchQuery={searchQuery}
      onSearchChange={(q) => {
        setSearchQuery(q)
        resetPage()
      }}
      searchPlaceholder="Search sessions..."
      isEmpty={!isLoading && paginatedItems.length === 0}
      emptyMessage={
        !hasFiltersActive && items.length === 0 ? (
          <div className="flex flex-col items-center gap-3">
            <div className="w-11 h-11 rounded-2xl bg-teal-500/10 border border-teal-500/20 text-teal-600 dark:text-teal-400 flex items-center justify-center">
              <Terminal size={20} />
            </div>
            <h3 className="font-heading text-base font-bold text-zinc-900 dark:text-zinc-100">
              {scope === 'mine' ? 'No sessions started yet' : 'No sessions yet'}
            </h3>
            <p className="text-xs sm:text-sm text-zinc-500 dark:text-zinc-400 max-w-md leading-relaxed">
              Launch an interactive terminal, editor, or live coding agent chat on your repository.
            </p>
            <div className="mt-1 flex items-center gap-3 flex-wrap justify-center">
              <SessionStartControl
                projectId={projectId}
                tone="primary"
                size="sm"
                align="left"
                hideWhenUnavailable
                buttonLabel="Start First Session"
              />
              {scope === 'mine' && (
                <button
                  type="button"
                  onClick={() => {
                    setScope('everyone')
                    resetPage()
                  }}
                  className="text-xs font-semibold text-teal-600 dark:text-teal-400 hover:underline cursor-pointer"
                >
                  View team sessions
                </button>
              )}
            </div>
          </div>
        ) : (
          <div className="flex flex-col items-center gap-3">
            <div className="w-11 h-11 rounded-2xl bg-zinc-100 dark:bg-zinc-800/80 border border-zinc-200/70 dark:border-zinc-700/60 text-zinc-400 flex items-center justify-center">
              <Terminal size={20} />
            </div>
            <h3 className="font-heading text-base font-bold text-zinc-900 dark:text-zinc-100">
              {state === 'running' && !searchQuery.trim()
                ? 'No sessions running right now'
                : 'No sessions match the current filter'}
            </h3>
            {hasFiltersActive && (
              <button
                type="button"
                onClick={() => {
                  setSearchQuery('')
                  setState('all')
                  resetPage()
                }}
                className="text-xs font-semibold text-teal-600 dark:text-teal-400 hover:underline cursor-pointer"
              >
                Clear filters
              </button>
            )}
          </div>
        )
      }
      pagination={paginationProps}
      renderList={() => (
        <EntityTableCard>
          <EntityTableHeaderRow>
            <th className="py-3 px-4 w-10" aria-label="Kind" />
            <th className="py-3 px-4 font-semibold">Name</th>
            {!projectId && <th className="py-3 px-4 font-semibold">Project</th>}
            <th className="py-3 px-4 font-semibold">Branch</th>
            <th className="py-3 px-4 font-semibold">Status</th>
            <th className="py-3 px-4 font-semibold">Started By</th>
            <th className="py-3 px-4 font-semibold">Last Activity</th>
            <th className="py-3 px-4 font-semibold">Idle Sleep</th>
            <th className="py-3 px-3 w-24" aria-label="Actions" />
          </EntityTableHeaderRow>
          <tbody className="divide-y divide-zinc-200 dark:divide-zinc-700/80">
            {isLoading ? (
              <tr>
                <td colSpan={colCount} className="py-12 px-4 text-center text-xs text-zinc-400">
                  <span className="inline-flex items-center gap-2">
                    <Loader2 size={15} className="animate-spin text-teal-500" />
                    <span>Loading sessions…</span>
                  </span>
                </td>
              </tr>
            ) : (
              paginatedItems.map((item) => {
                const st = statusLabel(item)
                const matchedAgent =
                  item.kind === 'chat'
                    ? agents.find(
                        (a) =>
                          Boolean(item.agent_handle && a.handle.toLowerCase() === item.agent_handle.toLowerCase())
                      ) || null
                    : null
                const rowKey = `${item.kind}-${item.id}`
                const rowProject = projects.find((p) => p.id === item.project_id) || null
                const canDeleteRow = canStartSessions(user, rowProject)
                return (
                  <tr
                    key={rowKey}
                    onClick={() => navigateToDetail(VIEWS.SESSIONS, item.kind, item.id)}
                    className="group/row hover:bg-zinc-50/80 dark:hover:bg-zinc-800/40 transition-colors cursor-pointer"
                  >
                    <td className="py-3.5 px-4 text-zinc-400">
                      {item.kind === 'chat' ? (
                        matchedAgent ? (
                          <AgentProviderIcon agent={matchedAgent} backends={backends} size={15} />
                        ) : (
                          <Bot size={15} />
                        )
                      ) : (
                        <Terminal size={15} />
                      )}
                    </td>
                    <td className="py-3.5 px-4 font-semibold text-sm text-zinc-900 dark:text-zinc-100 max-w-[300px] truncate">
                      {editingRowKey === `${item.kind}-${item.id}` ? (
                        <input
                          type="text"
                          autoFocus
                          value={rowTitleDraft}
                          onClick={(e) => e.stopPropagation()}
                          onChange={(e) => setRowTitleDraft(e.target.value)}
                          onBlur={() => void saveRowTitle(item)}
                          onKeyDown={(e) => {
                            e.stopPropagation()
                            if (e.key === 'Enter') void saveRowTitle(item)
                            if (e.key === 'Escape') setEditingRowKey(null)
                          }}
                          aria-label="Rename session"
                          className="px-2 py-0.5 text-sm font-semibold rounded-md bg-white dark:bg-zinc-950 border border-teal-500 text-zinc-900 dark:text-zinc-100 focus:outline-none w-full max-w-[240px]"
                        />
                      ) : (
                        <span className="group/name inline-flex items-center gap-1.5 max-w-full">
                          <span className="truncate">{item.name}</span>
                          {item.agent_handle && item.kind === 'chat' && !item.name.includes(`@${item.agent_handle}`) && (
                            <span className="inline-flex items-center gap-1 font-mono text-xs font-normal text-teal-700 dark:text-teal-300 shrink-0">
                              {matchedAgent && <AgentProviderIcon agent={matchedAgent} backends={backends} size={11} />}
                              @{item.agent_handle}
                            </span>
                          )}
                          <button
                            type="button"
                            title="Rename session"
                            aria-label="Rename session"
                            onClick={(e) => {
                              e.stopPropagation()
                              setRowTitleDraft(item.name)
                              setEditingRowKey(`${item.kind}-${item.id}`)
                            }}
                            className="p-0.5 rounded text-zinc-400 hover:text-teal-600 dark:hover:text-teal-400 opacity-0 group-hover/name:opacity-100 transition-opacity cursor-pointer shrink-0"
                          >
                            <Pencil size={11} />
                          </button>
                        </span>
                      )}
                    </td>
                    {!projectId && (
                      <td className="py-3.5 px-4 text-xs font-medium text-zinc-700 dark:text-zinc-300 truncate">{item.project_name}</td>
                    )}
                    <td className="py-3.5 px-4 font-mono text-xs text-zinc-500 dark:text-zinc-400 whitespace-nowrap">
                      <span className="inline-flex items-center gap-1">
                        <GitBranch size={11} />
                        {item.ref}
                        {item.head_sha ? `@${item.head_sha.slice(0, 7)}` : ''}
                      </span>
                    </td>
                    <td className="py-3.5 px-4">
                      <span className={`inline-flex px-2 py-0.5 rounded-md text-xs font-semibold border ${st.className}`}>
                        {st.label}
                      </span>
                    </td>
                    <td className="py-3.5 px-4 text-xs text-zinc-600 dark:text-zinc-300 whitespace-nowrap">
                      {startedBy(item.started_by)}
                    </td>
                    <td className="py-3.5 px-4 font-mono text-xs text-zinc-500 dark:text-zinc-400 whitespace-nowrap">
                      {item.last_activity_at ? formatRelativeTime(item.last_activity_at) : '-'}
                    </td>
                    <td className="py-3.5 px-4 font-mono text-xs text-zinc-500 dark:text-zinc-400 whitespace-nowrap">
                      {item.is_running
                        ? item.expires_at
                          ? `in ${formatLeft(minutesLeft(item.expires_at))}`
                          : 'No limit'
                        : '-'}
                    </td>
                    <td
                      className="py-3.5 px-3 text-right whitespace-nowrap"
                      onClick={(e) => e.stopPropagation()}
                    >
                      {canDeleteRow &&
                        (confirmDeleteKey === rowKey ? (
                          <span className="inline-flex items-center gap-1">
                            <button
                              type="button"
                              disabled={deletingKey === rowKey}
                              onClick={() => void deleteRowSession(item)}
                              className="px-2 py-0.5 rounded-md bg-rose-600 hover:bg-rose-500 text-white text-xs font-semibold cursor-pointer disabled:opacity-60"
                            >
                              {deletingKey === rowKey ? '…' : 'Delete'}
                            </button>
                            <button
                              type="button"
                              disabled={deletingKey === rowKey}
                              onClick={() => setConfirmDeleteKey(null)}
                              className="px-1.5 py-0.5 rounded-md border border-zinc-200 dark:border-zinc-700 text-zinc-600 dark:text-zinc-300 text-xs font-medium cursor-pointer"
                            >
                              Cancel
                            </button>
                          </span>
                        ) : (
                          <button
                            type="button"
                            title="Delete session"
                            aria-label={`Delete ${item.name}`}
                            onClick={() => setConfirmDeleteKey(rowKey)}
                            className="p-1 rounded-md text-zinc-400 hover:text-rose-600 dark:hover:text-rose-400 hover:bg-rose-500/10 opacity-0 group-hover/row:opacity-100 focus:opacity-100 transition-opacity cursor-pointer"
                          >
                            <Trash2 size={13} />
                          </button>
                        ))}
                    </td>
                  </tr>
                )
              })
            )}
          </tbody>
        </EntityTableCard>
      )}
    />
  )
}
