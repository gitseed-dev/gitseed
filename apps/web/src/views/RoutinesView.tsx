import React, { Suspense, lazy, useEffect, useMemo, useState } from 'react'
import { Archive, CalendarClock, Loader2, PauseCircle, Plus } from 'lucide-react'
import { Button } from '@heroui/react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api, ApiError } from '../api/client'
import { queryKeys } from '../api/queryClient'
import { VIEWS } from '../constants'
import { useAuth } from '../context/AuthContext'
import { useData } from '../context/DataContext'
import { useNowTicker } from '../hooks/useNowTicker'
import { usePagination } from '../hooks/usePagination'
import { useTableSort } from '../hooks/useTableSort'
import { canUserContributeToProject } from '../utils/projects'
import {
  buildDuplicateRoutinePayload,
  routineNeedsAttention,
} from '../utils/routines'
import { ConfirmDialog } from '../components/common/ConfirmDialog'
import { SegmentedControl } from '../components/common/SegmentedControl'
import {
  EntityPageLayout,
  EntityTableCard,
  EntityTableHeaderRow,
  SortableTh,
} from '../components/layout/EntityPageLayout'
import { RoutineDrawer } from '../components/modals/RoutineDrawer'
import { RunNowModal } from '../components/modals/RunNowModal'
import { RoutineTableRow } from '../components/routines/RoutineTableRow'
import type { Routine } from '../types'

const LazyRoutineDetail = lazy(() =>
  import('../components/details/RoutineDetail').then((m) => ({
    default: m.RoutineDetail,
  }))
)

type RoutineStatusTab = 'active' | 'attention' | 'paused' | 'archived' | 'all'
type RoutineSortKey =
  | 'name'
  | 'agent'
  | 'next_run_at'
  | 'last_run_at'
  | 'total_cost'

