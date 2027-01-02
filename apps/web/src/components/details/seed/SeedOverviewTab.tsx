import React, { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { api, ApiError } from '../../../api/client'
import { queryKeys } from '../../../api/queryClient'
import { useData } from '../../../context/DataContext'
import { AUTONOMY_LABELS } from '../../../utils/seeds'
import { SeedAttachmentsCard } from './SeedAttachmentsCard'
import { SeedDiscussionCard } from './SeedDiscussionCard'
import { SeedFollowUpSuggestionsCard } from './SeedFollowUpSuggestionsCard'
import { SeedMetadataSidebar } from './SeedMetadataSidebar'
import { SeedRelatedCard } from './SeedRelatedCard'
import { SeedDraftCompareModal } from './overview/SeedDraftCompareModal'
import { SeedPlanCard } from './overview/SeedPlanCard'
import { SeedReviewVerdictsCard } from './overview/SeedReviewVerdictsCard'
import { SeedSpecificationCard } from './overview/SeedSpecificationCard'
import { useJustUpdated } from './overview/useJustUpdated'
import type {
  ActivityEvent,
  Approval,
  Project,
  ProjectRepository,
  Run,
  Seed,
  SeedAutonomy,
  SeedChangesResponse,
  SeedComment,
  SeedStage,
} from '../../../types'

export interface SeedOverviewTabProps {
  seed: Seed
  project: Project | null
  primaryRepo: ProjectRepository | null
  repos?: ProjectRepository[]
  runs?: Run[]
  approvals?: Approval[]
  changes?: SeedChangesResponse | null
  seedEvents?: ActivityEvent[]
  ideateAgentHandle?: string
  maxAcceptanceCriteria?: number
  comments: SeedComment[]
  canContribute: boolean
  canManageProject: boolean
  onEditSeed: () => void
  onNewRelatedSeed?: () => void
  onRefresh: () => Promise<void>
  onOpenPullRequest?: () => void
  discussionExpandTrigger?: number
}

export const SeedOverviewTab: React.FC<SeedOverviewTabProps> = ({
  seed,
  project,
  primaryRepo,
  repos = [],
  runs = [],
  approvals = [],
  changes = null,
  seedEvents = [],
  ideateAgentHandle = '@ideator',
  maxAcceptanceCriteria = 6,
  comments,
  canContribute,
  canManageProject,
  onNewRelatedSeed,
  onRefresh,
  onOpenPullRequest,
  discussionExpandTrigger,
}) => {
  const queryClient = useQueryClient()
  const { users, agents } = useData()

  const isSeedOpen = seed.status !== 'merged' && seed.status !== 'closed'
  const canEditSpec =
    canContribute &&
    isSeedOpen &&
    (seed.stage === 'ideate' ||
      (seed.workflow_track === 'streamlined' && seed.stage === 'plan'))
  const canEditPlan =
    canContribute &&
    isSeedOpen &&
    (seed.stage === 'ideate' || seed.stage === 'plan')

  const [isEditingSpec, setIsEditingSpec] = useState(false)
  const [specDraft, setSpecDraft] = useState(seed.specification || '')
  const [isSavingSpec, setIsSavingSpec] = useState(false)
  const [isEditingCriteria, setIsEditingCriteria] = useState(false)
  const [criteriaDraft, setCriteriaDraft] = useState<string[]>(
    seed.acceptance_criteria
  )
  const [isSavingCriteria, setIsSavingCriteria] = useState(false)
  const [isEditingPlan, setIsEditingPlan] = useState(false)
  const [planDraft, setPlanDraft] = useState(seed.plan || '')
  const [isSavingPlan, setIsSavingPlan] = useState(false)

  const [showOriginalSubmission, setShowOriginalSubmission] = useState(false)
  const [isRestoringOriginal, setIsRestoringOriginal] = useState(false)
  const [selectingRunId, setSelectingRunId] = useState<string | null>(null)
  const [autonomyNotice, setAutonomyNotice] = useState<string | null>(null)
  const [saveError, setSaveError] = useState<string | null>(null)
  const [compareStage, setCompareStage] = useState<SeedStage | null>(null)
  const [compareRunAId, setCompareRunAId] = useState<string>('')
  const [compareRunBId, setCompareRunBId] = useState<string>('')

  const getAllStageRuns = (targetStage: SeedStage): Run[] =>
    [...runs]
      .filter((r) => r.stage === targetStage && r.status !== 'cancelled')
      .sort(
        (a, b) =>
          new Date(a.created_at || 0).getTime() -
          new Date(b.created_at || 0).getTime()
      )

  const ideateAllRuns = getAllStageRuns('ideate')
  const planAllRuns = getAllStageRuns('plan')
  const executeAllRuns = getAllStageRuns('execute')
  const reviewAllRuns = getAllStageRuns('review')

  const openCompareModal = (targetStage: SeedStage) => {
    const stageRuns = getAllStageRuns(targetStage)
    if (stageRuns.length < 2) return
    const runA = stageRuns[stageRuns.length - 2]
    const runB = stageRuns[stageRuns.length - 1]
    setCompareStage(targetStage)
    setCompareRunAId(runA.id)
    setCompareRunBId(runB.id)
  }

  const getStageCycleRuns = (targetStage: SeedStage): Run[] => {
    const stageRuns = getAllStageRuns(targetStage)
    if (stageRuns.length === 0) return []

    const stageEnteredMs =
      seed.stage === targetStage && seed.stage_entered_at
        ? new Date(seed.stage_entered_at).getTime()
        : 0
    const latestChangesReqMs = Math.max(
      0,
      ...approvals
        .filter(
          (a) =>
            a.stage === targetStage &&
            a.decision === 'changes_requested' &&
            Boolean(a.created_at)
        )
        .map((a) => new Date(a.created_at!).getTime())
        .filter((ms) => Number.isFinite(ms))
    )
    const cycleStartMs = Math.max(stageEnteredMs, latestChangesReqMs)
    if (!cycleStartMs) return stageRuns

    const filtered = stageRuns.filter((r) => {
      if (!r.created_at) return true
      const createdMs = new Date(r.created_at).getTime()
      return !Number.isFinite(createdMs) || createdMs >= cycleStartMs - 1000
    })
    return filtered.length > 0 ? filtered : stageRuns
  }

  const ideateCycleRuns = getStageCycleRuns('ideate')
  const planCycleRuns = getStageCycleRuns('plan')
  const reviewCycleRuns = getStageCycleRuns('review')

  const activeRun = runs.find(
    (r) =>
      r.stage === seed.stage &&
      (r.status === 'running' || r.status === 'starting')
  )
  const activeAgent = activeRun?.agent_id
    ? agents.find((a) => a.id === activeRun.agent_id)
    : undefined
  const workingHandle = activeAgent ? `@${activeAgent.handle}` : ideateAgentHandle
  const isSpecWorking = seed.status === 'running' && seed.stage === 'ideate'
  const isPlanWorking = seed.status === 'running' && seed.stage === 'plan'
  const isReviewWorking = seed.status === 'running' && seed.stage === 'review'
  const specUpdatedBy = useJustUpdated(
    isSpecWorking,
    `${seed.title}\n${seed.description || ''}\n${seed.specification || ''}\n${seed.acceptance_criteria.join('\n')}`,
    workingHandle
  )
  const planUpdatedBy = useJustUpdated(
    isPlanWorking,
    seed.plan || '',
    workingHandle
  )

  const createdEvent = seedEvents.find((ev) => ev.type === 'seed.created')
  const earliestIdeateRun = [...runs]
    .filter((r) => r.stage === 'ideate' && r.output)
    .sort((a, b) => a.attempt - b.attempt)[0]
  const ideateRunOutput = (earliestIdeateRun?.output || {}) as Record<
    string,
    unknown
  >

  const originalTitle =
    (typeof createdEvent?.data?.title === 'string' &&
      createdEvent.data.title.trim()) ||
    (typeof ideateRunOutput.previous_title === 'string' &&
      ideateRunOutput.previous_title.trim()) ||
    null
  const originalDescription =
    (typeof createdEvent?.data?.description === 'string' &&
      createdEvent.data.description.trim()) ||
    (typeof ideateRunOutput.previous_description === 'string' &&
      ideateRunOutput.previous_description.trim()) ||
    null
  const rawOriginalCriteria =
    (Array.isArray(createdEvent?.data?.acceptance_criteria)
      ? createdEvent?.data?.acceptance_criteria
      : null) ??
    (Array.isArray(ideateRunOutput.previous_acceptance_criteria)
      ? ideateRunOutput.previous_acceptance_criteria
      : [])
  const originalCriteria = (rawOriginalCriteria as unknown[])
    .map((item) => String(item || '').trim())
    .filter(Boolean)

  const wasTitleRefined = Boolean(
    originalTitle && originalTitle !== seed.title.trim()
  )
  const wasDescriptionRefined = Boolean(
    originalDescription && originalDescription !== (seed.description || '').trim()
  )
  const wasCriteriaRefined =
    originalCriteria.length > 0 &&
    JSON.stringify(originalCriteria) !== JSON.stringify(seed.acceptance_criteria)
  const hasOriginalRefinementDiff =
    wasTitleRefined || wasDescriptionRefined || wasCriteriaRefined
  const hasUserDraft = Boolean(
    originalTitle || originalDescription || originalCriteria.length > 0
  )

  const succeededIdeateRuns = ideateCycleRuns.filter(
    (r) => r.status === 'succeeded'
  )
  const explicitlySelectedIdeateRun = succeededIdeateRuns.find(
    (r) => ((r.output || {}) as Record<string, unknown>).selected === true
  )
  const allIdeateRunsExplicitlyUnselected =
    succeededIdeateRuns.length > 0 &&
    succeededIdeateRuns.every(
      (r) => ((r.output || {}) as Record<string, unknown>).selected === false
    )
  const isYourDraftSelected =
    allIdeateRunsExplicitlyUnselected ||
    (succeededIdeateRuns.length > 0 &&
      !explicitlySelectedIdeateRun &&
      !seed.specification)
  const activeIdeateRunId = isYourDraftSelected
    ? 'original'
    : explicitlySelectedIdeateRun?.id ||
      succeededIdeateRuns
        .slice()
        .reverse()
        .find((r) => {
          const out = (r.output || {}) as Record<string, unknown>
          return (
            typeof out.specification === 'string' &&
            out.specification.trim() === (seed.specification || '').trim()
          )
        })?.id ||
      succeededIdeateRuns[succeededIdeateRuns.length - 1]?.id ||
      null

  const succeededPlanRuns = planCycleRuns.filter((r) => r.status === 'succeeded')
  const explicitlySelectedPlanRun = succeededPlanRuns.find(
    (r) => ((r.output || {}) as Record<string, unknown>).selected === true
  )
  const activePlanRunId =
    explicitlySelectedPlanRun?.id ||
    succeededPlanRuns
      .slice()
      .reverse()
      .find((r) => {
        const out = (r.output || {}) as Record<string, unknown>
        return (
          typeof out.plan === 'string' &&
          out.plan.trim() === (seed.plan || '').trim()
        )
      })?.id ||
    succeededPlanRuns[succeededPlanRuns.length - 1]?.id ||
    null

  const formatErrMessage = (err: unknown, fallback: string): string =>
    err instanceof ApiError
      ? err.detail
      : err instanceof Error
        ? err.message
        : fallback

  const handleSelectDraftRun = async (
    runIdOrOriginal: string,
    stage: 'ideate' | 'plan'
  ) => {
    if (selectingRunId) return
    if (stage === 'ideate' && !canEditSpec) {
      if (runIdOrOriginal === 'original') {
        setShowOriginalSubmission((prev) => !prev)
      }
      return
    }
    if (stage === 'plan' && !canEditPlan) return

    setSelectingRunId(runIdOrOriginal)
    setSaveError(null)
    try {
      const updated = await api.seeds.selectRun(seed.id, runIdOrOriginal)
      if (stage === 'ideate') {
        setSpecDraft(updated.specification || '')
        setCriteriaDraft(
          updated.acceptance_criteria.length > 0
            ? [...updated.acceptance_criteria]
            : ['']
        )
        setShowOriginalSubmission(runIdOrOriginal === 'original')
      } else if (stage === 'plan') {
        setPlanDraft(updated.plan || '')
      }
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.seeds }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.seedDetail(seed.id),
        }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.seedTasks(seed.id),
        }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.seedActivity(seed.id),
        }),
        queryClient.invalidateQueries({ queryKey: queryKeys.runs }),
      ])
      await onRefresh()
    } catch (err) {
      setSaveError(formatErrMessage(err, 'Failed to select draft run.'))
    } finally {
      setSelectingRunId(null)
    }
  }

  const handleRestoreOriginalSubmission = async () => {
    if (!canEditSpec || isRestoringOriginal) return
    setIsRestoringOriginal(true)
    try {
      await handleSelectDraftRun('original', 'ideate')
    } finally {
      setIsRestoringOriginal(false)
    }
  }

  const resolveActorName = (actorType: string, actorId: string | null) => {
    if (!actorId) return 'System'
    if (actorType === 'agent') {
      const a = agents.find((ag) => ag.id === actorId)
      return a ? `@${a.handle}` : actorId
    }
    const u = users.find((usr) => usr.id === actorId)
    return u ? u.preferred_name || u.name || u.email : actorId
  }

  const resolveRunAgentHandle = (run: Run): string => {
    if (run.agent_id) {
      const a = agents.find((ag) => ag.id === run.agent_id)
      if (a) return `@${a.handle}`
    }
    return '@agent'
  }

  const handleStartEditSpec = () => {
    if (!canEditSpec) return
    setSpecDraft(seed.specification || '')
    setIsEditingSpec(true)
  }

  const handleSaveSpec = async () => {
    if (!canEditSpec || isSavingSpec) return
    setIsSavingSpec(true)
    setSaveError(null)
    try {
      await api.seeds.update(seed.id, {
        specification: specDraft.trim(),
      })
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.seeds }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.seedDetail(seed.id),
        }),
      ])
      setIsEditingSpec(false)
      await onRefresh()
    } catch (err) {
      setSaveError(formatErrMessage(err, 'Failed to save specification.'))
    } finally {
      setIsSavingSpec(false)
    }
  }

  const handleStartEditCriteria = () => {
    if (!canEditSpec) return
    setCriteriaDraft(
      seed.acceptance_criteria.length > 0
        ? [...seed.acceptance_criteria]
        : ['']
    )
    setIsEditingCriteria(true)
  }

  const handleSaveCriteria = async () => {
    if (!canEditSpec || isSavingCriteria) return
    setIsSavingCriteria(true)
    setSaveError(null)
    try {
      const cleaned = criteriaDraft.map((c) => c.trim()).filter(Boolean)
      await api.seeds.update(seed.id, {
        acceptance_criteria: cleaned,
      })
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.seeds }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.seedDetail(seed.id),
        }),
      ])
      setIsEditingCriteria(false)
      await onRefresh()
    } catch (err) {
      setSaveError(formatErrMessage(err, 'Failed to save acceptance criteria.'))
    } finally {
      setIsSavingCriteria(false)
    }
  }

  const handleStartEditPlan = () => {
    if (!canEditPlan) return
    setPlanDraft(seed.plan || '')
    setIsEditingPlan(true)
  }

  const handleSavePlan = async () => {
    setIsSavingPlan(true)
    setSaveError(null)
    try {
      await api.seeds.update(seed.id, {
        plan: planDraft.trim() || null,
      })
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.seeds }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.seedDetail(seed.id),
        }),
      ])
      setIsEditingPlan(false)
      await onRefresh()
    } catch (err) {
      setSaveError(formatErrMessage(err, 'Failed to save implementation plan.'))
    } finally {
      setIsSavingPlan(false)
    }
  }

  const handleAutonomyChange = async (nextAutonomy: SeedAutonomy) => {
    if (nextAutonomy === seed.autonomy || !canContribute) return
    const previousAutonomy = seed.autonomy
    setSaveError(null)
    try {
      await api.seeds.update(seed.id, { autonomy: nextAutonomy })
      setAutonomyNotice(
        `Changed from ${AUTONOMY_LABELS[previousAutonomy]} to ${AUTONOMY_LABELS[nextAutonomy]}.`
      )
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.seeds }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.seedDetail(seed.id),
        }),
        queryClient.invalidateQueries({ queryKey: queryKeys.activity }),
      ])
      await onRefresh()
    } catch (err) {
      setSaveError(formatErrMessage(err, 'Failed to update seed autonomy.'))
    }
  }

  const showIdeateDraftPills =
    ideateCycleRuns.length > 1 ||
    (ideateCycleRuns.length === 1 && hasUserDraft && hasOriginalRefinementDiff)
  const showPlanDraftPills = planCycleRuns.length > 1
  const showReviewSection =
    reviewCycleRuns.length > 0 &&
    (seed.stage === 'review' ||
      seed.stage === 'merge' ||
      seed.status === 'merged')
  const anyReviewHasBlockingFindings = reviewCycleRuns.some(
    (r) =>
      r.status === 'succeeded' &&
      ((r.output || {}) as Record<string, unknown>).approved === false
  )

  return (
    <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
      <div className="lg:col-span-8 min-w-0 flex flex-col gap-6">
        {saveError && (
          <div className="p-3.5 rounded-xl bg-rose-500/10 border border-rose-500/30 text-xs sm:text-sm text-rose-700 dark:text-rose-300 font-medium flex items-center justify-between gap-3">
            <span>{saveError}</span>
            <button
              type="button"
              onClick={() => setSaveError(null)}
              className="text-xs font-semibold text-rose-600 dark:text-rose-300 hover:underline shrink-0 cursor-pointer"
            >
              Dismiss
            </button>
          </div>
        )}

        <SeedSpecificationCard
          seed={seed}
          canEditSpec={canEditSpec}
          isSpecWorking={isSpecWorking}
          workingHandle={workingHandle}
          specUpdatedBy={specUpdatedBy}
          ideateAgentHandle={ideateAgentHandle}
          maxAcceptanceCriteria={maxAcceptanceCriteria}
          ideateCycleRuns={ideateCycleRuns}
          ideateAllRunsCount={ideateAllRuns.length}
          showIdeateDraftPills={showIdeateDraftPills}
          activeIdeateRunId={activeIdeateRunId}
          selectingRunId={selectingRunId}
          hasUserDraft={hasUserDraft}
          hasOriginalRefinementDiff={hasOriginalRefinementDiff}
          wasTitleRefined={wasTitleRefined}
          originalTitle={originalTitle}
          originalDescription={originalDescription}
          wasCriteriaRefined={wasCriteriaRefined}
          originalCriteria={originalCriteria}
          showOriginalSubmission={showOriginalSubmission}
          onToggleOriginalSubmission={() =>
            setShowOriginalSubmission((prev) => !prev)
          }
          isRestoringOriginal={isRestoringOriginal}
          onRestoreOriginalSubmission={() =>
            void handleRestoreOriginalSubmission()
          }
          onSelectIdeateDraft={(runIdOrOriginal) =>
            void handleSelectDraftRun(runIdOrOriginal, 'ideate')
          }
          onOpenCompareIdeate={() => openCompareModal('ideate')}
          resolveRunAgentHandle={resolveRunAgentHandle}
          isEditingSpec={isEditingSpec}
          specDraft={specDraft}
          onChangeSpecDraft={setSpecDraft}
          isSavingSpec={isSavingSpec}
          onStartEditSpec={handleStartEditSpec}
          onCancelEditSpec={() => setIsEditingSpec(false)}
          onSaveSpec={() => void handleSaveSpec()}
          isEditingCriteria={isEditingCriteria}
          criteriaDraft={criteriaDraft}
          onChangeCriteriaDraft={setCriteriaDraft}
          isSavingCriteria={isSavingCriteria}
          onStartEditCriteria={handleStartEditCriteria}
          onCancelEditCriteria={() => setIsEditingCriteria(false)}
          onSaveCriteria={() => void handleSaveCriteria()}
        />

        {(seed.stage !== 'ideate' || Boolean(seed.plan)) && (
          <SeedPlanCard
            seed={seed}
            canEditPlan={canEditPlan}
            isPlanWorking={isPlanWorking}
            workingHandle={workingHandle}
            planUpdatedBy={planUpdatedBy}
            planCycleRuns={planCycleRuns}
            planAllRunsCount={planAllRuns.length}
            executeAllRunsCount={executeAllRuns.length}
            showPlanDraftPills={showPlanDraftPills}
            activePlanRunId={activePlanRunId}
            selectingRunId={selectingRunId}
            resolveRunAgentHandle={resolveRunAgentHandle}
            onSelectPlanDraft={(runId) => void handleSelectDraftRun(runId, 'plan')}
            onOpenComparePlan={() => openCompareModal('plan')}
            onOpenCompareExecute={() => openCompareModal('execute')}
            isEditingPlan={isEditingPlan}
            planDraft={planDraft}
            onChangePlanDraft={setPlanDraft}
            isSavingPlan={isSavingPlan}
            onStartEditPlan={handleStartEditPlan}
            onCancelEditPlan={() => setIsEditingPlan(false)}
            onSavePlan={() => void handleSavePlan()}
          />
        )}

        {showReviewSection && (
          <SeedReviewVerdictsCard
            reviewCycleRuns={reviewCycleRuns}
            reviewAllRunsCount={reviewAllRuns.length}
            isReviewWorking={isReviewWorking}
            anyReviewHasBlockingFindings={anyReviewHasBlockingFindings}
            agents={agents}
            onOpenCompareReview={() => openCompareModal('review')}
          />
        )}

        <SeedFollowUpSuggestionsCard
          seed={seed}
          canContribute={canContribute}
        />

        <SeedDiscussionCard
          seedId={seed.id}
          comments={comments}
          canContribute={canContribute}
          canManageProject={canManageProject}
          resolveActorName={resolveActorName}
          onRefresh={onRefresh}
          expandTrigger={discussionExpandTrigger}
        />
      </div>

      <div className="lg:col-span-4 min-w-0 flex flex-col gap-6">
        <SeedMetadataSidebar
          seed={seed}
          project={project}
          primaryRepo={primaryRepo}
          repos={repos}
          runs={runs}
          changes={changes}
          seedEvents={seedEvents}
          canContribute={canContribute}
          autonomyNotice={autonomyNotice}
          onAutonomyChange={(next) => void handleAutonomyChange(next)}
          resolveActorName={resolveActorName}
          onOpenPullRequest={onOpenPullRequest}
        />
        <SeedAttachmentsCard seed={seed} canContribute={canContribute} />
        <SeedRelatedCard
          seed={seed}
          canContribute={canContribute}
          onNewRelatedSeed={onNewRelatedSeed}
        />
      </div>

      <SeedDraftCompareModal
        compareStage={compareStage}
        compareRunAId={compareRunAId}
        compareRunBId={compareRunBId}
        onChangeCompareRunAId={setCompareRunAId}
        onChangeCompareRunBId={setCompareRunBId}
        onSwitchCompareStage={openCompareModal}
        onClose={() => setCompareStage(null)}
        getAllStageRuns={getAllStageRuns}
        agents={agents}
        resolveRunAgentHandle={resolveRunAgentHandle}
        canEditSpec={canEditSpec}
        canEditPlan={canEditPlan}
        activeIdeateRunId={activeIdeateRunId}
        activePlanRunId={activePlanRunId}
        selectingRunId={selectingRunId}
        onSelectDraftRun={(runId, st) => void handleSelectDraftRun(runId, st)}
      />
    </div>
  )
}
