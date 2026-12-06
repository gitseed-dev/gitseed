import { useCallback, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { api, ApiError } from '../../../api/client'
import { queryKeys } from '../../../api/queryClient'
import { VIEWS, type ViewType } from '../../../constants'
import { buildDuplicateRoutinePayload } from '../../../utils/routines'
import type {
  Project,
  Routine,
  RoutineFindingItem,
  RoutineRun,
  Seed,
} from '../../../types'

export type RunHistoryFilter = 'all' | 'findings' | 'failed' | 'manual'

interface UseRoutineActionsOptions {
  routineId: string
  routine: Routine | undefined
  selectedRun: RoutineRun | null
  projects: Project[]
  navigateToDetail: (
    view: ViewType,
    id: string,
    subTab?: string,
    queryParams?: Record<string, string>
  ) => void
  refreshData: () => Promise<void>
  onOpenRunModal: () => void
  onSelectCreatedRun: (runId: string) => void
  onCloseArchiveDialog: () => void
}

export function useRoutineActions({
  routineId,
  routine,
  selectedRun,
  projects,
  navigateToDetail,
  refreshData,
  onOpenRunModal,
  onSelectCreatedRun,
  onCloseArchiveDialog,
}: UseRoutineActionsOptions) {
  const queryClient = useQueryClient()

  const [isTriggering, setIsTriggering] = useState(false)
  const [isCancelling, setIsCancelling] = useState(false)
  const [isTogglingEnabled, setIsTogglingEnabled] = useState(false)
  const [isArchiving, setIsArchiving] = useState(false)
  const [isRestoring, setIsRestoring] = useState(false)
  const [isDuplicating, setIsDuplicating] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)

  const [promotingKey, setPromotingKey] = useState<string | null>(null)
  const [plantedSeedsByKey, setPlantedSeedsByKey] = useState<Record<string, Seed>>({})
  const [startingSessionKey, setStartingSessionKey] = useState<string | null>(null)
  const [togglingFindingIdx, setTogglingFindingIdx] = useState<number | null>(null)
  const [isAcknowledgingRun, setIsAcknowledgingRun] = useState(false)

  const invalidateRoutineData = useCallback(async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['routines'] }),
      queryClient.invalidateQueries({ queryKey: queryKeys.routineDetail(routineId) }),
      queryClient.invalidateQueries({ queryKey: queryKeys.routineRuns(routineId) }),
      queryClient.invalidateQueries({ queryKey: queryKeys.agents }),
    ])
  }, [queryClient, routineId])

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
      onOpenRunModal()
      return
    }
    setIsTriggering(true)
    setActionError(null)
    try {
      const created = await api.routines.runNow(routine.id, {})
      onSelectCreatedRun(created.id)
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
      const created = await api.routines.create(buildDuplicateRoutinePayload(routine))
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
      onCloseArchiveDialog()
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

  return {
    isTriggering,
    isCancelling,
    isTogglingEnabled,
    isArchiving,
    isRestoring,
    isDuplicating,
    actionError,
    setActionError,
    promotingKey,
    plantedSeedsByKey,
    startingSessionKey,
    togglingFindingIdx,
    isAcknowledgingRun,
    invalidateRoutineData,
    handleToggleEnabled,
    handleQuickRunNow,
    handleCancelRun,
    handleDuplicateRoutine,
    handleArchiveRoutine,
    handleRestoreRoutine,
    handlePlantSeed,
    handleToggleFindingIgnored,
    handleAcknowledgeRun,
    handleInvestigateInSession,
  }
}