export const RoutinesView: React.FC = () => {
  const { user } = useAuth()
  const {
    activeDetailId,
    activeDetailTab,
    selectedProject,
    selectedProjectObj,
    projects,
    projectMembersByProject,
    agents,
    setActiveView,
    navigateToDetail,
  } = useData()
  const queryClient = useQueryClient()

  const [statusTab, setStatusTab] = useState<RoutineStatusTab>('active')
  const [searchQuery, setSearchQuery] = useState('')
  const nowMs = useNowTicker(5_000)

  const [drawerOpen, setDrawerOpen] = useState(false)
  const [routineToEdit, setRoutineToEdit] = useState<Routine | null>(null)
  const [runModalTarget, setRunModalTarget] = useState<Routine | null>(null)

  const [triggeringId, setTriggeringId] = useState<string | null>(null)
  const [togglingId, setTogglingId] = useState<string | null>(null)
  const [restoringId, setRestoringId] = useState<string | null>(null)
  const [archiveTarget, setArchiveTarget] = useState<Routine | null>(null)
  const [isArchiving, setIsArchiving] = useState(false)
  const [bannerError, setBannerError] = useState<string | null>(null)

  const canCreateAny = useMemo(() => {
    if (!user) return false
    if (user.org_role === 'admin') return true
    if (selectedProjectObj) {
      return canUserContributeToProject(
        user,
        selectedProjectObj,
        projectMembersByProject[selectedProjectObj.id] || []
      )
    }
    return projects.some(
      (p) =>
        !p.archived_at &&
        canUserContributeToProject(
          user,
          p,
          projectMembersByProject[p.id] || []
        )
    )
  }, [user, selectedProjectObj, projects, projectMembersByProject])

  // Support /routines/new URL shortcut only when user can create routines
  useEffect(() => {
    if (activeDetailId === 'new' && canCreateAny) {
      setRoutineToEdit(null)
      setDrawerOpen(true)
    }
  }, [activeDetailId, canCreateAny])

  const { data: routines = [], isLoading } = useQuery({
    queryKey: queryKeys.routines(selectedProject),
    queryFn: () =>
      api.routines.list({
        project_id: selectedProject || null,
        include_archived: true,
      }),
    refetchInterval: (query) => {
      const list = query.state.data || []
      const hasActive = list.some((r) => Boolean(r.active_run_id))
      return hasActive ? 3_000 : 15_000
    },
  })

  const projectById = useMemo(
    () => new Map(projects.map((p) => [p.id, p])),
    [projects]
  )
  const agentById = useMemo(
    () => new Map(agents.map((a) => [a.id, a])),
    [agents]
  )

  const canModifyRoutine = (routine: Routine): boolean => {
    if (!user) return false
    if (user.org_role === 'admin') return true
    if (!routine.project_id) return false
    const proj = projectById.get(routine.project_id)
    if (!proj) return false
    return canUserContributeToProject(
      user,
      proj,
      projectMembersByProject[proj.id] || []
    )
  }

  const counts = useMemo(() => {
    let active = 0
    let attention = 0
    let paused = 0
    let archived = 0
    let nonArchived = 0
    for (const r of routines) {
      if (r.archived_at) {
        archived += 1
        continue
      }
      nonArchived += 1
      if (r.enabled) active += 1
      else paused += 1
      if (routineNeedsAttention(r)) attention += 1
    }
    return { active, attention, paused, archived, all: nonArchived }
  }, [routines])

  const tabFiltered = useMemo(() => {
    switch (statusTab) {
      case 'active':
        return routines.filter((r) => !r.archived_at && r.enabled)
      case 'attention':
        return routines.filter((r) => routineNeedsAttention(r))
      case 'paused':
        return routines.filter((r) => !r.archived_at && !r.enabled)
      case 'archived':
        return routines.filter((r) => Boolean(r.archived_at))
      case 'all':
      default:
        return routines.filter((r) => !r.archived_at)
    }
  }, [routines, statusTab])

  const searchFiltered = useMemo(() => {
    const q = searchQuery.trim().toLowerCase()
    if (!q) return tabFiltered
    return tabFiltered.filter((r) => {
      const agent = agentById.get(r.agent_id)
      const proj = r.project_id ? projectById.get(r.project_id) : null
      return (
        r.name.toLowerCase().includes(q) ||
        r.slug.toLowerCase().includes(q) ||
        (r.description || '').toLowerCase().includes(q) ||
        (r.schedule_summary || '').toLowerCase().includes(q) ||
        (agent?.handle || '').toLowerCase().includes(q) ||
        (proj?.slug || '').toLowerCase().includes(q) ||
        (proj?.name || '').toLowerCase().includes(q)
      )
    })
  }, [tabFiltered, searchQuery, agentById, projectById])

  const customComparators = useMemo(
    () => ({
      name: (a: Routine, b: Routine) => a.name.localeCompare(b.name),
      agent: (a: Routine, b: Routine) => {
        const ha = agentById.get(a.agent_id)?.handle || ''
        const hb = agentById.get(b.agent_id)?.handle || ''
        return ha.localeCompare(hb)
      },
      next_run_at: (a: Routine, b: Routine) => {
        const ta =
          a.enabled && a.next_run_at
            ? new Date(a.next_run_at).getTime()
            : Number.MAX_SAFE_INTEGER
        const tb =
          b.enabled && b.next_run_at
            ? new Date(b.next_run_at).getTime()
            : Number.MAX_SAFE_INTEGER
        return ta - tb
      },
      last_run_at: (a: Routine, b: Routine) => {
        const ta = a.last_run_at ? new Date(a.last_run_at).getTime() : 0
        const tb = b.last_run_at ? new Date(b.last_run_at).getTime() : 0
        return tb - ta
      },
      total_cost: (a: Routine, b: Routine) =>
        parseFloat(a.total_cost || '0') - parseFloat(b.total_cost || '0'),
    }),
    [agentById]
  )

  const { sortedItems, sortConfig, requestSort } = useTableSort<
    Routine,
    RoutineSortKey
  >({
    items: searchFiltered,
    initialKey: 'next_run_at',
    initialDirection: 'asc',
    customComparators,
  })

  const { paginatedItems, paginationProps, resetPage } = usePagination({
    items: sortedItems,
    initialPageSize: 25,
  })

  if (activeDetailId && activeDetailId !== 'new') {
    return (
      <Suspense
        fallback={
          <div className="max-w-7xl mx-auto py-20 flex items-center justify-center gap-2.5 text-sm text-zinc-500 dark:text-zinc-400">
            <Loader2 size={16} className="animate-spin text-teal-500" />
            <span>Loading routine…</span>
          </div>
        }
      >
        <LazyRoutineDetail
          routineId={activeDetailId}
          initialRunId={activeDetailTab}
        />
      </Suspense>
    )
  }

  const invalidateRoutines = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['routines'] }),
      queryClient.invalidateQueries({ queryKey: queryKeys.agents }),
    ])
  }

  const handleInlineRunNow = async (e: React.MouseEvent, routine: Routine) => {
    e.stopPropagation()
    if (triggeringId) return
    if ((routine.input_schema || []).length > 0) {
      setRunModalTarget(routine)
      return
    }
    setTriggeringId(routine.id)
    setBannerError(null)
    try {
      const created = await api.routines.runNow(routine.id, {})
      await invalidateRoutines()
      navigateToDetail(VIEWS.ROUTINES, routine.id, created.id)
    } catch (err) {
      setBannerError(
        err instanceof ApiError ? err.detail : 'Failed to trigger routine run'
      )
    } finally {
      setTriggeringId(null)
    }
  }

  const handleToggleEnabled = async (
    routine: Routine,
    nextEnabled: boolean
  ) => {
    if (togglingId) return
    setTogglingId(routine.id)
    setBannerError(null)
    try {
      await api.routines.update(routine.id, { enabled: nextEnabled })
      await invalidateRoutines()
    } catch (err) {
      setBannerError(
        err instanceof ApiError ? err.detail : 'Failed to update routine status'
      )
    } finally {
      setTogglingId(null)
    }
  }

  const handleDuplicate = async (routine: Routine) => {
    setBannerError(null)
    try {
      const created = await api.routines.create(
        buildDuplicateRoutinePayload(routine)
      )
      await invalidateRoutines()
      navigateToDetail(VIEWS.ROUTINES, created.id)
    } catch (err) {
      setBannerError(
        err instanceof ApiError ? err.detail : 'Failed to duplicate routine'
      )
    }
  }

  const handleRestore = async (routine: Routine) => {
    if (restoringId) return
    setRestoringId(routine.id)
    setBannerError(null)
    try {
      await api.routines.restore(routine.id)
      await invalidateRoutines()
      if (statusTab === 'archived' && counts.archived <= 1) {
        setStatusTab('paused')
      }
    } catch (err) {
      setBannerError(
        err instanceof ApiError ? err.detail : 'Failed to restore routine'
      )
    } finally {
      setRestoringId(null)
    }
  }

  const handleConfirmArchive = async () => {
    if (!archiveTarget || isArchiving) return
    setIsArchiving(true)
    setBannerError(null)
    try {
      await api.routines.archive(archiveTarget.id)
      setArchiveTarget(null)
      await invalidateRoutines()
    } catch (err) {
      setBannerError(
        err instanceof ApiError ? err.detail : 'Failed to archive routine'
      )
    } finally {
      setIsArchiving(false)
    }
  }

  return (
    <EntityPageLayout
      title="Routines"
      subtitle={
        selectedProjectObj
          ? `Scheduled and on-demand autonomous agent routines · ${selectedProjectObj.name}`
          : 'Scheduled and on-demand autonomous agent routines across your projects'
      }
      count={searchFiltered.length}
      storageKey="gitseed_routines_view_mode"
      showViewModeToggle={false}
      primaryAction={
        canCreateAny
          ? {
              label: 'New Routine',
              icon: <Plus size={16} />,
              onClick: () => {
                setRoutineToEdit(null)
                setDrawerOpen(true)
              },
            }
          : undefined
      }
      metrics={
        bannerError ? (
          <div className="p-3.5 rounded-xl bg-rose-500/10 border border-rose-500/30 text-xs text-rose-700 dark:text-rose-300 font-medium flex items-center justify-between gap-3">
            <span>{bannerError}</span>
            <button
              type="button"
              onClick={() => setBannerError(null)}
              className="text-rose-500 hover:underline shrink-0 cursor-pointer"
            >
              Dismiss
            </button>
          </div>
        ) : undefined
      }
      filterTabs={
        <SegmentedControl<RoutineStatusTab>
          selectedId={statusTab}
          onSelect={(next) => {
            setStatusTab(next)
            resetPage()
          }}
          ariaLabel="Filter routines"
          items={[
            { id: 'active', label: 'Active', count: counts.active },
            {
              id: 'attention',
              label: 'Needs Attention',
              count: counts.attention,
            },
            { id: 'paused', label: 'Paused', count: counts.paused },
            { id: 'all', label: 'All', count: counts.all },
            ...(counts.archived > 0
              ? [
                  {
                    id: 'archived' as const,
                    label: 'Archived',
                    count: counts.archived,
                  },
                ]
              : []),
          ]}
        />
      }
      searchQuery={searchQuery}
      onSearchChange={(q) => {
        setSearchQuery(q)
        resetPage()
      }}
      searchPlaceholder="Search routines..."
      isEmpty={!isLoading && paginatedItems.length === 0}
      emptyMessage={
        routines.length === 0 ? (
          <div className="flex flex-col items-center gap-3">
            <div className="w-11 h-11 rounded-2xl bg-teal-500/10 border border-teal-500/20 text-teal-600 dark:text-teal-400 flex items-center justify-center">
              <CalendarClock size={20} />
            </div>
            <h3 className="font-heading text-base font-bold text-zinc-900 dark:text-zinc-100">
              No routines configured yet
            </h3>
            <p className="text-xs sm:text-sm text-zinc-500 dark:text-zinc-400 max-w-md leading-relaxed">
              Schedule recurring sweeps, triage checks, or on-demand runbooks
              powered by your agents.
            </p>
            {canCreateAny && (
              <Button
                variant="primary"
                size="sm"
                onClick={() => {
                  setRoutineToEdit(null)
                  setDrawerOpen(true)
                }}
                className="mt-1 rounded-xl text-xs font-semibold flex items-center gap-1.5 shadow-md shadow-teal-600/20 cursor-pointer"
              >
                <Plus size={14} />
                <span>Create First Routine</span>
              </Button>
            )}
          </div>
        ) : !searchQuery.trim() &&
          statusTab === 'active' &&
          counts.active === 0 &&
          counts.paused > 0 ? (
          <div className="flex flex-col items-center gap-3">
            <div className="w-11 h-11 rounded-2xl bg-zinc-100 dark:bg-zinc-800/80 border border-zinc-200/70 dark:border-zinc-700/60 text-zinc-400 flex items-center justify-center">
              <PauseCircle size={20} />
            </div>
            <h3 className="font-heading text-base font-bold text-zinc-900 dark:text-zinc-100">
              No active routines
            </h3>
            <p className="text-xs sm:text-sm text-zinc-500 dark:text-zinc-400 max-w-md leading-relaxed">
              All configured routines are currently paused.
            </p>
            <button
              type="button"
              onClick={() => {
                setStatusTab('paused')
                resetPage()
              }}
              className="text-xs font-semibold text-teal-600 dark:text-teal-400 hover:underline cursor-pointer"
            >
              View paused routines ({counts.paused})
            </button>
          </div>
        ) : !searchQuery.trim() &&
          counts.all === 0 &&
          counts.archived > 0 &&
          statusTab !== 'archived' ? (
          <div className="flex flex-col items-center gap-3">
            <div className="w-11 h-11 rounded-2xl bg-zinc-100 dark:bg-zinc-800/80 border border-zinc-200/70 dark:border-zinc-700/60 text-zinc-400 flex items-center justify-center">
              <Archive size={20} />
            </div>
            <h3 className="font-heading text-base font-bold text-zinc-900 dark:text-zinc-100">
              No active routines
            </h3>
            <p className="text-xs sm:text-sm text-zinc-500 dark:text-zinc-400 max-w-md leading-relaxed">
              All existing routines are archived and hidden from default views.
            </p>
            <button
              type="button"
              onClick={() => {
                setStatusTab('archived')
                resetPage()
              }}
              className="text-xs font-semibold text-teal-600 dark:text-teal-400 hover:underline cursor-pointer"
            >
              View archived routines ({counts.archived})
            </button>
          </div>
        ) : (
          <div className="flex flex-col items-center gap-3">
            <div className="w-11 h-11 rounded-2xl bg-zinc-100 dark:bg-zinc-800/80 border border-zinc-200/70 dark:border-zinc-700/60 text-zinc-400 flex items-center justify-center">
              <CalendarClock size={20} />
            </div>
            <h3 className="font-heading text-base font-bold text-zinc-900 dark:text-zinc-100">
              No routines match the current filter
            </h3>
            {(Boolean(searchQuery.trim()) || statusTab !== 'all') && (
              <button
                type="button"
                onClick={() => {
                  setSearchQuery('')
                  setStatusTab(
                    counts.active > 0
                      ? 'active'
                      : counts.all > 0
                        ? 'all'
                        : 'archived'
                  )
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
            <SortableTh
              sortKey="name"
              currentSortKey={sortConfig.key}
              currentSortDirection={sortConfig.direction}
              onSort={requestSort}
            >
              Routine
            </SortableTh>
            <SortableTh
              sortKey="agent"
              currentSortKey={sortConfig.key}
              currentSortDirection={sortConfig.direction}
              onSort={requestSort}
            >
              Agent & Scope
            </SortableTh>
            <th className="py-3 px-4 font-semibold">Schedule</th>
            <SortableTh
              sortKey="next_run_at"
              currentSortKey={sortConfig.key}
              currentSortDirection={sortConfig.direction}
              onSort={requestSort}
            >
              Next Run
            </SortableTh>
            <SortableTh
              sortKey="last_run_at"
              currentSortKey={sortConfig.key}
              currentSortDirection={sortConfig.direction}
              onSort={requestSort}
            >
              Recent Health
            </SortableTh>
            <SortableTh
              sortKey="total_cost"
              currentSortKey={sortConfig.key}
              currentSortDirection={sortConfig.direction}
              onSort={requestSort}
              align="right"
            >
              Spend
            </SortableTh>
            <th className="py-3 px-4 font-semibold text-right">Actions</th>
          </EntityTableHeaderRow>

          <tbody className="divide-y divide-zinc-200/70 dark:divide-zinc-800/80">
            {isLoading ? (
              <tr>
                <td colSpan={7} className="py-12 text-center text-zinc-400">
                  <span className="inline-flex items-center gap-2">
                    <Loader2 size={15} className="animate-spin text-teal-500" />
                    <span>Loading routines…</span>
                  </span>
                </td>
              </tr>
            ) : (
              paginatedItems.map((routine) => (
                <RoutineTableRow
                  key={routine.id}
                  routine={routine}
                  agent={agentById.get(routine.agent_id)}
                  project={
                    routine.project_id
                      ? projectById.get(routine.project_id)
                      : null
                  }
                  selectedProject={selectedProject}
                  canModify={canModifyRoutine(routine)}
                  nowMs={nowMs}
                  isTriggering={triggeringId === routine.id}
                  isToggling={togglingId === routine.id}
                  isRestoring={restoringId === routine.id}
                  onOpenRoutine={(routineId, runId) =>
                    navigateToDetail(VIEWS.ROUTINES, routineId, runId)
                  }
                  onInlineRunNow={(e, r) => void handleInlineRunNow(e, r)}
                  onOpenRunModal={(r) => setRunModalTarget(r)}
                  onOpenEdit={(r) => {
                    setRoutineToEdit(r)
                    setDrawerOpen(true)
                  }}
                  onDuplicate={(r) => void handleDuplicate(r)}
                  onRequestArchive={(r) => setArchiveTarget(r)}
                  onRestore={(r) => void handleRestore(r)}
                  onToggleEnabled={(r, nextEnabled) =>
                    void handleToggleEnabled(r, nextEnabled)
                  }
                />
              ))
            )}
          </tbody>
        </EntityTableCard>
      )}
    >
      <RoutineDrawer
        isOpen={drawerOpen}
        onClose={() => {
          setDrawerOpen(false)
          setRoutineToEdit(null)
          if (activeDetailId === 'new') {
            setActiveView(VIEWS.ROUTINES)
          }
        }}
        routineToEdit={routineToEdit}
        defaultProjectId={selectedProject}
        onSaved={(saved, triggeredRun) => {
          void invalidateRoutines()
          if (!routineToEdit) {
            navigateToDetail(VIEWS.ROUTINES, saved.id, triggeredRun?.id)
          }
        }}
      />

      <RunNowModal
        isOpen={Boolean(runModalTarget)}
        onClose={() => setRunModalTarget(null)}
        routine={runModalTarget}
        onTriggered={(created) => {
          const rId = runModalTarget?.id
          setRunModalTarget(null)
          void invalidateRoutines()
          if (rId) {
            navigateToDetail(VIEWS.ROUTINES, rId, created.id)
          }
        }}
      />

      <ConfirmDialog
        isOpen={Boolean(archiveTarget)}
        title="Archive Routine"
        message={
          archiveTarget
            ? `Archive "${archiveTarget.name}"? Its schedule will stop firing immediately, while past execution reports and audit logs remain preserved.`
            : ''
        }
        confirmText="Archive Routine"
        danger
        isLoading={isArchiving}
        onConfirm={() => void handleConfirmArchive()}
        onCancel={() => setArchiveTarget(null)}
      />
    </EntityPageLayout>
  )
}
