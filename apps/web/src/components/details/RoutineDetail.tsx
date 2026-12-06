import React, { useEffect, useMemo, useState } from 'react'
import {
  AlertTriangle,
  Archive,
  ArrowUpRight,
  Bot,
  CalendarClock,
  CheckCheck,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Copy,
  Edit2,
  ExternalLink,
  EyeOff,
  FileCode2,
  GitBranch,
  GitCommit,
  Loader2,
  Play,
  RotateCcw,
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
import { ActionMenu } from '../common/ActionMenu'
import { ConfirmDialog } from '../common/ConfirmDialog'
import { MarkdownContent } from '../common/MarkdownContent'
import { PageBreadcrumb } from '../common/PageBreadcrumb'
import { RuntimeIcon } from '../common/ProviderIcon'
import { SegmentedControl } from '../common/SegmentedControl'
import { ToggleSwitch } from '../common/ToggleSwitch'
import { Tooltip } from '../common/Tooltip'
import { RoutineDrawer } from '../modals/RoutineDrawer'
import { RunNowModal } from '../modals/RunNowModal'
import { RoutineRunArtifactsSection } from './routine/RoutineRunArtifactsSection'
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

type RunHistoryFilter = 'all' | 'findings' | 'failed'

const WORKSPACE_LABELS: Record<Routine['workspace_mode'], string> = {
  no_repo: 'No Repo Clone',
  read_only: 'Read-Only Clone',
  branch_pr: 'Branch & PR',
}

const MCP_MODE_LABELS: Record<Routine['gitseed_mcp_mode'], string> = {
  inherit: 'Agent Default',
  off: 'Off',
  read_only: 'Read-Only',
  triage_write: 'Triage & Seed Write',
}

const SEED_START_LABELS: Record<Routine['seed_start_mode'], string> = {
  staged: 'Staged',
  auto_start: 'Auto-Start',
  inherit_project: 'Project Default',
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
  const [archiveDialogOpen, setArchiveDialogOpen] = useState(false)
  const [isArchiving, setIsArchiving] = useState(false)
  const [isRestoring, setIsRestoring] = useState(false)
  const [isDuplicating, setIsDuplicating] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)

  const [promotingKey, setPromotingKey] = useState<string | null>(null)
  const [plantedSeedsByKey, setPlantedSeedsByKey] = useState<Record<string, Seed>>({})
  const [startingSessionKey, setStartingSessionKey] = useState<string | null>(null)
  const [togglingFindingIdx, setTogglingFindingIdx] = useState<number | null>(null)
  const [isAcknowledgingRun, setIsAcknowledgingRun] = useState(false)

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
  const isSelectedRunFailed =
    selectedRun?.status === 'failed' || selectedRun?.status === 'timed_out'

  // Auto-open logs while a run is actively executing without a summary or when inspecting a failed run
  useEffect(() => {
    if (
      (isSelectedRunActive && !selectedRun?.summary_markdown) ||
      isSelectedRunFailed
    ) {
      setLogsExpanded(true)
    }
  }, [
    isSelectedRunActive,
    isSelectedRunFailed,
    selectedRun?.id,
    selectedRun?.summary_markdown,
  ])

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
      queryClient.invalidateQueries({ queryKey: queryKeys.agents }),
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

  const handleDuplicateRoutine = async () => {
    if (!routine || isDuplicating) return
    setIsDuplicating(true)
    setActionError(null)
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
      await queryClient.invalidateQueries({ queryKey: ['routines'] })
      navigateToDetail(VIEWS.ROUTINES, created.id)
    } catch (err) {
      setActionError(
        err instanceof ApiError ? err.detail : 'Failed to duplicate routine'
      )
    } finally {
      setIsDuplicating(false)
    }
  }

  const handleArchiveRoutine = async () => {
    if (!routine || isArchiving) return
    setIsArchiving(true)
    setActionError(null)
    try {
      await api.routines.archive(routine.id)
      setArchiveDialogOpen(false)
      await invalidateRoutineData()
    } catch (err) {
      setActionError(
        err instanceof ApiError ? err.detail : 'Failed to archive routine'
      )
    } finally {
      setIsArchiving(false)
    }
  }

  const handleRestoreRoutine = async () => {
    if (!routine || isRestoring) return
    setIsRestoring(true)
    setActionError(null)
    try {
      await api.routines.restore(routine.id)
      await invalidateRoutineData()
    } catch (err) {
      setActionError(
        err instanceof ApiError ? err.detail : 'Failed to restore routine'
      )
    } finally {
      setIsRestoring(false)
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
      findingIndex?: number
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
        finding_index:
          typeof payload.findingIndex === 'number' ? payload.findingIndex : null,
      })
      setPlantedSeedsByKey((prev) => ({ ...prev, [key]: seed }))
      await Promise.all([
        invalidateRoutineData(),
        queryClient.invalidateQueries({ queryKey: ['routines'] }),
        refreshData(),
      ])
    } catch (err) {
      setActionError(
        err instanceof ApiError ? err.detail : 'Failed to plant Seed from finding'
      )
    } finally {
      setPromotingKey(null)
    }
  }

  const handleToggleFindingIgnored = async (
    findingIdx: number,
    nextIgnored: boolean
  ) => {
    if (!selectedRun || togglingFindingIdx !== null) return
    setTogglingFindingIdx(findingIdx)
    setActionError(null)
    try {
      await api.routines.setFindingIgnored(selectedRun.id, findingIdx, nextIgnored)
      await invalidateRoutineData()
    } catch (err) {
      setActionError(
        err instanceof ApiError ? err.detail : 'Failed to update finding status'
      )
    } finally {
      setTogglingFindingIdx(null)
    }
  }

  const handleAcknowledgeRun = async (
    acknowledged: boolean,
    ignoreRemaining = false
  ) => {
    if (!selectedRun || isAcknowledgingRun) return
    setIsAcknowledgingRun(true)
    setActionError(null)
    try {
      await api.routines.acknowledgeRun(selectedRun.id, {
        acknowledged,
        ignore_remaining: ignoreRemaining,
      })
      await invalidateRoutineData()
    } catch (err) {
      setActionError(
        err instanceof ApiError ? err.detail : 'Failed to update review state'
      )
    } finally {
      setIsAcknowledgingRun(false)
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
      <div className="max-w-7xl mx-auto py-20 flex items-center justify-center gap-2.5 text-sm text-zinc-500 dark:text-zinc-400">
        <Loader2 size={16} className="animate-spin text-teal-500" />
        <span>Loading routine…</span>
      </div>
    )
  }

  if (routineError || !routine) {
    return (
      <div className="max-w-7xl mx-auto">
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
      </div>
    )
  }

  const autoPaused =
    !routine.archived_at && !routine.enabled && routine.consecutive_failures > 0
  const defaultPlantStaged = routine.seed_start_mode !== 'auto_start'

  const findingsList = selectedRun?.output?.findings || []
  const runArtifacts = selectedRun?.output?.artifacts || []
  const ignoredFindingSet = new Set<number>(
    (selectedRun?.output?.ignored_finding_indices || []).filter(
      (idx): idx is number => typeof idx === 'number'
    )
  )
  const persistedPlantedByIdx =
    selectedRun?.output?.planted_finding_seeds &&
    typeof selectedRun.output.planted_finding_seeds === 'object'
      ? selectedRun.output.planted_finding_seeds
      : {}
  const runFindingsAcknowledged = Boolean(
    selectedRun?.output?.findings_acknowledged
  )
  const proposedSeeds = selectedRun?.output?.proposed_seeds || []
  const createdSeedIds = selectedRun?.output?.created_seed_ids || []
  const carryoverNote =
    typeof selectedRun?.output?.carryover_note === 'string' &&
    selectedRun.output.carryover_note.trim()
      ? selectedRun.output.carryover_note.trim()
      : null

  const selectedRunTokens =
    (selectedRun?.input_tokens || 0) + (selectedRun?.output_tokens || 0)
  const selectedRunCost = Number(selectedRun?.cost || 0)
  const selectedRunStartedAt = selectedRun?.started_at || selectedRun?.created_at

  return (
    <div className="flex flex-col gap-6 max-w-7xl mx-auto pb-16">
      {/* Top Header */}
      <div className="flex flex-col gap-3.5 pb-4 border-b border-zinc-200 dark:border-zinc-700/80">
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
        />

        <div className="flex flex-col lg:flex-row lg:items-start justify-between gap-4">
          <div className="min-w-0 flex-1 space-y-1.5">
            <div className="flex items-center gap-2.5 flex-wrap">
              <h2 className="text-2xl font-extrabold tracking-tight font-heading text-zinc-900 dark:text-zinc-100">
                {routine.name}
              </h2>
              {routine.archived_at ? (
                <span className="px-2 py-0.5 rounded-lg text-xs font-semibold bg-amber-500/12 text-amber-700 dark:text-amber-300 border border-amber-500/25">
                  Archived
                </span>
              ) : !canModify ? (
                routine.enabled ? (
                  <span className="px-2 py-0.5 rounded-lg text-xs font-semibold bg-emerald-500/12 text-emerald-700 dark:text-emerald-300 border border-emerald-500/25">
                    Enabled
                  </span>
                ) : (
                  <span className="px-2 py-0.5 rounded-lg text-xs font-semibold bg-zinc-200/80 dark:bg-zinc-800 text-zinc-600 dark:text-zinc-400 border border-zinc-300/80 dark:border-zinc-700">
                    Paused
                  </span>
                )
              ) : null}
            </div>

            {routine.description && (
              <p className="text-sm text-zinc-500 dark:text-zinc-400 max-w-3xl leading-relaxed">
                {routine.description}
              </p>
            )}

            {/* Calm Inline Metadata Row */}
            <div className="flex items-center gap-2.5 flex-wrap pt-1 text-xs sm:text-sm text-zinc-500 dark:text-zinc-400">
              {!project && (
                <>
                  <span className="font-medium text-zinc-700 dark:text-zinc-300">
                    Organization-wide
                  </span>
                  <span className="text-zinc-300 dark:text-zinc-600">·</span>
                </>
              )}

              {assignedAgent && (
                <>
                  <span className="inline-flex items-center gap-1.5 font-mono font-medium text-zinc-700 dark:text-zinc-200">
                    <RuntimeIcon runtime={assignedAgent.runtime} size={13} />
                    <span>@{assignedAgent.handle}</span>
                  </span>
                  <span className="text-zinc-300 dark:text-zinc-600">·</span>
                </>
              )}

              <span className="inline-flex items-center gap-1.5">
                <CalendarClock size={13} className="text-zinc-400 shrink-0" />
                <span>
                  {routine.schedule_summary}
                  {routine.schedule_cron ? ` (${routine.timezone})` : ''}
                </span>
              </span>

              <span className="text-zinc-300 dark:text-zinc-600">·</span>

              <span>
                {WORKSPACE_LABELS[routine.workspace_mode]}
                {routine.ref ? (
                  <span className="font-mono text-xs text-zinc-600 dark:text-zinc-300">
                    {' '}
                    ({routine.ref})
                  </span>
                ) : null}
              </span>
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
                className="rounded-xl border border-zinc-200 dark:border-zinc-700/80 text-xs font-semibold inline-flex items-center gap-1.5 cursor-pointer"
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
                <div className="inline-flex items-center gap-1.5">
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
                  {routine.input_schema.length === 0 &&
                    routine.project_id &&
                    routine.workspace_mode !== 'no_repo' && (
                      <Tooltip content="Run with branch or ref override">
                        <Button
                          size="sm"
                          variant="secondary"
                          isIconOnly
                          onPress={() => setRunModalOpen(true)}
                          aria-label="Run with custom options"
                          className="rounded-xl border border-zinc-200 dark:border-zinc-700/80 cursor-pointer"
                        >
                          <SlidersHorizontal size={13} />
                        </Button>
                      </Tooltip>
                    )}
                </div>
              )}

              <ActionMenu
                ariaLabel="More routine actions"
                items={[
                  {
                    label: 'Duplicate',
                    icon: <Copy size={14} />,
                    disabled: isDuplicating,
                    onClick: () => void handleDuplicateRoutine(),
                  },
                  {
                    label: 'Archive Routine',
                    icon: <Archive size={14} />,
                    variant: 'danger',
                    dividerBefore: true,
                    onClick: () => setArchiveDialogOpen(true),
                  },
                ]}
              />
            </div>
          )}

          {canModify && Boolean(routine.archived_at) && (
            <div className="flex items-center gap-2.5 flex-wrap shrink-0">
              <Button
                size="sm"
                variant="secondary"
                isDisabled={isRestoring}
                onPress={() => void handleRestoreRoutine()}
                className="rounded-xl border border-zinc-200 dark:border-zinc-700/80 text-xs font-semibold inline-flex items-center gap-1.5 cursor-pointer"
              >
                {isRestoring ? (
                  <Loader2 size={13} className="animate-spin" />
                ) : (
                  <RotateCcw size={13} />
                )}
                <span>Restore Routine</span>
              </Button>

              <ActionMenu
                ariaLabel="More routine actions"
                items={[
                  {
                    label: 'Duplicate',
                    icon: <Copy size={14} />,
                    disabled: isDuplicating,
                    onClick: () => void handleDuplicateRoutine(),
                  },
                ]}
              />
            </div>
          )}
        </div>
      </div>

      {actionError && (
        <div className="p-3.5 rounded-xl bg-rose-500/10 border border-rose-500/30 text-sm text-rose-700 dark:text-rose-300 font-medium flex items-center justify-between gap-3">
          <span>{actionError}</span>
          <button
            type="button"
            onClick={() => setActionError(null)}
            className="text-xs font-semibold text-rose-600 dark:text-rose-300 hover:underline shrink-0 cursor-pointer"
          >
            Dismiss
          </button>
        </div>
      )}

      {routine.archived_at && (
        <div className="p-4 rounded-2xl bg-zinc-100/90 dark:bg-zinc-900/90 border border-zinc-200 dark:border-zinc-700/80 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="flex items-start gap-2.5 text-sm text-zinc-700 dark:text-zinc-300">
            <Archive size={16} className="text-zinc-500 shrink-0 mt-0.5" />
            <div>
              <p className="font-semibold text-zinc-900 dark:text-zinc-100">
                This routine is archived
              </p>
              <p className="text-xs sm:text-sm text-zinc-500 dark:text-zinc-400 mt-0.5">
                Its recurring schedule is disabled while past execution reports and audit logs remain preserved.
              </p>
            </div>
          </div>
          {canModify && (
            <Button
              size="sm"
              variant="secondary"
              isDisabled={isRestoring}
              onPress={() => void handleRestoreRoutine()}
              className="rounded-xl border border-zinc-200 dark:border-zinc-700/80 text-xs font-semibold inline-flex items-center gap-1.5 shrink-0 cursor-pointer"
            >
              {isRestoring ? (
                <Loader2 size={13} className="animate-spin" />
              ) : (
                <RotateCcw size={13} />
              )}
              <span>Restore Routine</span>
            </Button>
          )}
        </div>
      )}

      {autoPaused && (
        <div className="p-4 rounded-2xl bg-amber-500/10 border border-amber-500/30 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="flex items-start gap-2.5 text-sm text-amber-800 dark:text-amber-200">
            <AlertTriangle size={16} className="text-amber-500 shrink-0 mt-0.5" />
            <div>
              <p className="font-semibold">
                Auto-paused after {routine.consecutive_failures} consecutive failed run
                {routine.consecutive_failures === 1 ? '' : 's'}
              </p>
              <p className="text-xs sm:text-sm text-amber-700/90 dark:text-amber-300/80 mt-0.5">
                Inspect the failure details below, then resume the schedule when ready.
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

      {/* Compact 3-Column Summary Strip */}
      <Card className="p-0 rounded-2xl border border-zinc-200/80 dark:border-zinc-700/80 bg-white/88 dark:bg-zinc-900/88 backdrop-blur-xl shadow-xs overflow-hidden">
        <div className="grid grid-cols-1 sm:grid-cols-3 divide-y sm:divide-y-0 sm:divide-x divide-zinc-200/80 dark:divide-zinc-800">
          {/* Column 1: Next Scheduled Run */}
          <div className="p-4 sm:px-5 flex flex-col gap-1">
            <span className="text-xs font-semibold text-zinc-500 dark:text-zinc-400">
              Next Run
            </span>
            <div className="flex items-baseline gap-2 flex-wrap">
              <span className="text-lg font-bold font-heading text-zinc-900 dark:text-zinc-100 tabular-nums">
                {routine.archived_at
                  ? 'Archived'
                  : !routine.enabled
                    ? 'Paused'
                    : routine.schedule_cron
                      ? formatCountdownTo(routine.next_run_at, nowMs)
                      : 'On demand'}
              </span>
              {routine.enabled && routine.next_run_at && (
                <span className="text-xs text-zinc-500 dark:text-zinc-400 tabular-nums">
                  {new Date(routine.next_run_at).toLocaleString([], {
                    month: 'short',
                    day: 'numeric',
                    hour: '2-digit',
                    minute: '2-digit',
                  })}
                </span>
              )}
            </div>
          </div>

          {/* Column 2: Recent Health Sparkbar */}
          <div className="p-4 sm:px-5 flex flex-col gap-1.5">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-semibold text-zinc-500 dark:text-zinc-400">
                Recent Health
              </span>
              <span className="text-xs font-medium text-zinc-600 dark:text-zinc-300 tabular-nums">
                {passRateStats
                  ? `${passRateStats.pct}% pass · ${routine.total_runs} run${
                      routine.total_runs === 1 ? '' : 's'
                    }`
                  : 'No runs yet'}
              </span>
            </div>
            <div className="flex items-center gap-1 min-h-5">
              {routine.recent_runs.length === 0 ? (
                <span className="text-sm text-zinc-400 dark:text-zinc-500">
                  Run history will appear here
                </span>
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
                        className={`w-3.5 h-5 rounded-sm transition cursor-pointer ${cell.bgClass} ${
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
          </div>

          {/* Column 3: Spend & Budget Guardrail */}
          <div className="p-4 sm:px-5 flex flex-col gap-1">
            <span className="text-xs font-semibold text-zinc-500 dark:text-zinc-400">
              Total Spend
            </span>
            <div className="flex items-baseline gap-2 flex-wrap">
              <span className="text-lg font-bold font-heading text-zinc-900 dark:text-zinc-100 tabular-nums">
                {formatUsd(routine.total_cost)}
              </span>
              <span className="text-xs text-zinc-500 dark:text-zinc-400">
                {routine.max_cost_per_run
                  ? `Cap ${formatUsd(routine.max_cost_per_run)}/run`
                  : routine.skip_if_repo_unchanged &&
                      routine.workspace_mode !== 'no_repo'
                    ? 'Skips idle repo commits'
                    : 'No per-run cap'}
              </span>
            </div>
          </div>
        </div>
      </Card>

      {/* Master-Detail Run History & Inspector */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
        {/* Left Pane: Run History List */}
        <Card className="lg:col-span-4 p-4 rounded-2xl border border-zinc-200/80 dark:border-zinc-700/80 bg-white/88 dark:bg-zinc-900/88 backdrop-blur-xl shadow-xs flex flex-col gap-3">
          <div className="flex items-center justify-between gap-2 px-0.5">
            <h3 className="text-sm sm:text-base font-bold font-heading text-zinc-900 dark:text-zinc-100">
              Run History
            </h3>
            <span className="px-2 py-0.5 rounded-full text-xs font-semibold bg-zinc-100 dark:bg-zinc-800 text-zinc-600 dark:text-zinc-300 tabular-nums">
              {filteredRuns.length}
            </span>
          </div>

          {runs.length > 1 && (
            <SegmentedControl<RunHistoryFilter>
              selectedId={historyFilter}
              onSelect={setHistoryFilter}
              className="w-full"
              ariaLabel="Filter routine runs"
              items={[
                { id: 'all', label: 'All' },
                { id: 'findings', label: 'Findings' },
                { id: 'failed', label: 'Failed' },
              ]}
            />
          )}

          {isRunsLoading ? (
            <div className="py-10 flex items-center justify-center gap-2 text-sm text-zinc-400">
              <Loader2 size={15} className="animate-spin" />
              <span>Loading runs…</span>
            </div>
          ) : filteredRuns.length === 0 ? (
            <div className="py-10 text-center px-3">
              <p className="text-sm text-zinc-500 dark:text-zinc-400">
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
                  <Play size={13} />
                  <span>Trigger First Run</span>
                </Button>
              )}
            </div>
          ) : (
            <div className="flex flex-col gap-1 max-h-[620px] overflow-y-auto pr-0.5">
              {filteredRuns.map((r) => {
                const badge = getRoutineRunBadgeMeta(
                  r.status,
                  r.outcome,
                  Boolean(r.output?.findings_acknowledged)
                )
                const isSelected = selectedRun?.id === r.id
                const findingsCount = r.output?.findings?.length ?? 0
                const runCost = Number(r.cost || 0)
                return (
                  <button
                    key={r.id}
                    type="button"
                    onClick={() => setSelectedRunId(r.id)}
                    className={`w-full text-left p-3 rounded-xl border transition cursor-pointer flex flex-col gap-1.5 ${
                      isSelected
                        ? 'bg-teal-500/8 dark:bg-teal-500/12 border-teal-500/40 shadow-2xs'
                        : 'bg-transparent border-transparent hover:bg-zinc-100/80 dark:hover:bg-zinc-800/60'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span
                        className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold border ${badge.classes}`}
                      >
                        <span className={`w-1.5 h-1.5 rounded-full ${badge.dotClass}`} />
                        <span>{badge.label}</span>
                      </span>
                      <span className="text-xs text-zinc-500 dark:text-zinc-400 tabular-nums">
                        {formatRelativeTime(r.started_at || r.created_at)}
                      </span>
                    </div>

                    <div className="flex items-center justify-between gap-2 text-xs text-zinc-500 dark:text-zinc-400 tabular-nums">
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
                        {runCost > 0 && <span>{formatUsd(runCost)}</span>}
                      </div>
                    </div>
                  </button>
                )
              })}
            </div>
          )}
        </Card>

        {/* Right Pane: Selected Run Deep Inspector */}
        <div className="lg:col-span-8 flex flex-col gap-5 min-w-0">
          {selectedRun ? (
            <Card className="p-5 sm:p-6 rounded-2xl border border-zinc-200/80 dark:border-zinc-700/80 bg-white/88 dark:bg-zinc-900/88 backdrop-blur-xl shadow-xs flex flex-col gap-5">
              {/* Run Header */}
              <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-3 pb-4 border-b border-zinc-200/70 dark:border-zinc-800">
                <div className="flex flex-col gap-1.5 min-w-0">
                  <div className="flex items-center gap-2.5 flex-wrap">
                    {(() => {
                      const b = getRoutineRunBadgeMeta(
                        selectedRun.status,
                        selectedRun.outcome,
                        runFindingsAcknowledged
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
                    {selectedRunStartedAt && (
                      <span className="text-xs sm:text-sm text-zinc-500 dark:text-zinc-400 tabular-nums">
                        {new Date(selectedRunStartedAt).toLocaleString([], {
                          month: 'short',
                          day: 'numeric',
                          hour: '2-digit',
                          minute: '2-digit',
                        })}
                      </span>
                    )}
                    {selectedRun.attempt > 1 && (
                      <span className="px-2 py-0.5 rounded-md bg-zinc-100 dark:bg-zinc-800 text-xs font-medium text-zinc-600 dark:text-zinc-300 tabular-nums">
                        Attempt #{selectedRun.attempt}
                      </span>
                    )}
                  </div>

                  <div className="flex items-center gap-2 flex-wrap text-xs sm:text-sm text-zinc-500 dark:text-zinc-400">
                    {runAgent && (
                      <span className="inline-flex items-center gap-1.5 font-mono text-xs sm:text-sm font-medium text-teal-700 dark:text-teal-300">
                        <RuntimeIcon runtime={selectedRun.runtime} size={13} />
                        <span>@{runAgent.handle}</span>
                      </span>
                    )}
                    {selectedRun.model && selectedRun.model !== 'default' && (
                      <>
                        <span className="text-zinc-300 dark:text-zinc-600">·</span>
                        <span className="font-mono text-xs">{selectedRun.model}</span>
                      </>
                    )}
                    <span className="text-zinc-300 dark:text-zinc-600">·</span>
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
                          : 'Scheduled'}
                    </span>
                    {selectedRun.ref && (
                      <>
                        <span className="text-zinc-300 dark:text-zinc-600">·</span>
                        <span className="inline-flex items-center gap-1 font-mono text-xs">
                          <GitBranch size={12} />
                          {selectedRun.ref}
                        </span>
                      </>
                    )}
                  </div>
                </div>

                <div className="flex items-center gap-3 text-xs sm:text-sm text-zinc-500 dark:text-zinc-400 shrink-0 tabular-nums">
                  <div className="flex flex-col sm:items-end gap-0.5">
                    {selectedRunCost > 0 && (
                      <span className="text-sm font-semibold text-zinc-900 dark:text-zinc-100">
                        {formatUsd(selectedRunCost)}
                      </span>
                    )}
                    <span className="text-xs text-zinc-500 dark:text-zinc-400">
                      {selectedRunTokens > 0
                        ? `${formatTokens(selectedRunTokens)} tok · `
                        : ''}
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
                <div className="flex items-center gap-2 flex-wrap px-3.5 py-2.5 rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200/70 dark:border-zinc-700/60 text-xs">
                  <span className="font-semibold text-zinc-600 dark:text-zinc-300">
                    Inputs:
                  </span>
                  {Object.entries(selectedRun.inputs).map(([k, v]) => (
                    <span
                      key={k}
                      className="px-2 py-0.5 rounded-md bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700 font-mono text-xs text-zinc-700 dark:text-zinc-200"
                    >
                      {k}={String(v)}
                    </span>
                  ))}
                </div>
              )}

              {/* Error Banner */}
              {selectedRun.error && (
                <div className="p-4 rounded-xl bg-rose-500/10 border border-rose-500/30 flex items-start gap-3">
                  <AlertTriangle
                    size={16}
                    className="text-rose-500 shrink-0 mt-0.5"
                  />
                  <div className="min-w-0 flex-1 space-y-1">
                    <p className="text-sm font-semibold text-rose-800 dark:text-rose-200">
                      Execution failed
                    </p>
                    <p className="text-xs sm:text-sm text-rose-700 dark:text-rose-300 leading-relaxed whitespace-pre-wrap break-words">
                      {selectedRun.error}
                    </p>
                  </div>
                </div>
              )}

              {/* Branch / Commit / PR Output Strip */}
              {(selectedRun.output?.branch_name ||
                selectedRun.output?.commit_sha ||
                selectedRun.output?.pull_request_url) && (
                <div className="p-3.5 rounded-xl bg-teal-500/8 border border-teal-500/25 flex items-center justify-between gap-3 flex-wrap text-xs sm:text-sm">
                  <div className="flex items-center gap-3 flex-wrap font-mono text-xs text-zinc-700 dark:text-zinc-200">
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
                      className="inline-flex items-center gap-1 text-xs font-semibold text-teal-600 dark:text-teal-400 hover:underline"
                    >
                      <span>Open Pull Request</span>
                      <ExternalLink size={12} />
                    </a>
                  )}
                </div>
              )}

              {/* Created Seeds Strip */}
              {createdSeedIds.length > 0 && (
                <div className="p-3.5 rounded-xl bg-emerald-500/8 border border-emerald-500/25 flex items-center gap-2 flex-wrap text-xs sm:text-sm">
                  <span className="font-semibold text-emerald-700 dark:text-emerald-300 inline-flex items-center gap-1.5">
                    <Sprout size={14} />
                    <span>Seeds Created ({createdSeedIds.length}):</span>
                  </span>
                  {createdSeedIds.map((sid) => {
                    const matched = allSeeds.find((s) => s.id === sid)
                    return (
                      <button
                        key={sid}
                        type="button"
                        onClick={() => navigateToDetail(VIEWS.SEEDS, sid)}
                        className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-white dark:bg-zinc-900 border border-emerald-500/30 text-xs font-medium text-zinc-800 dark:text-zinc-200 hover:border-teal-500 cursor-pointer transition"
                      >
                        {matched ? (
                          <>
                            <span className="font-mono font-semibold">
                              #{matched.number}
                            </span>
                            <span>{matched.title}</span>
                          </>
                        ) : (
                          <span className="font-mono">{sid}</span>
                        )}
                        <ArrowUpRight size={12} />
                      </button>
                    )
                  })}
                </div>
              )}

              {/* Executive Summary Markdown (hidden when failed without a report) */}
              {(selectedRun.summary_markdown ||
                isSelectedRunActive ||
                !isSelectedRunFailed) && (
                <div className="flex flex-col gap-2">
                  <h4 className="text-xs font-bold uppercase tracking-wider text-zinc-500 dark:text-zinc-400">
                    Summary Report
                  </h4>
                  {selectedRun.summary_markdown ? (
                    <div className="p-4 sm:p-5 rounded-xl bg-zinc-50/80 dark:bg-zinc-950/60 border border-zinc-200/70 dark:border-zinc-800 text-sm">
                      <MarkdownContent content={selectedRun.summary_markdown} />
                    </div>
                  ) : isSelectedRunActive ? (
                    <div className="p-5 rounded-xl bg-sky-500/5 border border-sky-500/20 flex items-center gap-3 text-sm text-sky-700 dark:text-sky-300">
                      <Loader2 size={16} className="animate-spin shrink-0" />
                      <span>
                        Agent is running this routine. Live container output is
                        streaming below…
                      </span>
                    </div>
                  ) : (
                    <p className="text-sm text-zinc-500 dark:text-zinc-400">
                      No summary report was recorded for this run.
                    </p>
                  )}
                </div>
              )}

              {/* Output Artifacts (HTML dashboards, CSV/JSON exports, Markdown/Charts) */}
              {runArtifacts.length > 0 && (
                <RoutineRunArtifactsSection
                  runId={selectedRun.id}
                  artifacts={runArtifacts}
                />
              )}

              {/* Structured Findings */}
              {findingsList.length > 0 && (
                <div className="flex flex-col gap-3">
                  <div className="flex items-center justify-between gap-2 flex-wrap">
                    <div className="flex items-center gap-2">
                      <h4 className="text-xs font-bold uppercase tracking-wider text-zinc-500 dark:text-zinc-400">
                        Findings ({findingsList.length})
                      </h4>
                      {ignoredFindingSet.size > 0 && (
                        <span className="text-xs text-zinc-400 dark:text-zinc-500 tabular-nums">
                          · {ignoredFindingSet.size} ignored
                        </span>
                      )}
                    </div>

                    {canModify && (
                      <div className="flex items-center gap-2">
                        {runFindingsAcknowledged ? (
                          <div className="inline-flex items-center gap-2">
                            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-teal-500/10 text-teal-700 dark:text-teal-300 border border-teal-500/25 text-xs font-semibold">
                              <CheckCheck size={12} />
                              <span>Reviewed</span>
                            </span>
                            <button
                              type="button"
                              disabled={isAcknowledgingRun}
                              onClick={() => void handleAcknowledgeRun(false)}
                              className="text-xs font-medium text-zinc-500 hover:text-zinc-800 dark:hover:text-zinc-200 hover:underline cursor-pointer disabled:opacity-50"
                            >
                              Reopen
                            </button>
                          </div>
                        ) : (
                          <button
                            type="button"
                            disabled={isAcknowledgingRun}
                            onClick={() => void handleAcknowledgeRun(true, false)}
                            className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-zinc-100 hover:bg-zinc-200/80 dark:bg-zinc-800 dark:hover:bg-zinc-700/80 text-zinc-700 dark:text-zinc-300 border border-zinc-200 dark:border-zinc-700 text-xs font-semibold transition cursor-pointer disabled:opacity-50"
                          >
                            {isAcknowledgingRun ? (
                              <Loader2 size={12} className="animate-spin" />
                            ) : (
                              <CheckCheck size={12} className="text-teal-500" />
                            )}
                            <span>Mark reviewed</span>
                          </button>
                        )}
                      </div>
                    )}
                  </div>

                  <div className="flex flex-col gap-3">
                    {findingsList.map((finding, idx) => {
                      const fKey = `finding-${selectedRun.id}-${idx}`
                      const persistedSeedId = persistedPlantedByIdx[String(idx)]
                      const planted =
                        plantedSeedsByKey[fKey] ||
                        (persistedSeedId
                          ? allSeeds.find((s) => s.id === persistedSeedId) || null
                          : null)
                      const isIgnored = ignoredFindingSet.has(idx) && !planted && !persistedSeedId

                      return (
                        <div
                          key={fKey}
                          className={`p-4 rounded-xl border flex flex-col gap-2.5 transition ${
                            isIgnored
                              ? 'border-zinc-200/60 dark:border-zinc-800 bg-zinc-50/40 dark:bg-zinc-900/30 opacity-65'
                              : 'border-zinc-200/80 dark:border-zinc-700/80 bg-zinc-50/60 dark:bg-zinc-800/40'
                          }`}
                        >
                          <div className="flex items-start justify-between gap-2.5 flex-wrap">
                            <div className="flex items-center gap-2 flex-wrap min-w-0">
                              <span
                                className={`px-2 py-0.5 rounded-md text-xs font-semibold uppercase tracking-wide border ${getSeverityClasses(
                                  finding.severity
                                )}`}
                              >
                                {finding.severity}
                              </span>
                              <span
                                className={`text-sm font-semibold ${
                                  isIgnored
                                    ? 'line-through text-zinc-500 dark:text-zinc-400'
                                    : 'text-zinc-900 dark:text-zinc-100'
                                }`}
                              >
                                {finding.title}
                              </span>
                              {isIgnored && (
                                <span className="px-2 py-0.5 rounded-md bg-zinc-200/70 dark:bg-zinc-800 text-zinc-600 dark:text-zinc-400 text-xs font-medium">
                                  Ignored
                                </span>
                              )}
                            </div>
                            {finding.file_path && (
                              <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-md bg-zinc-200/70 dark:bg-zinc-900 font-mono text-xs text-zinc-700 dark:text-zinc-300">
                                <FileCode2 size={12} />
                                <span>{finding.file_path}</span>
                              </span>
                            )}
                          </div>

                          {finding.detail && !isIgnored && (
                            <p className="text-sm text-zinc-600 dark:text-zinc-300 leading-relaxed whitespace-pre-wrap">
                              {finding.detail}
                            </p>
                          )}

                          {canModify && (
                            <div className="flex items-center justify-between gap-2 flex-wrap pt-1">
                              <div className="flex items-center gap-2 flex-wrap">
                                {planted || persistedSeedId ? (
                                  <button
                                    type="button"
                                    onClick={() =>
                                      navigateToDetail(
                                        VIEWS.SEEDS,
                                        planted?.id || persistedSeedId!
                                      )
                                    }
                                    className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-emerald-500/12 border border-emerald-500/30 text-emerald-700 dark:text-emerald-300 text-xs font-semibold cursor-pointer"
                                  >
                                    <CheckCircle2 size={13} />
                                    <span>
                                      {planted
                                        ? `Planted #${planted.number} (${planted.status})`
                                        : `Planted Seed (${persistedSeedId})`}
                                    </span>
                                    <ArrowUpRight size={12} />
                                  </button>
                                ) : isIgnored ? (
                                  <button
                                    type="button"
                                    disabled={togglingFindingIdx === idx}
                                    onClick={() =>
                                      void handleToggleFindingIgnored(idx, false)
                                    }
                                    className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-zinc-100 hover:bg-zinc-200/80 dark:bg-zinc-800 dark:hover:bg-zinc-700/80 text-zinc-700 dark:text-zinc-300 text-xs font-semibold transition cursor-pointer disabled:opacity-50"
                                  >
                                    {togglingFindingIdx === idx ? (
                                      <Loader2 size={12} className="animate-spin" />
                                    ) : (
                                      <RotateCcw size={12} />
                                    )}
                                    <span>Undo ignore</span>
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
                                          findingIndex: idx,
                                        })
                                      }
                                      className="rounded-xl text-xs font-semibold inline-flex items-center gap-1.5 cursor-pointer"
                                    >
                                      {promotingKey === fKey ? (
                                        <Loader2 size={12} className="animate-spin" />
                                      ) : (
                                        <Sprout size={13} className="text-teal-500" />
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
                                          findingIndex: idx,
                                        })
                                      }
                                      className="text-xs font-medium text-zinc-500 hover:text-teal-600 dark:hover:text-teal-400 px-2 py-1 cursor-pointer transition"
                                    >
                                      {defaultPlantStaged
                                        ? 'or Auto-Start'
                                        : 'or Plant Staged'}
                                    </button>

                                    <Button
                                      size="sm"
                                      variant="ghost"
                                      isDisabled={Boolean(startingSessionKey)}
                                      onPress={() =>
                                        handleInvestigateInSession(fKey, finding)
                                      }
                                      className="rounded-xl text-xs font-semibold inline-flex items-center gap-1.5 text-zinc-600 dark:text-zinc-300 cursor-pointer"
                                    >
                                      {startingSessionKey === fKey ? (
                                        <Loader2 size={12} className="animate-spin" />
                                      ) : (
                                        <SquareTerminal size={13} />
                                      )}
                                      <span>Investigate</span>
                                    </Button>
                                  </>
                                )}
                              </div>

                              {!planted && !persistedSeedId && !isIgnored && (
                                <button
                                  type="button"
                                  disabled={togglingFindingIdx === idx}
                                  onClick={() =>
                                    void handleToggleFindingIgnored(idx, true)
                                  }
                                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-medium text-zinc-500 hover:text-zinc-800 dark:text-zinc-400 dark:hover:text-zinc-200 hover:bg-zinc-200/60 dark:hover:bg-zinc-700/60 transition cursor-pointer disabled:opacity-50"
                                >
                                  {togglingFindingIdx === idx ? (
                                    <Loader2 size={12} className="animate-spin" />
                                  ) : (
                                    <EyeOff size={12} />
                                  )}
                                  <span>Ignore</span>
                                </button>
                              )}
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
                <div className="flex flex-col gap-3">
                  <h4 className="text-xs font-bold uppercase tracking-wider text-zinc-500 dark:text-zinc-400 flex items-center gap-1.5">
                    <Sparkles size={13} className="text-teal-500" />
                    <span>Proposed Seed Drafts ({proposedSeeds.length})</span>
                  </h4>
                  <div className="flex flex-col gap-3">
                    {proposedSeeds.map((draft, idx) => {
                      const pKey = `proposal-${selectedRun.id}-${idx}`
                      const planted = plantedSeedsByKey[pKey]
                      return (
                        <div
                          key={pKey}
                          className="p-4 rounded-xl border border-teal-500/25 bg-teal-500/5 flex flex-col gap-2"
                        >
                          <div className="text-sm font-semibold text-zinc-900 dark:text-zinc-100">
                            {draft.title}
                          </div>
                          {draft.description && (
                            <p className="text-sm text-zinc-600 dark:text-zinc-300 leading-relaxed whitespace-pre-wrap">
                              {draft.description}
                            </p>
                          )}
                          {draft.rationale && (
                            <p className="text-xs text-zinc-500 dark:text-zinc-400">
                              Rationale: {draft.rationale}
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
                                  <CheckCircle2 size={13} />
                                  <span>
                                    Planted #{planted.number} ({planted.status})
                                  </span>
                                  <ArrowUpRight size={12} />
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
                                    className="rounded-xl text-xs font-semibold inline-flex items-center gap-1.5 cursor-pointer"
                                  >
                                    <Sprout size={13} className="text-teal-500" />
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
                                    className="rounded-xl text-xs font-semibold bg-teal-600 hover:bg-teal-500 text-white inline-flex items-center gap-1.5 cursor-pointer"
                                  >
                                    <Play size={12} />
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
                <div className="p-3.5 rounded-xl bg-zinc-100/80 dark:bg-zinc-800/60 border border-zinc-200/70 dark:border-zinc-700/60 text-sm">
                  <span className="font-semibold text-zinc-800 dark:text-zinc-200">
                    Carryover note for next run:{' '}
                  </span>
                  <span className="text-zinc-600 dark:text-zinc-300">
                    {carryoverNote}
                  </span>
                </div>
              )}

              {/* Collapsible Container Logs */}
              <div className="border-t border-zinc-200/70 dark:border-zinc-800 pt-3.5">
                <button
                  type="button"
                  onClick={() => setLogsExpanded((prev) => !prev)}
                  className="w-full flex items-center justify-between text-sm font-semibold text-zinc-700 dark:text-zinc-200 hover:text-zinc-900 dark:hover:text-zinc-100 cursor-pointer py-1"
                >
                  <span className="inline-flex items-center gap-2">
                    <Terminal size={14} className="text-zinc-400" />
                    <span>Execution Logs</span>
                    {isSelectedRunActive && (
                      <span className="px-2 py-0.5 rounded-md bg-sky-500/15 text-sky-600 dark:text-sky-300 text-xs font-semibold">
                        Live
                      </span>
                    )}
                  </span>
                  {logsExpanded ? (
                    <ChevronDown size={15} className="text-zinc-400" />
                  ) : (
                    <ChevronRight size={15} className="text-zinc-400" />
                  )}
                </button>

                {logsExpanded && (
                  <pre className="mt-2.5 p-4 rounded-xl bg-zinc-950 text-zinc-200 font-mono text-xs leading-relaxed overflow-x-auto max-h-96 overflow-y-auto border border-zinc-800 whitespace-pre-wrap">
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
            <Card className="p-10 text-center rounded-2xl border border-zinc-200/80 dark:border-zinc-700/80 bg-white/88 dark:bg-zinc-900/88 backdrop-blur-xl shadow-xs">
              <div className="flex flex-col items-center gap-3">
                <div className="w-11 h-11 rounded-2xl bg-teal-500/10 border border-teal-500/20 text-teal-600 dark:text-teal-400 flex items-center justify-center">
                  <CalendarClock size={20} />
                </div>
                <h3 className="font-heading text-base font-bold text-zinc-900 dark:text-zinc-100">
                  {runs.length === 0 ? 'No runs recorded yet' : 'No run selected'}
                </h3>
                <p className="text-sm text-zinc-500 dark:text-zinc-400 max-w-md leading-relaxed">
                  {runs.length === 0
                    ? 'Run this routine now or wait for the next schedule to inspect findings and logs.'
                    : 'Select a routine execution from the left panel to inspect its report and logs.'}
                </p>
              </div>
            </Card>
          )}

          {/* Collapsible Prompt & Configuration */}
          <Card className="p-4 sm:px-5 rounded-2xl border border-zinc-200/80 dark:border-zinc-700/80 bg-white/88 dark:bg-zinc-900/88 backdrop-blur-xl shadow-xs">
            <button
              type="button"
              onClick={() => setPromptExpanded((prev) => !prev)}
              className="w-full flex items-center justify-between text-sm font-semibold text-zinc-800 dark:text-zinc-200 cursor-pointer py-0.5"
            >
              <span className="inline-flex items-center gap-2">
                <Bot size={15} className="text-teal-500" />
                <span>Routine Instructions & Configuration</span>
              </span>
              {promptExpanded ? (
                <ChevronDown size={15} className="text-zinc-400" />
              ) : (
                <ChevronRight size={15} className="text-zinc-400" />
              )}
            </button>

            {promptExpanded && (
              <div className="mt-3.5 pt-3.5 border-t border-zinc-200/70 dark:border-zinc-800 flex flex-col gap-4">
                <div className="p-4 rounded-xl bg-zinc-50 dark:bg-zinc-900/70 border border-zinc-200 dark:border-zinc-800 text-sm text-zinc-800 dark:text-zinc-200">
                  <MarkdownContent content={routine.prompt} />
                </div>
                <div className="grid grid-cols-2 sm:grid-cols-3 gap-x-6 gap-y-3 text-sm">
                  <div>
                    <span className="block text-xs font-medium text-zinc-500 dark:text-zinc-400">
                      GitSeed MCP Access
                    </span>
                    <span className="font-medium text-zinc-800 dark:text-zinc-200">
                      {MCP_MODE_LABELS[routine.gitseed_mcp_mode]}
                    </span>
                  </div>
                  <div>
                    <span className="block text-xs font-medium text-zinc-500 dark:text-zinc-400">
                      Seed Creation Mode
                    </span>
                    <span className="font-medium text-zinc-800 dark:text-zinc-200">
                      {SEED_START_LABELS[routine.seed_start_mode]} (max{' '}
                      {routine.max_seeds_per_run}/run)
                    </span>
                  </div>
                  <div>
                    <span className="block text-xs font-medium text-zinc-500 dark:text-zinc-400">
                      Timeout & Retries
                    </span>
                    <span className="font-medium text-zinc-800 dark:text-zinc-200">
                      {routine.timeout_minutes} min · {routine.max_attempts} attempt
                      {routine.max_attempts === 1 ? '' : 's'}
                    </span>
                  </div>
                  <div>
                    <span className="block text-xs font-medium text-zinc-500 dark:text-zinc-400">
                      Auto-Pause Circuit Breaker
                    </span>
                    <span className="font-medium text-zinc-800 dark:text-zinc-200">
                      {routine.auto_pause_after_failures > 0
                        ? `After ${routine.auto_pause_after_failures} failures`
                        : 'Disabled'}
                    </span>
                  </div>
                  <div>
                    <span className="block text-xs font-medium text-zinc-500 dark:text-zinc-400">
                      Overlap Policy
                    </span>
                    <span className="font-medium text-zinc-800 dark:text-zinc-200 capitalize">
                      {routine.overlap_policy.replace('_', ' ')}
                    </span>
                  </div>
                  {routine.workspace_mode !== 'no_repo' && (
                    <div>
                      <span className="block text-xs font-medium text-zinc-500 dark:text-zinc-400">
                        Idle-Repo Optimization
                      </span>
                      <span className="font-medium text-zinc-800 dark:text-zinc-200">
                        {routine.skip_if_repo_unchanged
                          ? 'Skip when HEAD unchanged'
                          : 'Always run'}
                      </span>
                    </div>
                  )}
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

      <ConfirmDialog
        isOpen={archiveDialogOpen}
        title="Archive Routine"
        message={`Archive "${routine.name}"? Its schedule will stop firing immediately, while past execution reports and audit logs remain preserved.`}
        confirmText="Archive Routine"
        danger
        isLoading={isArchiving}
        onConfirm={() => void handleArchiveRoutine()}
        onCancel={() => setArchiveDialogOpen(false)}
      />
    </div>
  )
}
