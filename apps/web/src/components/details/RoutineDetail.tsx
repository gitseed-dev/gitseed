import React, { useEffect, useMemo, useState } from 'react'
import { Loader2 } from 'lucide-react'
import { Button, Card } from '@heroui/react'
import { useQuery } from '@tanstack/react-query'
import { api } from '../../api/client'
import { queryKeys } from '../../api/queryClient'
import { VIEWS } from '../../constants'
import { useAuth } from '../../context/AuthContext'
import { useData } from '../../context/DataContext'
import { useNowTicker } from '../../hooks/useNowTicker'
import { canUserContributeToProject } from '../../utils/projects'
import { isRoutineRunActive } from '../../utils/routines'
import { ConfirmDialog } from '../common/ConfirmDialog'
import { RoutineDrawer } from '../modals/RoutineDrawer'
import { RunNowModal } from '../modals/RunNowModal'
import { RoutineConfigCard } from './routine/RoutineConfigCard'
import { RoutineHeaderStrip } from './routine/RoutineHeaderStrip'
import { RoutineRunHistoryList } from './routine/RoutineRunHistoryList'
import { RoutineRunInspector } from './routine/RoutineRunInspector'
import {
  useRoutineActions,
  type RunHistoryFilter,
} from './routine/useRoutineActions'
import type { RoutineRun, RoutineUsedCarryover } from '../../types'

export interface RoutineDetailProps {
  routineId: string
  initialRunId?: string | null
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

