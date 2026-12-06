import React, { useEffect, useMemo, useState } from 'react'
import {
  AlertTriangle,
  Archive,
  CalendarClock,
  Copy,
  Edit2,
  FolderGit2,
  Loader2,
  Play,
  Plus,
  RotateCcw,
  ShieldCheck,
  SlidersHorizontal,
} from 'lucide-react'
import { Button } from '@heroui/react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api, ApiError } from '../api/client'
import { queryKeys } from '../api/queryClient'
import { VIEWS } from '../constants'
import { useAuth } from '../context/AuthContext'
import { useData } from '../context/DataContext'
import { usePagination } from '../hooks/usePagination'
import { useTableSort } from '../hooks/useTableSort'
import { formatRelativeTime, formatUsd } from '../utils/format'
import { canUserContributeToProject } from '../utils/projects'
import {
  formatCountdownTo,
  getRoutineRunBadgeMeta,
  getSparkCellMeta,
  isRoutineFindingsAcknowledged,
  routineNeedsAttention,
} from '../utils/routines'
import { ActionMenu, type ActionMenuItem } from '../components/common/ActionMenu'
import { ConfirmDialog } from '../components/common/ConfirmDialog'
import { RuntimeIcon } from '../components/common/ProviderIcon'
import { SegmentedControl } from '../components/common/SegmentedControl'
import { ToggleSwitch } from '../components/common/ToggleSwitch'
import { Tooltip } from '../components/common/Tooltip'
import { RoutineDetail } from '../components/details/RoutineDetail'
import {
  EntityPageLayout,
  EntityTableCard,
  EntityTableHeaderRow,
  SortableTh,
} from '../components/layout/EntityPageLayout'
import { RoutineDrawer } from '../components/modals/RoutineDrawer'
import { RunNowModal } from '../components/modals/RunNowModal'
import type { Routine } from '../types'

