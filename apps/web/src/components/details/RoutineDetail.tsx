import React, { useEffect, useMemo, useState } from 'react'
import {
  AlertTriangle,
  ArrowUpRight,
  Bot,
  CalendarClock,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  Edit2,
  ExternalLink,
  FileCode2,
  FolderGit2,
  GitBranch,
  GitCommit,
  Loader2,
  Play,
  RotateCcw,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Sprout,
  Square,
  SquareTerminal,
  Terminal,
} from 'lucide-react'
import { Button, Card } from '@heroui/react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api, ApiError } from '../../api/client'
import { queryKeys } from '../../api/queryClient'
import { VIEWS } from '../../constants'
import { useAuth } from '../../context/AuthContext'
import { useData } from '../../context/DataContext'
import {
  formatRelativeTime,
  formatTokens,
  formatUsd,
  stripAnsi,
} from '../../utils/format'
import { canUserContributeToProject } from '../../utils/projects'
import {
  formatCountdownTo,
  formatRunDuration,
  getRoutineRunBadgeMeta,
  getSeverityClasses,
  getSparkCellMeta,
  isRoutineRunActive,
} from '../../utils/routines'
import { MarkdownContent } from '../common/MarkdownContent'
import { PageBreadcrumb } from '../common/PageBreadcrumb'
import { RuntimeIcon } from '../common/ProviderIcon'
import { SegmentedControl } from '../common/SegmentedControl'
import { ToggleSwitch } from '../common/ToggleSwitch'
import { Tooltip } from '../common/Tooltip'
import { RoutineDrawer } from '../modals/RoutineDrawer'
import { RunNowModal } from '../modals/RunNowModal'
import type {
  Routine,
  RoutineFindingItem,
  RoutineRun,
  Seed,
} from '../../types'

export interface RoutineDetailProps {
  routineId: string
  initialRunId?: string | null
}

type RunHistoryFilter = 'all' | 'findings' | 'failed' | 'manual'

const WORKSPACE_LABELS: Record<Routine['workspace_mode'], string> = {
  no_repo: 'No Repo Clone',
  read_only: 'Read-Only Clone',
  branch_pr: 'Branch & PR',
}

const MCP_MODE_LABELS: Record<Routine['gitseed_mcp_mode'], string> = {
  inherit: 'GitSeed MCP: Agent Default',
  off: 'GitSeed MCP: Off',
  read_only: 'GitSeed MCP: Read-Only',
  triage_write: 'GitSeed MCP: Triage & Seed Write',
}

const SEED_START_LABELS: Record<Routine['seed_start_mode'], string> = {
  staged: 'Seeds: Staged',
  auto_start: 'Seeds: Auto-Start',
  inherit_project: 'Seeds: Project Default',
}