  const nowMs = useNowTicker(5_000)
  const [historyFilter, setHistoryFilter] = useState<RunHistoryFilter>('all')
  const [selectedRunId, setSelectedRunId] = useState<string | null>(initialRunId)
  const [editDrawerOpen, setEditDrawerOpen] = useState(false)
  const [focusCostCapOnOpen, setFocusCostCapOnOpen] = useState(false)
  const [runModalOpen, setRunModalOpen] = useState(false)
  const [logsExpanded, setLogsExpanded] = useState(false)
  const [promptExpanded, setPromptExpanded] = useState(false)
  const [archiveDialogOpen, setArchiveDialogOpen] = useState(false)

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
        return runs.filter((r) => r.trigger === 'manual')
      case 'all':
      default:
        return runs
    }
  }, [runs, historyFilter])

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

  const fallbackUsedCarryover = useMemo<RoutineUsedCarryover | null>(() => {
    if (!selectedRun) return null
    const idx = runs.findIndex((r) => r.id === selectedRun.id)
    if (idx < 0) return null
    for (let i = idx + 1; i < runs.length; i += 1) {
      const older = runs[i]
      if (
        older.status === 'succeeded' &&
        typeof older.output?.carryover_note === 'string' &&
        older.output.carryover_note.trim()
      ) {
        return {
          note: older.output.carryover_note.trim(),
          from_run_at: older.finished_at || older.started_at || older.created_at,
          from_run_id: older.id,
        }
      }
    }
    return null
  }, [runs, selectedRun])

  const isSelectedRunActive = isRoutineRunActive(selectedRun?.status)
  const isSelectedRunFailed =
    selectedRun?.status === 'failed' || selectedRun?.status === 'timed_out'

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

  const actions = useRoutineActions({
    routineId,
    routine,
    selectedRun,
    projects,
    navigateToDetail,
    refreshData,
    onOpenRunModal: () => setRunModalOpen(true),
    onSelectCreatedRun: (createdId) => {
      setHistoryFilter('all')
      setSelectedRunId(createdId)
    },
    onCloseArchiveDialog: () => setArchiveDialogOpen(false),
  })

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

  return (
    <div className="flex flex-col gap-6 max-w-7xl mx-auto pb-16">
      <RoutineHeaderStrip
        routine={routine}
        project={project}
        assignedAgent={assignedAgent}
        canModify={canModify}
        activeRun={activeRun}
        selectedRunId={selectedRun?.id || null}
        passRateStats={passRateStats}
        nowMs={nowMs}
        isTogglingEnabled={actions.isTogglingEnabled}
        isCancelling={actions.isCancelling}
        isTriggering={actions.isTriggering}
        isDuplicating={actions.isDuplicating}
        isRestoring={actions.isRestoring}
        actionError={actions.actionError}
        onDismissError={() => actions.setActionError(null)}
        onBackToRoutines={() => setActiveView(VIEWS.ROUTINES)}
        onToggleEnabled={(nextEnabled) => void actions.handleToggleEnabled(nextEnabled)}
        onOpenEdit={() => {
          setFocusCostCapOnOpen(false)
          setEditDrawerOpen(true)
        }}
        onOpenSetCap={() => {
          setFocusCostCapOnOpen(true)
          setEditDrawerOpen(true)
        }}
        onOpenRunModal={() => setRunModalOpen(true)}
        onQuickRunNow={() => void actions.handleQuickRunNow()}
        onCancelRun={(runId) => void actions.handleCancelRun(runId)}
        onDuplicate={() => void actions.handleDuplicateRoutine()}
        onOpenArchiveDialog={() => setArchiveDialogOpen(true)}
        onRestore={() => void actions.handleRestoreRoutine()}
        onSelectSparkRun={(runId) => {
          setHistoryFilter('all')
          setSelectedRunId(runId)
        }}
      />

      <div className="flex flex-col lg:flex-row gap-6 items-start">
        {(runs.length > 0 || isRunsLoading) && (
          <RoutineRunHistoryList
            routine={routine}
            runs={runs}
            filteredRuns={filteredRuns}
            selectedRunId={selectedRun?.id || null}
            historyFilter={historyFilter}
            isRunsLoading={isRunsLoading}
            canModify={canModify}
            nowMs={nowMs}
            onSelectFilter={setHistoryFilter}
            onSelectRun={setSelectedRunId}
            onQuickRunNow={() => void actions.handleQuickRunNow()}
          />
        )}

        <div className="flex-1 w-full flex flex-col gap-5 min-w-0">
          <RoutineRunInspector
            routine={routine}
            runsCount={runs.length}
            selectedRun={selectedRun}
            fallbackUsedCarryover={fallbackUsedCarryover}
            runAgent={runAgent}
            triggeredByUser={triggeredByUser}
            allSeeds={allSeeds}
            canModify={canModify}
            nowMs={nowMs}
            logsExpanded={logsExpanded}
            runLogs={runLogs}
            isCancelling={actions.isCancelling}
            promotingKey={actions.promotingKey}
            plantedSeedsByKey={actions.plantedSeedsByKey}
            startingSessionKey={actions.startingSessionKey}
            togglingFindingIdx={actions.togglingFindingIdx}
            isAcknowledgingRun={actions.isAcknowledgingRun}
            onToggleLogsExpanded={() => setLogsExpanded((prev) => !prev)}
            onCancelRun={(runId) => void actions.handleCancelRun(runId)}
            onNavigateToSeed={(seedId) => navigateToDetail(VIEWS.SEEDS, seedId)}
            onAcknowledgeRun={(ack, ignoreRem) =>
              void actions.handleAcknowledgeRun(ack, ignoreRem)
            }
            onToggleFindingIgnored={(idx, nextIgnored) =>
              void actions.handleToggleFindingIgnored(idx, nextIgnored)
            }
            onPlantSeed={(key, payload) => void actions.handlePlantSeed(key, payload)}
            onInvestigateInSession={(key, finding) =>
              void actions.handleInvestigateInSession(key, finding)
            }
          />

          <RoutineConfigCard
            routine={routine}
            expanded={promptExpanded}
            onToggleExpanded={() => setPromptExpanded((prev) => !prev)}
          />
        </div>
      </div>

      <RoutineDrawer
        isOpen={editDrawerOpen}
        onClose={() => {
          setEditDrawerOpen(false)
          setFocusCostCapOnOpen(false)
        }}
        routineToEdit={routine}
        focusCostCap={focusCostCapOnOpen}
        onSaved={() => {
          void actions.invalidateRoutineData()
        }}
      />

      <RunNowModal
        isOpen={runModalOpen}
        onClose={() => setRunModalOpen(false)}
        routine={routine}
        onTriggered={(created) => {
          setHistoryFilter('all')
          setSelectedRunId(created.id)
          void actions.invalidateRoutineData()
        }}
      />

      <ConfirmDialog
        isOpen={archiveDialogOpen}
        title="Archive Routine"
        message={`Archive "${routine.name}"? Its schedule will stop firing immediately, while past execution reports and audit logs remain preserved.`}
        confirmText="Archive Routine"
        danger
        isLoading={actions.isArchiving}
        onConfirm={() => void actions.handleArchiveRoutine()}
        onCancel={() => setArchiveDialogOpen(false)}
      />
    </div>
  )
}