type RoutineStatusTab = 'active' | 'attention' | 'paused' | 'archived' | 'all'
type RoutineSortKey = 'name' | 'agent' | 'next_run_at' | 'last_run_at' | 'total_cost'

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
  const [nowMs, setNowMs] = useState(() => Date.now())

  const [drawerOpen, setDrawerOpen] = useState(false)
  const [routineToEdit, setRoutineToEdit] = useState<Routine | null>(null)
  const [runModalTarget, setRunModalTarget] = useState<Routine | null>(null)

  const [triggeringId, setTriggeringId] = useState<string | null>(null)
  const [togglingId, setTogglingId] = useState<string | null>(null)
  const [restoringId, setRestoringId] = useState<string | null>(null)
  const [archiveTarget, setArchiveTarget] = useState<Routine | null>(null)
  const [isArchiving, setIsArchiving] = useState(false)
  const [bannerError, setBannerError] = useState<string | null>(null)

  useEffect(() => {
    const timer = window.setInterval(() => setNowMs(Date.now()), 5_000)
    return () => window.clearInterval(timer)
  }, [])

  // Support ?open=new URL shortcut
  useEffect(() => {
    if (activeDetailId === 'new') {
      setRoutineToEdit(null)
      setDrawerOpen(true)
    }
  }, [activeDetailId])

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
        canUserContributeToProject(user, p, projectMembersByProject[p.id] || [])
    )
  }, [user, selectedProjectObj, projects, projectMembersByProject])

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
        const ta = a.enabled && a.next_run_at ? new Date(a.next_run_at).getTime() : Number.MAX_SAFE_INTEGER
        const tb = b.enabled && b.next_run_at ? new Date(b.next_run_at).getTime() : Number.MAX_SAFE_INTEGER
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

  const { sortedItems, sortConfig, requestSort } =
    useTableSort<Routine, RoutineSortKey>({
      items: searchFiltered,
      initialKey: 'next_run_at',
      initialDirection: 'asc',
      customComparators,
    })

  const { paginatedItems, paginationProps, resetPage } = usePagination({
    items: sortedItems,
    initialPageSize: 25,
  })

  // Render Detail Inspector when /routines/:id is active
  if (activeDetailId && activeDetailId !== 'new') {
    return (
      <RoutineDetail
        routineId={activeDetailId}
        initialRunId={activeDetailTab}
      />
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

  const handleToggleEnabled = async (routine: Routine, nextEnabled: boolean) => {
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
      const created = await api.routines.create({
        project_id: routine.project_id,
        name: `${routine.name} (Copy)`,
        description: routine.description,
        enabled: false,
        agent_id: routine.agent_id,
        additional_skills: routine.additional_skills,
        additional_tools: routine.additional_tools,
        gitseed_mcp_mode: routine.gitseed_mcp_mode,
        seed_start_mode: routine.seed_start_mode,
        max_seeds_per_run: routine.max_seeds_per_run,
        workspace_mode: routine.workspace_mode,
        ref: routine.ref,
        skip_if_repo_unchanged: routine.skip_if_repo_unchanged,
        prompt: routine.prompt,
        input_schema: routine.input_schema,
        schedule_cron: routine.schedule_cron,
        timezone: routine.timezone,
        overlap_policy: routine.overlap_policy,
        timeout_minutes: routine.timeout_minutes,
        max_attempts: routine.max_attempts,
        max_cost_per_run: routine.max_cost_per_run,
        auto_pause_after_failures: routine.auto_pause_after_failures,
      })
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
              ? [{ id: 'archived' as const, label: 'Archived', count: counts.archived }]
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
              Schedule recurring sweeps, triage checks, or on-demand runbooks powered by your agents.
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
              paginatedItems.map((routine) => {
                const agent = agentById.get(routine.agent_id)
                const proj = routine.project_id
                  ? projectById.get(routine.project_id)
                  : null
                const canModify = canModifyRoutine(routine)
                const latestBadge = getRoutineRunBadgeMeta(
                  routine.last_run_status,
                  routine.last_outcome,
                  isRoutineFindingsAcknowledged(routine)
                )
                const autoPaused =
                  !routine.archived_at &&
                  !routine.enabled &&
                  routine.consecutive_failures > 0

                const menuItems: ActionMenuItem[] = [
                  {
                    label: 'Inspect History & Logs',
                    icon: <CalendarClock size={14} />,
                    onClick: () => navigateToDetail(VIEWS.ROUTINES, routine.id),
                  },
                ]

                if (canModify && !routine.archived_at) {
                  menuItems.push(
                    {
                      label: 'Run with custom options…',
                      icon: <SlidersHorizontal size={14} />,
                      onClick: () => setRunModalTarget(routine),
                    },
                    {
                      label: 'Edit Routine',
                      icon: <Edit2 size={14} />,
                      onClick: () => {
                        setRoutineToEdit(routine)
                        setDrawerOpen(true)
                      },
                    },
                    {
                      label: 'Duplicate',
                      icon: <Copy size={14} />,
                      onClick: () => void handleDuplicate(routine),
                    },
                    {
                      label: 'Archive Routine',
                      icon: <Archive size={14} />,
                      variant: 'danger',
                      dividerBefore: true,
                      onClick: () => setArchiveTarget(routine),
                    }
                  )
                } else if (canModify && routine.archived_at) {
                  menuItems.push(
                    {
                      label: 'Restore Routine',
                      icon: <RotateCcw size={14} />,
                      disabled: restoringId === routine.id,
                      onClick: () => void handleRestore(routine),
                    },
                    {
                      label: 'Duplicate',
                      icon: <Copy size={14} />,
                      onClick: () => void handleDuplicate(routine),
                    }
                  )
                }

                return (
                  <tr
                    key={routine.id}
                    onClick={() => navigateToDetail(VIEWS.ROUTINES, routine.id)}
                    className="hover:bg-zinc-50/90 dark:hover:bg-zinc-800/40 transition-colors cursor-pointer group"
                  >
                    {/* Routine Name & Badges */}
                    <td className="py-3.5 px-4 max-w-[290px]">
                      <div className="flex flex-col gap-1 min-w-0">
                        <div className="flex items-center gap-2 min-w-0">
                          <span className="font-semibold text-sm text-zinc-900 dark:text-zinc-100 group-hover:text-teal-600 dark:group-hover:text-teal-400 transition-colors truncate">
                            {routine.name}
                          </span>
                          {routine.archived_at && (
                            <span className="px-2 py-0.5 rounded-md text-xs font-semibold bg-zinc-100 dark:bg-zinc-800 text-zinc-500 dark:text-zinc-400 border border-zinc-200 dark:border-zinc-700/80 shrink-0">
                              Archived
                            </span>
                          )}
                          {autoPaused && (
                            <Tooltip content="Auto-paused after consecutive failures">
                              <AlertTriangle
                                size={13}
                                className="text-amber-500 shrink-0"
                              />
                            </Tooltip>
                          )}
                        </div>
                        <div className="flex items-center gap-1.5 flex-wrap text-xs text-zinc-500 dark:text-zinc-400">
                          {!selectedProject && (
                            <span className="inline-flex items-center gap-1 font-mono text-zinc-600 dark:text-zinc-300">
                              <FolderGit2 size={11} className="text-zinc-400" />
                              <span>{proj ? proj.slug : 'org-wide'}</span>
                            </span>
                          )}
                          {routine.gitseed_mcp_mode !== 'off' && (
                            <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-teal-500/10 text-teal-700 dark:text-teal-300 font-medium">
                              <ShieldCheck size={10} />
                              <span>MCP</span>
                            </span>
                          )}
                          {routine.input_schema.length > 0 && (
                            <span className="px-1.5 py-0.5 rounded bg-zinc-100 dark:bg-zinc-800 text-zinc-500 dark:text-zinc-400">
                              {routine.input_schema.length} param
                              {routine.input_schema.length === 1 ? '' : 's'}
                            </span>
                          )}
                        </div>
                      </div>
                    </td>

                    {/* Agent & Workspace Mode */}
                    <td className="py-3.5 px-4 whitespace-nowrap">
                      <div className="flex flex-col gap-0.5">
                        {agent ? (
                          <span className="inline-flex items-center gap-1.5 font-mono text-xs text-zinc-800 dark:text-zinc-200">
                            <RuntimeIcon runtime={agent.runtime} size={13} />
                            <span>@{agent.handle}</span>
                          </span>
                        ) : (
                          <span className="font-mono text-xs text-zinc-400">
                            {routine.agent_id}
                          </span>
                        )}
                        <span className="text-xs text-zinc-500 dark:text-zinc-400">
                          {routine.workspace_mode === 'no_repo'
                            ? 'No repo clone'
                            : routine.workspace_mode === 'branch_pr'
                              ? 'Branch & PR'
                              : 'Read-only clone'}
                        </span>
                      </div>
                    </td>

                    {/* Schedule Summary */}
                    <td className="py-3.5 px-4 max-w-[210px]">
                      <div className="flex flex-col gap-0.5 min-w-0">
                        <span className="text-xs font-medium text-zinc-700 dark:text-zinc-300 truncate">
                          {routine.schedule_summary}
                        </span>
                        {routine.schedule_cron && (
                          <span className="text-xs text-zinc-400 truncate">
                            {routine.timezone}
                          </span>
                        )}
                      </div>
                    </td>

                    {/* Next Run Live Countdown */}
                    <td className="py-3.5 px-4 whitespace-nowrap">
                      {routine.archived_at ? (
                        <span className="text-xs text-zinc-400">Archived</span>
                      ) : !routine.enabled ? (
                        <span className="text-xs font-medium text-zinc-400">
                          Paused
                        </span>
                      ) : routine.next_run_at ? (
                        <Tooltip
                          content={new Date(routine.next_run_at).toLocaleString()}
                        >
                          <div className="flex flex-col gap-0.5">
                            <span className="text-xs font-semibold font-mono text-teal-700 dark:text-teal-300 tabular-nums">
                              {formatCountdownTo(routine.next_run_at, nowMs)}
                            </span>
                            <span className="text-xs text-zinc-400 tabular-nums">
                              {new Date(routine.next_run_at).toLocaleTimeString([], {
                                hour: '2-digit',
                                minute: '2-digit',
                              })}
                            </span>
                          </div>
                        </Tooltip>
                      ) : (
                        <span className="text-xs text-zinc-400">On demand</span>
                      )}
                    </td>

                    {/* 7-Run Health Strip & Latest Outcome */}
                    <td
                      className="py-3.5 px-4 whitespace-nowrap"
                      onClick={(e) => e.stopPropagation()}
                    >
                      <div className="flex flex-col gap-1.5">
                        <div className="flex items-center gap-2">
                          <span
                            onClick={() =>
                              navigateToDetail(VIEWS.ROUTINES, routine.id)
                            }
                            className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-md text-xs font-semibold border cursor-pointer ${latestBadge.classes}`}
                          >
                            <span
                              className={`w-1.5 h-1.5 rounded-full ${latestBadge.dotClass}`}
                            />
                            <span>{latestBadge.label}</span>
                          </span>
                          {routine.last_run_at && (
                            <span className="text-xs font-mono text-zinc-400">
                              {formatRelativeTime(routine.last_run_at)}
                            </span>
                          )}
                        </div>

                        {routine.recent_runs.length > 0 && (
                          <div className="flex items-center gap-1">
                            {routine.recent_runs.map((rr) => {
                              const cell = getSparkCellMeta(rr)
                              return (
                                <Tooltip key={rr.id} content={cell.title}>
                                  <button
                                    type="button"
                                    onClick={() =>
                                      navigateToDetail(
                                        VIEWS.ROUTINES,
                                        routine.id,
                                        rr.id
                                      )
                                    }
                                    aria-label={cell.title}
                                    className={`w-2.5 h-3.5 rounded-[3px] ${cell.bgClass} opacity-85 hover:opacity-100 hover:scale-110 transition cursor-pointer`}
                                  />
                                </Tooltip>
                              )
                            })}
                          </div>
                        )}
                      </div>
                    </td>

                    {/* Total Spend */}
                    <td className="py-3.5 px-4 text-right whitespace-nowrap">
                      <div className="flex flex-col items-end gap-0.5">
                        <span className="text-xs font-mono font-semibold text-zinc-800 dark:text-zinc-200">
                          {formatUsd(routine.total_cost)}
                        </span>
                        <span className="text-xs text-zinc-400">
                          {routine.total_runs} run{routine.total_runs === 1 ? '' : 's'}
                        </span>
                      </div>
                    </td>

                    {/* Inline Actions: Run Now + Toggle + Overflow Menu */}
                    <td
                      className="py-3.5 px-4 text-right whitespace-nowrap"
                      onClick={(e) => e.stopPropagation()}
                    >
                      <div className="inline-flex items-center justify-end gap-2">
                        {canModify && !routine.archived_at && (
                          <>
                            {routine.active_run_id ? (
                              <button
                                type="button"
                                onClick={() =>
                                  navigateToDetail(
                                    VIEWS.ROUTINES,
                                    routine.id,
                                    routine.active_run_id || undefined
                                  )
                                }
                                className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-sky-500/15 text-sky-700 dark:text-sky-300 border border-sky-500/30 text-xs font-semibold cursor-pointer"
                              >
                                <Loader2 size={11} className="animate-spin" />
                                <span>Running</span>
                              </button>
                            ) : (
                              <Tooltip
                                content={
                                  routine.input_schema.length > 0
                                    ? 'Configure inputs & run now'
                                    : 'Run now'
                                }
                              >
                                <button
                                  type="button"
                                  disabled={triggeringId === routine.id}
                                  onClick={(e) => handleInlineRunNow(e, routine)}
                                  aria-label={`Run ${routine.name} now`}
                                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-teal-600/10 hover:bg-teal-600 text-teal-700 dark:text-teal-300 hover:text-white border border-teal-500/30 text-xs font-semibold transition cursor-pointer disabled:opacity-50"
                                >
                                  {triggeringId === routine.id ? (
                                    <Loader2 size={11} className="animate-spin" />
                                  ) : (
                                    <Play size={11} />
                                  )}
                                  <span>Run</span>
                                </button>
                              </Tooltip>
                            )}

                            <ToggleSwitch
                              size="sm"
                              checked={routine.enabled}
                              disabled={togglingId === routine.id}
                              onChange={(next) =>
                                void handleToggleEnabled(routine, next)
                              }
                              ariaLabel={
                                routine.enabled
                                  ? `Pause ${routine.name}`
                                  : `Enable ${routine.name}`
                              }
                            />
                          </>
                        )}

                        {canModify && Boolean(routine.archived_at) && (
                          <button
                            type="button"
                            disabled={restoringId === routine.id}
                            onClick={() => void handleRestore(routine)}
                            aria-label={`Restore ${routine.name}`}
                            className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-zinc-100 hover:bg-teal-600 dark:bg-zinc-800 dark:hover:bg-teal-600 text-zinc-700 dark:text-zinc-300 hover:text-white border border-zinc-200 dark:border-zinc-700 text-xs font-semibold transition cursor-pointer disabled:opacity-50"
                          >
                            {restoringId === routine.id ? (
                              <Loader2 size={11} className="animate-spin" />
                            ) : (
                              <RotateCcw size={11} />
                            )}
                            <span>Restore</span>
                          </button>
                        )}

                        <ActionMenu items={menuItems} />
                      </div>
                    </td>
                  </tr>
                )
              })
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
        onSaved={(saved) => {
          void invalidateRoutines()
          if (!routineToEdit) {
            navigateToDetail(VIEWS.ROUTINES, saved.id)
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