export const RoutineDetail: React.FC<RoutineDetailProps> = ({
  routineId,
  initialRunId = null,
}) => {
  const { user } = useAuth()
  const {
    agents,
    projects,
    projectMembersByProject,
    allSeeds,
    users,
    setActiveView,
    navigateToDetail,
    refreshData,
  } = useData()
  const queryClient = useQueryClient()

  const [nowMs, setNowMs] = useState(() => Date.now())
  const [historyFilter, setHistoryFilter] = useState<RunHistoryFilter>('all')
  const [selectedRunId, setSelectedRunId] = useState<string | null>(initialRunId)
  const [editDrawerOpen, setEditDrawerOpen] = useState(false)
  const [runModalOpen, setRunModalOpen] = useState(false)
  const [logsExpanded, setLogsExpanded] = useState(false)
  const [promptExpanded, setPromptExpanded] = useState(false)

  const [isTriggering, setIsTriggering] = useState(false)
  const [isCancelling, setIsCancelling] = useState(false)
  const [isTogglingEnabled, setIsTogglingEnabled] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)

  const [promotingKey, setPromotingKey] = useState<string | null>(null)
  const [plantedSeedsByKey, setPlantedSeedsByKey] = useState<Record<string, Seed>>({})
  const [startingSessionKey, setStartingSessionKey] = useState<string | null>(null)

  useEffect(() => {
    const timer = window.setInterval(() => setNowMs(Date.now()), 5_000)
    return () => window.clearInterval(timer)
  }, [])

  useEffect(() => {
    if (initialRunId) {
      setSelectedRunId(initialRunId)
    }
  }, [initialRunId])

  const {
    data: routine,
    isLoading: isRoutineLoading,
    error: routineError,
  } = useQuery({
    queryKey: queryKeys.routineDetail(routineId),
    queryFn: () => api.routines.get(routineId),
    refetchInterval: (query) => {
      const r = query.state.data
      return r?.active_run_id ? 3_000 : 15_000
    },
  })

  const { data: runs = [], isLoading: isRunsLoading } = useQuery({
    queryKey: queryKeys.routineRuns(routineId),
    queryFn: () => api.routines.listRuns(routineId, { limit: 60 }),
    enabled: Boolean(routine),
    refetchInterval: (query) => {
      const list = query.state.data || []
      const hasActive = list.some((r) => isRoutineRunActive(r.status))
      return hasActive ? 3_000 : 15_000
    },
  })

  const filteredRuns = useMemo(() => {
    switch (historyFilter) {
      case 'findings':
        return runs.filter(
          (r) =>
            r.outcome === 'findings' ||
            r.outcome === 'action_taken' ||
            (r.output?.findings?.length ?? 0) > 0 ||
            (r.output?.proposed_seeds?.length ?? 0) > 0
        )
      case 'failed':
        return runs.filter(
          (r) => r.status === 'failed' || r.status === 'timed_out'
        )
      case 'manual':
        return runs.filter((r) => r.trigger === 'manual' || r.trigger === 'api')
      case 'all':
      default:
        return runs
    }
  }, [runs, historyFilter])

  // Auto-select latest run when runs load or if selected run disappears from filter
  useEffect(() => {
    if (filteredRuns.length === 0) return
    if (!selectedRunId || !filteredRuns.some((r) => r.id === selectedRunId)) {
      setSelectedRunId(filteredRuns[0].id)
    }
  }, [filteredRuns, selectedRunId])

  const selectedRun: RoutineRun | null = useMemo(() => {
    if (!selectedRunId) return filteredRuns[0] || runs[0] || null
    return runs.find((r) => r.id === selectedRunId) || filteredRuns[0] || null
  }, [runs, filteredRuns, selectedRunId])

  const isSelectedRunActive = isRoutineRunActive(selectedRun?.status)

  // Auto-open logs while a run is actively executing and has no markdown summary yet
  useEffect(() => {
    if (isSelectedRunActive && !selectedRun?.summary_markdown) {
      setLogsExpanded(true)
    }
  }, [isSelectedRunActive, selectedRun?.id, selectedRun?.summary_markdown])

  const { data: runLogs } = useQuery({
    queryKey: queryKeys.routineRunLogs(selectedRun?.id || 'none'),
    queryFn: () => api.routines.getRunLogs(selectedRun!.id, 6000),
    enabled: Boolean(selectedRun && (logsExpanded || isSelectedRunActive)),
    refetchInterval: isSelectedRunActive ? 2_500 : false,
  })

  const project = useMemo(
    () =>
      routine?.project_id
        ? projects.find((p) => p.id === routine.project_id) || null
        : null,
    [projects, routine?.project_id]
  )

  const canModify = useMemo(() => {
    if (!user || !routine) return false
    if (user.org_role === 'admin') return true
    if (!routine.project_id || !project) return false
    const members = projectMembersByProject[project.id] || []
    return canUserContributeToProject(user, project, members)
  }, [user, routine, project, projectMembersByProject])

  const assignedAgent = useMemo(
    () =>
      routine ? agents.find((a) => a.id === routine.agent_id) || null : null,
    [agents, routine]
  )

  const runAgent = useMemo(
    () =>
      selectedRun
        ? agents.find((a) => a.id === selectedRun.agent_id) || assignedAgent
        : assignedAgent,
    [agents, selectedRun, assignedAgent]
  )

  const triggeredByUser = useMemo(() => {
    if (!selectedRun?.triggered_by) return null
    return users.find((u) => u.id === selectedRun.triggered_by) || null
  }, [users, selectedRun?.triggered_by])

  const activeRun = useMemo(
    () => runs.find((r) => isRoutineRunActive(r.status)) || null,
    [runs]
  )

  const passRateStats = useMemo(() => {
    const finished = runs.filter(
      (r) =>
        r.status === 'succeeded' ||
        r.status === 'failed' ||
        r.status === 'timed_out'
    )
    if (finished.length === 0) return null
    const passed = finished.filter((r) => r.status === 'succeeded').length
    return {
      pct: Math.round((passed / finished.length) * 100),
      passed,
      total: finished.length,
    }
  }, [runs])

  const invalidateRoutineData = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['routines'] }),
      queryClient.invalidateQueries({ queryKey: queryKeys.routineDetail(routineId) }),
      queryClient.invalidateQueries({ queryKey: queryKeys.routineRuns(routineId) }),
    ])
  }

  const handleToggleEnabled = async (nextEnabled: boolean) => {
    if (!routine || isTogglingEnabled) return
    setIsTogglingEnabled(true)
    setActionError(null)
    try {
      await api.routines.update(routine.id, { enabled: nextEnabled })
      await invalidateRoutineData()
    } catch (err) {
      setActionError(
        err instanceof ApiError ? err.detail : 'Failed to update routine state'
      )
    } finally {
      setIsTogglingEnabled(false)
    }
  }

  const handleQuickRunNow = async () => {
    if (!routine || isTriggering) return
    if ((routine.input_schema || []).length > 0) {
      setRunModalOpen(true)
      return
    }
    setIsTriggering(true)
    setActionError(null)
    try {
      const created = await api.routines.runNow(routine.id, {})
      setHistoryFilter('all')
      setSelectedRunId(created.id)
      await invalidateRoutineData()
    } catch (err) {
      setActionError(
        err instanceof ApiError ? err.detail : 'Failed to trigger routine run'
      )
    } finally {
      setIsTriggering(false)
    }
  }

  const handleCancelRun = async (runId: string) => {
    if (isCancelling) return
    setIsCancelling(true)
    setActionError(null)
    try {
      await api.routines.cancelRun(runId)
      await invalidateRoutineData()
    } catch (err) {
      setActionError(
        err instanceof ApiError ? err.detail : 'Failed to cancel routine run'
      )
    } finally {
      setIsCancelling(false)
    }
  }

  const resolveTargetProjectId = (): string | null => {
    if (routine?.project_id) return routine.project_id
    const activeProjs = projects.filter((p) => !p.archived_at)
    return activeProjs[0]?.id || null
  }

  const handlePlantSeed = async (
    key: string,
    payload: {
      title: string
      description: string
      staged: boolean
    }
  ) => {
    if (!selectedRun || promotingKey) return
    const targetPid = resolveTargetProjectId()
    if (!targetPid) {
      setActionError('Create or select an active project before planting a Seed.')
      return
    }
    setPromotingKey(key)
    setActionError(null)
    try {
      const seed = await api.routines.promoteSeed(selectedRun.id, {
        project_id: targetPid,
        title: payload.title,
        description: payload.description,
        tags: ['routine', routine?.slug || 'scheduled'].slice(0, 4),
        staged: payload.staged,
      })
      setPlantedSeedsByKey((prev) => ({ ...prev, [key]: seed }))
      await Promise.all([invalidateRoutineData(), refreshData()])
    } catch (err) {
      setActionError(
        err instanceof ApiError ? err.detail : 'Failed to plant Seed from finding'
      )
    } finally {
      setPromotingKey(null)
    }
  }

  const handleInvestigateInSession = async (
    key: string,
    finding: RoutineFindingItem
  ) => {
    if (!routine || !selectedRun || startingSessionKey) return
    const targetPid = resolveTargetProjectId()
    if (!targetPid) {
      setActionError('An active project is required to open an interactive session.')
      return
    }
    setStartingSessionKey(key)
    setActionError(null)
    try {
      const promptLines = [
        `Investigate this finding reported by routine "${routine.name}" (run ${selectedRun.id}):`,
        '',
        `**Title**: ${finding.title}`,
        `**Severity**: ${finding.severity.toUpperCase()}`,
        ...(finding.file_path ? [`**File**: \`${finding.file_path}\``] : []),
        ...(finding.detail ? ['', finding.detail] : []),
        '',
        'Inspect the relevant code, verify root cause, and propose a concrete fix.',
      ]
      const session = await api.projects.createAgentSession(targetPid, {
        agent_id: selectedRun.agent_id || routine.agent_id,
        ref: selectedRun.ref || routine.ref || null,
        title: `Investigate: ${finding.title}`.slice(0, 100),
        initial_prompt: promptLines.join('\n'),
        is_saved: true,
      })
      navigateToDetail(VIEWS.SESSIONS, 'chat', session.id)
    } catch (err) {
      setActionError(
        err instanceof ApiError
          ? err.detail
          : 'Failed to launch interactive investigation session'
      )
    } finally {
      setStartingSessionKey(null)
    }
  }

  if (isRoutineLoading) {
    return (
      <div className="py-20 flex items-center justify-center gap-2.5 text-sm text-zinc-500 dark:text-zinc-400">
        <Loader2 size={16} className="animate-spin text-teal-500" />
        <span>Loading routine…</span>
      </div>
    )
  }

  if (routineError || !routine) {
    return (
      <Card className="p-10 text-center rounded-2xl border border-zinc-200/80 dark:border-zinc-700/80 bg-white/88 dark:bg-zinc-900/88">
        <p className="text-sm font-semibold text-zinc-800 dark:text-zinc-200">
          Routine not found or you do not have access.
        </p>
        <div className="mt-4">
          <Button
            size="sm"
            variant="secondary"
            onPress={() => setActiveView(VIEWS.ROUTINES)}
          >
            Back to Routines
          </Button>
        </div>
      </Card>
    )
  }

  const latestBadge = getRoutineRunBadgeMeta(
    routine.last_run_status,
    routine.last_outcome
  )
  const autoPaused =
    !routine.archived_at && !routine.enabled && routine.consecutive_failures > 0
  const defaultPlantStaged = routine.seed_start_mode !== 'auto_start'

  const findingsList = selectedRun?.output?.findings || []
  const proposedSeeds = selectedRun?.output?.proposed_seeds || []
  const createdSeedIds = selectedRun?.output?.created_seed_ids || []
  const carryoverNote =
    typeof selectedRun?.output?.carryover_note === 'string' &&
    selectedRun.output.carryover_note.trim()
      ? selectedRun.output.carryover_note.trim()
      : null

  return (
    <div className="flex flex-col gap-5 pb-16">
      {/* Top Header */}
      <div className="flex flex-col lg:flex-row lg:items-start justify-between gap-4">
        <div className="min-w-0 flex-1">
          <PageBreadcrumb
            project={project}
            hideProject={!project}
            items={[
              {
                label: 'Routines',
                onClick: () => setActiveView(VIEWS.ROUTINES),
              },
            ]}
            currentLabel={routine.name}
            className="mb-1.5"
          />

          <div className="flex items-center gap-2.5 flex-wrap">
            <h2 className="text-2xl font-extrabold tracking-tight font-heading text-zinc-900 dark:text-zinc-100">
              {routine.name}
            </h2>
            {routine.archived_at ? (
              <span className="px-2 py-0.5 rounded-full text-xs font-semibold bg-zinc-200 dark:bg-zinc-800 text-zinc-600 dark:text-zinc-300 border border-zinc-300 dark:border-zinc-700">
                Archived
              </span>
            ) : routine.enabled ? (
              <span className="px-2 py-0.5 rounded-full text-xs font-semibold bg-emerald-500/12 text-emerald-700 dark:text-emerald-300 border border-emerald-500/25">
                Active
              </span>
            ) : (
              <span className="px-2 py-0.5 rounded-full text-xs font-semibold bg-zinc-200/80 dark:bg-zinc-800 text-zinc-600 dark:text-zinc-400 border border-zinc-300/80 dark:border-zinc-700">
                Paused
              </span>
            )}
            <span className="font-mono text-xs text-zinc-400 dark:text-zinc-500">
              {routine.slug}
            </span>
          </div>

          {routine.description && (
            <p className="text-xs sm:text-sm text-zinc-600 dark:text-zinc-400 mt-1 max-w-3xl">
              {routine.description}
            </p>
          )}

          {/* Metadata Pills */}
          <div className="flex items-center gap-2 flex-wrap mt-2.5 text-xs">
            {project ? (
              <button
                type="button"
                onClick={() =>
                  navigateToDetail(VIEWS.PROJECTS, project.slug || project.id)
                }
                className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-zinc-100 dark:bg-zinc-800/90 border border-zinc-200/80 dark:border-zinc-700/80 text-zinc-700 dark:text-zinc-300 hover:border-teal-500/40 cursor-pointer transition"
              >
                <FolderGit2 size={12} className="text-teal-500" />
                <span className="font-mono font-semibold">{project.slug}</span>
              </button>
            ) : (
              <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-zinc-100 dark:bg-zinc-800/90 border border-zinc-200/80 dark:border-zinc-700/80 text-zinc-600 dark:text-zinc-300 font-medium">
                Organization-wide
              </span>
            )}

            {assignedAgent && (
              <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-zinc-100 dark:bg-zinc-800/90 border border-zinc-200/80 dark:border-zinc-700/80 text-zinc-700 dark:text-zinc-200 font-mono">
                <RuntimeIcon runtime={assignedAgent.runtime} size={12} />
                <span>@{assignedAgent.handle}</span>
              </span>
            )}

            <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-zinc-100 dark:bg-zinc-800/90 border border-zinc-200/80 dark:border-zinc-700/80 text-zinc-600 dark:text-zinc-300">
              {WORKSPACE_LABELS[routine.workspace_mode]}
              {routine.ref ? ` (${routine.ref})` : ''}
            </span>

            <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-teal-500/10 border border-teal-500/25 text-teal-700 dark:text-teal-300 font-medium">
              <ShieldCheck size={12} />
              <span>{MCP_MODE_LABELS[routine.gitseed_mcp_mode]}</span>
            </span>

            {(routine.gitseed_mcp_mode === 'triage_write' ||
              routine.gitseed_mcp_mode === 'inherit') && (
              <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-zinc-100 dark:bg-zinc-800/90 border border-zinc-200/80 dark:border-zinc-700/80 text-zinc-600 dark:text-zinc-300">
                <Sprout size={12} className="text-teal-500" />
                <span>{SEED_START_LABELS[routine.seed_start_mode]}</span>
              </span>
            )}
          </div>
        </div>

        {/* Action Controls */}
        {canModify && !routine.archived_at && (
          <div className="flex items-center gap-2.5 flex-wrap shrink-0">
            <div className="flex items-center gap-2 px-3 py-1.5 rounded-xl bg-white/88 dark:bg-zinc-900/88 border border-zinc-200/80 dark:border-zinc-700/80">
              <ToggleSwitch
                size="sm"
                checked={routine.enabled}
                disabled={isTogglingEnabled}
                onChange={handleToggleEnabled}
                ariaLabel={routine.enabled ? 'Pause routine' : 'Enable routine'}
              />
              <span className="text-xs font-semibold text-zinc-700 dark:text-zinc-300">
                {routine.enabled ? 'Enabled' : 'Paused'}
              </span>
            </div>

            <Button
              size="sm"
              variant="secondary"
              onPress={() => setEditDrawerOpen(true)}
              className="rounded-xl text-xs font-semibold inline-flex items-center gap-1.5 cursor-pointer"
            >
              <Edit2 size={13} />
              <span>Edit</span>
            </Button>

            {activeRun ? (
              <Button
                size="sm"
                variant="danger"
                isDisabled={isCancelling}
                onPress={() => handleCancelRun(activeRun.id)}
                className="rounded-xl text-xs font-semibold inline-flex items-center gap-1.5 cursor-pointer"
              >
                {isCancelling ? (
                  <Loader2 size={13} className="animate-spin" />
                ) : (
                  <Square size={12} />
                )}
                <span>Stop Active Run</span>
              </Button>
            ) : (
              <div className="inline-flex items-center gap-1">
                <Button
                  size="sm"
                  variant="primary"
                  isDisabled={isTriggering}
                  onPress={handleQuickRunNow}
                  className="bg-teal-600 hover:bg-teal-500 text-white rounded-xl text-xs font-semibold px-3.5 inline-flex items-center gap-1.5 shadow-md shadow-teal-600/20 cursor-pointer"
                >
                  {isTriggering ? (
                    <Loader2 size={13} className="animate-spin" />
                  ) : (
                    <Play size={13} />
                  )}
                  <span>Run now</span>
                </Button>
                {(routine.input_schema.length === 0 &&
                  routine.project_id &&
                  routine.workspace_mode !== 'no_repo') && (
                  <Tooltip content="Run with branch / ref override">
                    <Button
                      size="sm"
                      variant="secondary"
                      isIconOnly
                      onPress={() => setRunModalOpen(true)}
                      aria-label="Run with custom options"
                      className="rounded-xl cursor-pointer"
                    >
                      <SlidersHorizontal size={13} />
                    </Button>
                  </Tooltip>
                )}
              </div>
            )}
          </div>
        )}
      </div>

      {actionError && (
        <div className="p-3.5 rounded-xl bg-rose-500/10 border border-rose-500/30 text-xs text-rose-700 dark:text-rose-300 font-medium flex items-center justify-between gap-3">
          <span>{actionError}</span>
          <button
            type="button"
            onClick={() => setActionError(null)}
            className="text-rose-500 hover:underline shrink-0 cursor-pointer"
          >
            Dismiss
          </button>
        </div>
      )}

      {autoPaused && (
        <div className="p-4 rounded-2xl bg-amber-500/10 border border-amber-500/30 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="flex items-start gap-2.5 text-xs text-amber-800 dark:text-amber-200">
            <AlertTriangle size={16} className="text-amber-500 shrink-0 mt-0.5" />
            <div>
              <p className="font-semibold">
                Auto-paused after {routine.consecutive_failures} consecutive failed run
                {routine.consecutive_failures === 1 ? '' : 's'}
              </p>
              <p className="text-amber-700/90 dark:text-amber-300/80 mt-0.5">
                Inspect the failure logs below, then resume the schedule when ready.
              </p>
            </div>
          </div>
          {canModify && (
            <Button
              size="sm"
              variant="secondary"
              onPress={() => handleToggleEnabled(true)}
              className="rounded-xl text-xs font-semibold shrink-0 inline-flex items-center gap-1.5 cursor-pointer"
            >
              <RotateCcw size={13} />
              <span>Resume Schedule</span>
            </Button>
          )}
        </div>
      )}

      {/* Top 3-Card At-a-Glance KPI Strip */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        {/* Card 1: Next Run & Schedule */}
        <Card className="p-4 rounded-2xl border border-zinc-200/80 dark:border-zinc-700/80 bg-white/88 dark:bg-zinc-900/88 backdrop-blur-xl shadow-xs">
          <div className="flex items-center justify-between text-xs text-zinc-500 dark:text-zinc-400 font-semibold uppercase tracking-wider">
            <span>Next Scheduled Run</span>
            <CalendarClock size={14} className="text-teal-500" />
          </div>
          <div className="mt-2 flex items-baseline gap-2">
            <span className="text-xl font-extrabold font-heading text-zinc-900 dark:text-zinc-100 tabular-nums">
              {routine.archived_at
                ? 'Archived'
                : !routine.enabled
                  ? 'Paused'
                  : routine.schedule_cron
                    ? formatCountdownTo(routine.next_run_at, nowMs)
                    : 'Manual only'}
            </span>
            {routine.enabled && routine.next_run_at && (
              <span className="text-xs font-mono text-zinc-500 dark:text-zinc-400 truncate">
                {new Date(routine.next_run_at).toLocaleString([], {
                  month: 'short',
                  day: 'numeric',
                  hour: '2-digit',
                  minute: '2-digit',
                })}
              </span>
            )}
          </div>
          <p className="text-xs text-zinc-500 dark:text-zinc-400 mt-1.5 truncate">
            {routine.schedule_summary}
            {routine.schedule_cron ? ` · ${routine.timezone}` : ''}
          </p>
        </Card>

        {/* Card 2: Latest Outcome */}
        <Card className="p-4 rounded-2xl border border-zinc-200/80 dark:border-zinc-700/80 bg-white/88 dark:bg-zinc-900/88 backdrop-blur-xl shadow-xs">
          <div className="flex items-center justify-between text-xs text-zinc-500 dark:text-zinc-400 font-semibold uppercase tracking-wider">
            <span>Latest Outcome</span>
            <Clock size={14} className="text-zinc-400" />
          </div>
          <div className="mt-2 flex items-center gap-2.5">
            <span
              className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-semibold border ${latestBadge.classes}`}
            >
              <span className={`w-1.5 h-1.5 rounded-full ${latestBadge.dotClass}`} />
              <span>{latestBadge.label}</span>
            </span>
            {routine.last_run_at && (
              <span className="text-xs font-mono text-zinc-500 dark:text-zinc-400">
                {formatRelativeTime(routine.last_run_at)}
              </span>
            )}
          </div>
          <p className="text-xs text-zinc-500 dark:text-zinc-400 mt-1.5 truncate">
            {routine.skip_if_repo_unchanged && routine.workspace_mode !== 'no_repo'
              ? 'Skips $0.00 when repo HEAD is unchanged'
              : `Overlap policy: ${routine.overlap_policy.replace('_', ' ')}`}
          </p>
        </Card>

        {/* Card 3: Health & Spend */}
        <Card className="p-4 rounded-2xl border border-zinc-200/80 dark:border-zinc-700/80 bg-white/88 dark:bg-zinc-900/88 backdrop-blur-xl shadow-xs">
          <div className="flex items-center justify-between text-xs text-zinc-500 dark:text-zinc-400 font-semibold uppercase tracking-wider">
            <span>Health & Total Spend</span>
            <span className="font-mono text-zinc-700 dark:text-zinc-200">
              {formatUsd(routine.total_cost)}
            </span>
          </div>
          <div className="mt-2.5 flex items-center justify-between gap-3">
            <div className="flex items-center gap-1">
              {routine.recent_runs.length === 0 ? (
                <span className="text-xs text-zinc-400">No runs yet</span>
              ) : (
                routine.recent_runs.map((rr) => {
                  const cell = getSparkCellMeta(rr)
                  const isSelected = selectedRun?.id === rr.id
                  return (
                    <Tooltip key={rr.id} content={cell.title}>
                      <button
                        type="button"
                        onClick={() => {
                          setHistoryFilter('all')
                          setSelectedRunId(rr.id)
                        }}
                        aria-label={cell.title}
                        className={`w-3 h-5 rounded-sm transition cursor-pointer ${cell.bgClass} ${
                          isSelected
                            ? 'ring-2 ring-offset-1 ring-teal-500 dark:ring-offset-zinc-900'
                            : 'opacity-85 hover:opacity-100'
                        }`}
                      />
                    </Tooltip>
                  )
                })
              )}
            </div>
            <span className="text-xs font-mono text-zinc-600 dark:text-zinc-300">
              {passRateStats ? `${passRateStats.pct}% pass` : '—'}
            </span>
          </div>
          <p className="text-xs text-zinc-500 dark:text-zinc-400 mt-1.5 truncate">
            {routine.total_runs} total run{routine.total_runs === 1 ? '' : 's'}
            {routine.max_cost_per_run
              ? ` · Cap ${formatUsd(routine.max_cost_per_run)}/run`
              : ''}
          </p>
        </Card>
      </div>

      {/* Master-Detail Run History & Inspector */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
        {/* Left Pane: Run History List */}
        <Card className="lg:col-span-4 p-3.5 rounded-2xl border border-zinc-200/80 dark:border-zinc-700/80 bg-white/88 dark:bg-zinc-900/88 backdrop-blur-xl shadow-xs flex flex-col gap-3">
          <div className="flex items-center justify-between gap-2 px-1">
            <h3 className="text-sm font-bold font-heading text-zinc-900 dark:text-zinc-100">
              Run History
            </h3>
            <span className="text-xs font-mono text-zinc-400">
              {filteredRuns.length}
            </span>
          </div>

          <SegmentedControl<RunHistoryFilter>
            selectedId={historyFilter}
            onSelect={setHistoryFilter}
            className="w-full"
            ariaLabel="Filter routine runs"
            items={[
              { id: 'all', label: 'All' },
              { id: 'findings', label: 'Findings' },
              { id: 'failed', label: 'Failed' },
              { id: 'manual', label: 'Manual' },
            ]}
          />

          {isRunsLoading ? (
            <div className="py-10 flex items-center justify-center gap-2 text-xs text-zinc-400">
              <Loader2 size={14} className="animate-spin" />
              <span>Loading runs…</span>
            </div>
          ) : filteredRuns.length === 0 ? (
            <div className="py-10 text-center px-3">
              <p className="text-xs font-medium text-zinc-500 dark:text-zinc-400">
                {runs.length === 0
                  ? 'No executions recorded yet.'
                  : 'No runs match this filter.'}
              </p>
              {runs.length === 0 && canModify && !routine.archived_at && (
                <Button
                  size="sm"
                  variant="secondary"
                  onPress={handleQuickRunNow}
                  className="mt-3 rounded-xl text-xs font-semibold inline-flex items-center gap-1.5 cursor-pointer"
                >
                  <Play size={12} />
                  <span>Trigger First Run</span>
                </Button>
              )}
            </div>
          ) : (
            <div className="flex flex-col gap-1 max-h-[620px] overflow-y-auto pr-0.5">
              {filteredRuns.map((r) => {
                const badge = getRoutineRunBadgeMeta(r.status, r.outcome)
                const isSelected = selectedRun?.id === r.id
                const findingsCount = r.output?.findings?.length ?? 0
                return (
                  <button
                    key={r.id}
                    type="button"
                    onClick={() => setSelectedRunId(r.id)}
                    className={`w-full text-left p-2.5 rounded-xl border transition cursor-pointer flex flex-col gap-1.5 ${
                      isSelected
                        ? 'bg-teal-500/8 dark:bg-teal-500/12 border-teal-500/40 shadow-2xs'
                        : 'bg-transparent border-transparent hover:bg-zinc-100/80 dark:hover:bg-zinc-800/60'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span
                        className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[11px] font-semibold border ${badge.classes}`}
                      >
                        <span className={`w-1.5 h-1.5 rounded-full ${badge.dotClass}`} />
                        <span>{badge.label}</span>
                      </span>
                      <span className="text-[11px] font-mono text-zinc-400">
                        {formatRelativeTime(r.started_at || r.created_at)}
                      </span>
                    </div>

                    <div className="flex items-center justify-between gap-2 text-[11px] text-zinc-500 dark:text-zinc-400 font-mono">
                      <span className="truncate">
                        {r.trigger === 'manual'
                          ? 'Manual'
                          : r.trigger === 'api'
                            ? 'API'
                            : 'Scheduled'}
                        {' · '}
                        {formatRunDuration(r.started_at, r.finished_at, nowMs)}
                      </span>
                      <div className="flex items-center gap-2 shrink-0">
                        {findingsCount > 0 && (
                          <span className="text-amber-600 dark:text-amber-400 font-semibold">
                            {findingsCount} finding{findingsCount === 1 ? '' : 's'}
                          </span>
                        )}
                        <span>{formatUsd(r.cost)}</span>
                      </div>
                    </div>
                  </button>
                )
              })}
            </div>
          )}
        </Card>

        {/* Right Pane: Selected Run Deep Inspector */}
        <div className="lg:col-span-8 flex flex-col gap-4 min-w-0">
          {selectedRun ? (
            <Card className="p-5 rounded-2xl border border-zinc-200/80 dark:border-zinc-700/80 bg-white/88 dark:bg-zinc-900/88 backdrop-blur-xl shadow-xs flex flex-col gap-4">
              {/* Run Header */}
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-3.5 border-b border-zinc-200/70 dark:border-zinc-800">
                <div className="flex flex-col gap-1 min-w-0">
                  <div className="flex items-center gap-2 flex-wrap">
                    {(() => {
                      const b = getRoutineRunBadgeMeta(
                        selectedRun.status,
                        selectedRun.outcome
                      )
                      return (
                        <span
                          className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold border ${b.classes}`}
                        >
                          <span className={`w-1.5 h-1.5 rounded-full ${b.dotClass}`} />
                          <span>{b.label}</span>
                        </span>
                      )
                    })()}
                    <span className="font-mono text-xs text-zinc-500 dark:text-zinc-400">
                      {selectedRun.id}
                    </span>
                    {selectedRun.attempt > 1 && (
                      <span className="px-1.5 py-0.5 rounded bg-zinc-100 dark:bg-zinc-800 text-[11px] font-mono text-zinc-600 dark:text-zinc-300">
                        Attempt #{selectedRun.attempt}
                      </span>
                    )}
                  </div>

                  <div className="flex items-center gap-2 flex-wrap text-xs text-zinc-500 dark:text-zinc-400 mt-0.5">
                    {runAgent && (
                      <span className="inline-flex items-center gap-1 font-mono text-teal-700 dark:text-teal-300">
                        <RuntimeIcon runtime={selectedRun.runtime} size={12} />
                        <span>@{runAgent.handle}</span>
                      </span>
                    )}
                    {selectedRun.model && (
                      <>
                        <span>·</span>
                        <span className="font-mono">{selectedRun.model}</span>
                      </>
                    )}
                    <span>·</span>
                    <span>
                      {selectedRun.trigger === 'manual'
                        ? `Manual${
                            triggeredByUser
                              ? ` by ${
                                  triggeredByUser.preferred_name ||
                                  triggeredByUser.name ||
                                  triggeredByUser.email
                                }`
                              : ''
                          }`
                        : selectedRun.trigger === 'api'
                          ? 'API trigger'
                          : 'Scheduled cron'}
                    </span>
                    {selectedRun.ref && (
                      <>
                        <span>·</span>
                        <span className="inline-flex items-center gap-1 font-mono">
                          <GitBranch size={11} />
                          {selectedRun.ref}
                        </span>
                      </>
                    )}
                  </div>
                </div>

                <div className="flex items-center gap-3 text-xs font-mono text-zinc-600 dark:text-zinc-300 shrink-0">
                  <div className="flex flex-col items-end">
                    <span className="font-semibold text-zinc-900 dark:text-zinc-100">
                      {formatUsd(selectedRun.cost)}
                    </span>
                    <span className="text-[11px] text-zinc-400">
                      {formatTokens(
                        (selectedRun.input_tokens || 0) +
                          (selectedRun.output_tokens || 0)
                      )}{' '}
                      tok ·{' '}
                      {formatRunDuration(
                        selectedRun.started_at,
                        selectedRun.finished_at,
                        nowMs
                      )}
                    </span>
                  </div>
                  {isSelectedRunActive && canModify && (
                    <Button
                      size="sm"
                      variant="danger"
                      isDisabled={isCancelling}
                      onPress={() => handleCancelRun(selectedRun.id)}
                      className="rounded-xl text-xs font-semibold cursor-pointer"
                    >
                      Stop
                    </Button>
                  )}
                </div>
              </div>

              {/* Parameterized Inputs Used */}
              {Object.keys(selectedRun.inputs || {}).length > 0 && (
                <div className="flex items-center gap-2 flex-wrap px-3 py-2 rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200/70 dark:border-zinc-700/60 text-xs">
                  <span className="font-semibold text-zinc-500 dark:text-zinc-400">
                    Inputs:
                  </span>
                  {Object.entries(selectedRun.inputs).map(([k, v]) => (
                    <span
                      key={k}
                      className="px-2 py-0.5 rounded-md bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700 font-mono text-[11px]"
                    >
                      {k}={String(v)}
                    </span>
                  ))}
                </div>
              )}

              {/* Error Banner */}
              {selectedRun.error && (
                <div className="p-3.5 rounded-xl bg-rose-500/10 border border-rose-500/30 text-xs text-rose-700 dark:text-rose-300 font-mono whitespace-pre-wrap">
                  {selectedRun.error}
                </div>
              )}

              {/* Branch / Commit / PR Output Strip */}
              {(selectedRun.output?.branch_name ||
                selectedRun.output?.commit_sha ||
                selectedRun.output?.pull_request_url) && (
                <div className="p-3 rounded-xl bg-teal-500/8 border border-teal-500/25 flex items-center justify-between gap-3 flex-wrap text-xs">
                  <div className="flex items-center gap-3 flex-wrap font-mono text-zinc-700 dark:text-zinc-200">
                    {selectedRun.output.branch_name && (
                      <span className="inline-flex items-center gap-1.5">
                        <GitBranch size={13} className="text-teal-500" />
                        <span>{selectedRun.output.branch_name}</span>
                      </span>
                    )}
                    {selectedRun.output.commit_sha && (
                      <span className="inline-flex items-center gap-1 text-zinc-500">
                        <GitCommit size={13} />
                        <span>{selectedRun.output.commit_sha.slice(0, 8)}</span>
                      </span>
                    )}
                  </div>
                  {selectedRun.output.pull_request_url && (
                    <a
                      href={selectedRun.output.pull_request_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 font-semibold text-teal-600 dark:text-teal-400 hover:underline"
                    >
                      <span>Open Pull Request</span>
                      <ExternalLink size={12} />
                    </a>
                  )}
                </div>
              )}

              {/* Created Seeds Strip */}
              {createdSeedIds.length > 0 && (
                <div className="p-3 rounded-xl bg-emerald-500/8 border border-emerald-500/25 flex items-center gap-2 flex-wrap text-xs">
                  <span className="font-semibold text-emerald-700 dark:text-emerald-300 inline-flex items-center gap-1.5">
                    <Sprout size={13} />
                    <span>Seeds Created ({createdSeedIds.length}):</span>
                  </span>
                  {createdSeedIds.map((sid) => {
                    const matched = allSeeds.find((s) => s.id === sid)
                    return (
                      <button
                        key={sid}
                        type="button"
                        onClick={() => navigateToDetail(VIEWS.SEEDS, sid)}
                        className="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg bg-white dark:bg-zinc-900 border border-emerald-500/30 text-zinc-800 dark:text-zinc-200 hover:border-teal-500 font-mono cursor-pointer transition"
                      >
                        <span>
                          {matched ? `#${matched.number} · ${matched.title}` : sid}
                        </span>
                        <ArrowUpRight size={11} />
                      </button>
                    )
                  })}
                </div>
              )}

              {/* Executive Summary Markdown */}
              <div className="flex flex-col gap-2">
                <h4 className="text-xs font-bold uppercase tracking-wider text-zinc-500 dark:text-zinc-400">
                  Executive Report
                </h4>
                {selectedRun.summary_markdown ? (
                  <div className="p-4 rounded-xl bg-zinc-50/80 dark:bg-zinc-950/60 border border-zinc-200/70 dark:border-zinc-800">
                    <MarkdownContent content={selectedRun.summary_markdown} />
                  </div>
                ) : isSelectedRunActive ? (
                  <div className="p-6 rounded-xl bg-sky-500/5 border border-sky-500/20 flex items-center gap-3 text-xs text-sky-700 dark:text-sky-300">
                    <Loader2 size={15} className="animate-spin shrink-0" />
                    <span>
                      Agent is executing routine instructions. Live container output is
                      streaming below…
                    </span>
                  </div>
                ) : (
                  <p className="text-xs text-zinc-400 italic">
                    No executive markdown summary was recorded for this run.
                  </p>
                )}
              </div>

              {/* Structured Findings */}
              {findingsList.length > 0 && (
                <div className="flex flex-col gap-2.5">
                  <h4 className="text-xs font-bold uppercase tracking-wider text-zinc-500 dark:text-zinc-400">
                    Structured Findings ({findingsList.length})
                  </h4>
                  <div className="flex flex-col gap-2.5">
                    {findingsList.map((finding, idx) => {
                      const fKey = `finding-${selectedRun.id}-${idx}`
                      const planted = plantedSeedsByKey[fKey]
                      return (
                        <div
                          key={fKey}
                          className="p-3.5 rounded-xl border border-zinc-200/80 dark:border-zinc-700/80 bg-zinc-50/60 dark:bg-zinc-800/40 flex flex-col gap-2"
                        >
                          <div className="flex items-start justify-between gap-2 flex-wrap">
                            <div className="flex items-center gap-2 flex-wrap min-w-0">
                              <span
                                className={`px-2 py-0.5 rounded-md text-[10px] font-bold uppercase tracking-wider border ${getSeverityClasses(
                                  finding.severity
                                )}`}
                              >
                                {finding.severity}
                              </span>
                              <span className="text-xs sm:text-sm font-semibold text-zinc-900 dark:text-zinc-100">
                                {finding.title}
                              </span>
                            </div>
                            {finding.file_path && (
                              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-zinc-200/70 dark:bg-zinc-900 font-mono text-[11px] text-zinc-700 dark:text-zinc-300">
                                <FileCode2 size={11} />
                                <span>{finding.file_path}</span>
                              </span>
                            )}
                          </div>

                          {finding.detail && (
                            <p className="text-xs text-zinc-600 dark:text-zinc-300 leading-relaxed whitespace-pre-wrap">
                              {finding.detail}
                            </p>
                          )}

                          {canModify && (
                            <div className="flex items-center gap-2 flex-wrap pt-1">
                              {planted ? (
                                <button
                                  type="button"
                                  onClick={() =>
                                    navigateToDetail(VIEWS.SEEDS, planted.id)
                                  }
                                  className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-emerald-500/12 border border-emerald-500/30 text-emerald-700 dark:text-emerald-300 text-xs font-semibold cursor-pointer"
                                >
                                  <CheckCircle2 size={12} />
                                  <span>
                                    Planted #{planted.number} ({planted.status})
                                  </span>
                                  <ArrowUpRight size={11} />
                                </button>
                              ) : (
                                <>
                                  <Button
                                    size="sm"
                                    variant="secondary"
                                    isDisabled={Boolean(promotingKey)}
                                    onPress={() =>
                                      handlePlantSeed(fKey, {
                                        title: finding.title,
                                        description: [
                                          finding.detail || '',
                                          finding.file_path
                                            ? `\nFile: \`${finding.file_path}\``
                                            : '',
                                        ]
                                          .join('\n')
                                          .trim(),
                                        staged: defaultPlantStaged,
                                      })
                                    }
                                    className="h-7 px-2.5 rounded-lg text-xs font-semibold inline-flex items-center gap-1 cursor-pointer"
                                  >
                                    {promotingKey === fKey ? (
                                      <Loader2 size={11} className="animate-spin" />
                                    ) : (
                                      <Sprout size={12} className="text-teal-500" />
                                    )}
                                    <span>
                                      {defaultPlantStaged
                                        ? 'Plant Seed (Staged)'
                                        : 'Plant & Auto-Start'}
                                    </span>
                                  </Button>
                                  <button
                                    type="button"
                                    disabled={Boolean(promotingKey)}
                                    onClick={() =>
                                      handlePlantSeed(fKey, {
                                        title: finding.title,
                                        description: [
                                          finding.detail || '',
                                          finding.file_path
                                            ? `\nFile: \`${finding.file_path}\``
                                            : '',
                                        ]
                                          .join('\n')
                                          .trim(),
                                        staged: !defaultPlantStaged,
                                      })
                                    }
                                    className="text-[11px] font-medium text-zinc-500 hover:text-teal-600 dark:hover:text-teal-400 px-1.5 py-1 cursor-pointer transition"
                                  >
                                    {defaultPlantStaged
                                      ? 'or Auto-Start'
                                      : 'or Plant Staged'}
                                  </button>
                                </>
                              )}

                              <Button
                                size="sm"
                                variant="ghost"
                                isDisabled={Boolean(startingSessionKey)}
                                onPress={() =>
                                  handleInvestigateInSession(fKey, finding)
                                }
                                className="h-7 px-2.5 rounded-lg text-xs font-semibold inline-flex items-center gap-1 text-zinc-600 dark:text-zinc-300 cursor-pointer"
                              >
                                {startingSessionKey === fKey ? (
                                  <Loader2 size={11} className="animate-spin" />
                                ) : (
                                  <SquareTerminal size={12} />
                                )}
                                <span>Investigate in Session</span>
                              </Button>
                            </div>
                          )}
                        </div>
                      )
                    })}
                  </div>
                </div>
              )}

              {/* Proposed Seeds */}
              {proposedSeeds.length > 0 && (
                <div className="flex flex-col gap-2.5">
                  <h4 className="text-xs font-bold uppercase tracking-wider text-zinc-500 dark:text-zinc-400 flex items-center gap-1.5">
                    <Sparkles size={12} className="text-teal-500" />
                    <span>Proposed Seed Drafts ({proposedSeeds.length})</span>
                  </h4>
                  <div className="flex flex-col gap-2.5">
                    {proposedSeeds.map((draft, idx) => {
                      const pKey = `proposal-${selectedRun.id}-${idx}`
                      const planted = plantedSeedsByKey[pKey]
                      return (
                        <div
                          key={pKey}
                          className="p-3.5 rounded-xl border border-teal-500/25 bg-teal-500/5 flex flex-col gap-2"
                        >
                          <div className="text-xs sm:text-sm font-semibold text-zinc-900 dark:text-zinc-100">
                            {draft.title}
                          </div>
                          {draft.description && (
                            <p className="text-xs text-zinc-600 dark:text-zinc-300 leading-relaxed whitespace-pre-wrap">
                              {draft.description}
                            </p>
                          )}
                          {draft.rationale && (
                            <p className="text-[11px] text-zinc-500 dark:text-zinc-400 italic">
                              Rationale: {draft.rationale}
                            </p>
                          )}
                          {canModify && (
                            <div className="flex items-center gap-2 pt-1">
                              {planted ? (
                                <button
                                  type="button"
                                  onClick={() =>
                                    navigateToDetail(VIEWS.SEEDS, planted.id)
                                  }
                                  className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-emerald-500/12 border border-emerald-500/30 text-emerald-700 dark:text-emerald-300 text-xs font-semibold cursor-pointer"
                                >
                                  <CheckCircle2 size={12} />
                                  <span>
                                    Planted #{planted.number} ({planted.status})
                                  </span>
                                  <ArrowUpRight size={11} />
                                </button>
                              ) : (
                                <>
                                  <Button
                                    size="sm"
                                    variant="secondary"
                                    isDisabled={Boolean(promotingKey)}
                                    onPress={() =>
                                      handlePlantSeed(pKey, {
                                        title: draft.title,
                                        description: draft.description || '',
                                        staged: true,
                                      })
                                    }
                                    className="h-7 px-2.5 rounded-lg text-xs font-semibold inline-flex items-center gap-1 cursor-pointer"
                                  >
                                    <Sprout size={12} className="text-teal-500" />
                                    <span>Plant as Staged</span>
                                  </Button>
                                  <Button
                                    size="sm"
                                    variant="primary"
                                    isDisabled={Boolean(promotingKey)}
                                    onPress={() =>
                                      handlePlantSeed(pKey, {
                                        title: draft.title,
                                        description: draft.description || '',
                                        staged: false,
                                      })
                                    }
                                    className="h-7 px-2.5 rounded-lg text-xs font-semibold bg-teal-600 hover:bg-teal-500 text-white inline-flex items-center gap-1 cursor-pointer"
                                  >
                                    <Play size={11} />
                                    <span>Plant & Auto-Start</span>
                                  </Button>
                                </>
                              )}
                            </div>
                          )}
                        </div>
                      )
                    })}
                  </div>
                </div>
              )}

              {/* Carryover Watermark Note */}
              {carryoverNote && (
                <div className="p-3 rounded-xl bg-zinc-100/80 dark:bg-zinc-800/60 border border-zinc-200/70 dark:border-zinc-700/60 text-xs">
                  <span className="font-semibold text-zinc-700 dark:text-zinc-200">
                    Carryover watermark note for next run:{' '}
                  </span>
                  <span className="text-zinc-600 dark:text-zinc-300">
                    {carryoverNote}
                  </span>
                </div>
              )}

              {/* Collapsible Container Logs */}
              <div className="border-t border-zinc-200/70 dark:border-zinc-800 pt-3">
                <button
                  type="button"
                  onClick={() => setLogsExpanded((prev) => !prev)}
                  className="w-full flex items-center justify-between text-xs font-semibold text-zinc-600 dark:text-zinc-300 hover:text-zinc-900 dark:hover:text-zinc-100 cursor-pointer py-1"
                >
                  <span className="inline-flex items-center gap-1.5">
                    <Terminal size={13} className="text-zinc-400" />
                    <span>Execution Logs</span>
                    {isSelectedRunActive && (
                      <span className="px-1.5 py-0.5 rounded bg-sky-500/15 text-sky-600 dark:text-sky-300 text-[10px] font-mono">
                        LIVE
                      </span>
                    )}
                  </span>
                  {logsExpanded ? (
                    <ChevronDown size={14} />
                  ) : (
                    <ChevronRight size={14} />
                  )}
                </button>

                {logsExpanded && (
                  <pre className="mt-2 p-3.5 rounded-xl bg-zinc-950 text-zinc-200 font-mono text-[11px] leading-relaxed overflow-x-auto max-h-96 overflow-y-auto border border-zinc-800 whitespace-pre-wrap">
                    {runLogs?.log_tail
                      ? stripAnsi(runLogs.log_tail)
                      : isSelectedRunActive
                        ? 'Waiting for container log output…'
                        : 'No log output captured for this execution.'}
                  </pre>
                )}
              </div>
            </Card>
          ) : (
            <Card className="p-8 text-center rounded-2xl border border-zinc-200/80 dark:border-zinc-700/80 bg-white/88 dark:bg-zinc-900/88 backdrop-blur-xl shadow-xs">
              <div className="flex flex-col items-center gap-3">
                <div className="w-11 h-11 rounded-2xl bg-teal-500/10 border border-teal-500/20 text-teal-600 dark:text-teal-400 flex items-center justify-center">
                  <CalendarClock size={20} />
                </div>
                <h3 className="font-heading text-base font-bold text-zinc-900 dark:text-zinc-100">
                  {runs.length === 0 ? 'No runs recorded yet' : 'No run selected'}
                </h3>
                <p className="text-xs sm:text-sm text-zinc-500 dark:text-zinc-400 max-w-md leading-relaxed">
                  {runs.length === 0
                    ? 'Trigger an on-demand execution now or wait for the next scheduled run to inspect structured findings, proposed Seeds, and container logs.'
                    : 'Select a routine execution from the left panel to inspect its report, findings, and container logs.'}
                </p>
              </div>
            </Card>
          )}

          {/* Collapsible Prompt & Guardrail Configuration */}
          <Card className="p-4 rounded-2xl border border-zinc-200/80 dark:border-zinc-700/80 bg-white/88 dark:bg-zinc-900/88 backdrop-blur-xl shadow-xs">
            <button
              type="button"
              onClick={() => setPromptExpanded((prev) => !prev)}
              className="w-full flex items-center justify-between text-xs font-semibold text-zinc-700 dark:text-zinc-200 cursor-pointer"
            >
              <span className="inline-flex items-center gap-2">
                <Bot size={14} className="text-teal-500" />
                <span>Routine Instructions & Guardrails</span>
              </span>
              {promptExpanded ? (
                <ChevronDown size={14} />
              ) : (
                <ChevronRight size={14} />
              )}
            </button>

            {promptExpanded && (
              <div className="mt-3 pt-3 border-t border-zinc-200/70 dark:border-zinc-800 flex flex-col gap-3 text-xs">
                <div className="p-3.5 rounded-xl bg-zinc-50 dark:bg-zinc-900/70 border border-zinc-200 dark:border-zinc-800 text-sm text-zinc-800 dark:text-zinc-200">
                  <MarkdownContent content={routine.prompt} />
                </div>
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs text-zinc-500 dark:text-zinc-400">
                  <div>
                    <span className="block font-semibold text-zinc-700 dark:text-zinc-300">
                      Timeout
                    </span>
                    <span>{routine.timeout_minutes} min</span>
                  </div>
                  <div>
                    <span className="block font-semibold text-zinc-700 dark:text-zinc-300">
                      Max Attempts
                    </span>
                    <span>{routine.max_attempts}</span>
                  </div>
                  <div>
                    <span className="block font-semibold text-zinc-700 dark:text-zinc-300">
                      Auto-Pause Circuit Breaker
                    </span>
                    <span>
                      {routine.auto_pause_after_failures > 0
                        ? `After ${routine.auto_pause_after_failures} failures`
                        : 'Disabled'}
                    </span>
                  </div>
                  <div>
                    <span className="block font-semibold text-zinc-700 dark:text-zinc-300">
                      Max Seeds / Run
                    </span>
                    <span>{routine.max_seeds_per_run}</span>
                  </div>
                </div>
              </div>
            )}
          </Card>
        </div>
      </div>

      <RoutineDrawer
        isOpen={editDrawerOpen}
        onClose={() => setEditDrawerOpen(false)}
        routineToEdit={routine}
        onSaved={() => {
          void invalidateRoutineData()
        }}
      />

      <RunNowModal
        isOpen={runModalOpen}
        onClose={() => setRunModalOpen(false)}
        routine={routine}
        onTriggered={(created) => {
          setHistoryFilter('all')
          setSelectedRunId(created.id)
          void invalidateRoutineData()
        }}
      />
    </div>
  )
}
