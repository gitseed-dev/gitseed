import React, { useMemo, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertCircle,
  AlertTriangle,
  Bot,
  Check,
  Edit2,
  Layers,
  Lock,
  RotateCcw,
  ShieldCheck,
  Star,
  Zap,
} from 'lucide-react'
import { api, ApiError } from '../../../api/client'
import { queryKeys } from '../../../api/queryClient'
import { ActionMenu } from '../../common/ActionMenu'
import { StageBadge } from '../../common/StageBadge'
import {
  EntityTableCard,
  EntityTableHeaderRow,
} from '../../layout/EntityPageLayout'
import { PolicyDrawer } from '../../modals/PolicyDrawer'
import { useData } from '../../../context/DataContext'
import { useTranslation } from '../../../context/I18nContext'
import {
  formatRoleLabel,
  ORDERED_STAGES,
  STAGE_METADATA,
} from '../../../utils/policies'
import type {
  Project,
  ProjectPolicyAttachment,
  SeedStage,
  StagePolicy,
} from '../../../types'

export interface ProjectPoliciesTabProps {
  project: Project
  effectivePolicies: StagePolicy[]
  canManage: boolean
}

export const ProjectPoliciesTab: React.FC<ProjectPoliciesTabProps> = ({
  project,
  effectivePolicies,
  canManage,
}) => {
  const queryClient = useQueryClient()
  const { agents, policyDefinitions } = useData()
  const { t } = useTranslation()

  const attachedPolicies: ProjectPolicyAttachment[] = useMemo(() => {
    if (project.attached_policies && project.attached_policies.length > 0) {
      return project.attached_policies
    }
    const orgDef =
      policyDefinitions.find((d) => d.is_org_default) || policyDefinitions[0]
    if (orgDef) {
      return [
        {
          policy_id: orgDef.id,
          policy_slug: orgDef.slug,
          policy_name: orgDef.name,
          is_default: true,
          position: 0,
        },
      ]
    }
    return [
      {
        policy_id: 'plc_default00000',
        policy_slug: 'default',
        policy_name: 'Default',
        is_default: true,
        position: 0,
      },
    ]
  }, [project.attached_policies, policyDefinitions])

  const defaultAttachedPolicyId =
    project.default_policy_id ||
    attachedPolicies.find((p) => p.is_default)?.policy_id ||
    attachedPolicies[0]?.policy_id ||
    null

  const [inspectedPolicyId, setInspectedPolicyId] = useState<string | null>(
    null
  )
  const [selectedStage, setSelectedStage] = useState<SeedStage | null>(null)
  const [drawerOpen, setDrawerOpen] = useState(false)
  const [attachError, setAttachError] = useState<string | null>(null)
  const [isUpdatingAttached, setIsUpdatingAttached] = useState(false)

  const activePolicyId = useMemo(() => {
    if (
      inspectedPolicyId &&
      attachedPolicies.some((a) => a.policy_id === inspectedPolicyId)
    ) {
      return inspectedPolicyId
    }
    return defaultAttachedPolicyId
  }, [inspectedPolicyId, attachedPolicies, defaultAttachedPolicyId])

  const activePolicyMeta = useMemo(
    () =>
      attachedPolicies.find((a) => a.policy_id === activePolicyId) ||
      attachedPolicies[0],
    [attachedPolicies, activePolicyId]
  )

  const isInspectingNonDefault = Boolean(
    activePolicyId && activePolicyId !== defaultAttachedPolicyId
  )

  const { data: nonDefaultStagePolicies } = useQuery({
    queryKey: queryKeys.projectPolicies(project.id, activePolicyId),
    queryFn: () => api.projects.listPolicies(project.id, activePolicyId),
    enabled: isInspectingNonDefault,
  })

  const stagePoliciesForActive =
    isInspectingNonDefault && nonDefaultStagePolicies
      ? nonDefaultStagePolicies
      : effectivePolicies

  const orderedPolicies = useMemo(
    () =>
      ORDERED_STAGES.map((st) =>
        stagePoliciesForActive.find((p) => p.stage === st)
      ).filter((p): p is StagePolicy => Boolean(p)),
    [stagePoliciesForActive]
  )

  const agentsById = useMemo(
    () => new Map(agents.map((a) => [a.id, a])),
    [agents]
  )

  const selectedPolicy = useMemo(
    () =>
      selectedStage
        ? orderedPolicies.find((p) => p.stage === selectedStage) || null
        : null,
    [orderedPolicies, selectedStage]
  )

  const overriddenStagesCount = useMemo(
    () =>
      orderedPolicies.filter(
        (p) => (p.overridden_fields || []).length > 0
      ).length,
    [orderedPolicies]
  )

  const handleResetStage = async (stage: SeedStage) => {
    setAttachError(null)
    try {
      await api.policies.resetProject(project.id, stage, activePolicyId)
      await Promise.all([
        queryClient.invalidateQueries({
          queryKey: queryKeys.projectPolicies(project.id),
        }),
        queryClient.invalidateQueries({ queryKey: queryKeys.agents }),
        queryClient.invalidateQueries({ queryKey: queryKeys.activity }),
      ])
    } catch (err) {
      setAttachError(
        err instanceof Error ? err.message : 'Failed to reset stage policy.'
      )
    }
  }

  const handleToggleAttachPolicy = async (policyId: string) => {
    if (!canManage || isUpdatingAttached) return
    const currentIds = attachedPolicies.map((a) => a.policy_id)
    const isCurrentlyAttached = currentIds.includes(policyId)
    if (isCurrentlyAttached && currentIds.length <= 1) {
      setAttachError('At least one Policy must remain attached to the project.')
      return
    }
    const nextIds = isCurrentlyAttached
      ? currentIds.filter((id) => id !== policyId)
      : [...currentIds, policyId]
    const nextDefault =
      defaultAttachedPolicyId && nextIds.includes(defaultAttachedPolicyId)
        ? defaultAttachedPolicyId
        : nextIds[0]

    setIsUpdatingAttached(true)
    setAttachError(null)
    try {
      await api.projects.updateAttachedPolicies(project.id, {
        policy_ids: nextIds,
        default_policy_id: nextDefault,
      })
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.projects }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.projectDetail(project.id),
        }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.projectPolicies(project.id),
        }),
      ])
    } catch (err) {
      setAttachError(
        err instanceof ApiError
          ? err.detail
          : err instanceof Error
            ? err.message
            : 'Failed to update attached project policies.'
      )
    } finally {
      setIsUpdatingAttached(false)
    }
  }

  const handleMakeDefaultPolicy = async (policyId: string) => {
    if (!canManage || isUpdatingAttached || policyId === defaultAttachedPolicyId) {
      return
    }
    const currentIds = attachedPolicies.map((a) => a.policy_id)
    const nextIds = currentIds.includes(policyId)
      ? currentIds
      : [...currentIds, policyId]
    setIsUpdatingAttached(true)
    setAttachError(null)
    try {
      await api.projects.updateAttachedPolicies(project.id, {
        policy_ids: nextIds,
        default_policy_id: policyId,
      })
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.projects }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.projectDetail(project.id),
        }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.projectPolicies(project.id),
        }),
      ])
    } catch (err) {
      setAttachError(
        err instanceof ApiError
          ? err.detail
          : err instanceof Error
            ? err.message
            : 'Failed to change default project policy.'
      )
    } finally {
      setIsUpdatingAttached(false)
    }
  }

  return (
    <div className="flex flex-col gap-4">
      {attachError && (
        <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-xs text-rose-600 dark:text-rose-400 font-medium flex items-center gap-2">
          <AlertCircle size={15} className="shrink-0" />
          <span>{attachError}</span>
        </div>
      )}

      {/* Attached Policies Card */}
      <div className="p-4 rounded-2xl bg-white/88 dark:bg-zinc-900/88 backdrop-blur-xl border border-zinc-200/80 dark:border-zinc-700/80 shadow-xs flex flex-col gap-3">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Layers size={15} className="text-teal-500 shrink-0" />
            <div>
              <span className="text-xs sm:text-sm font-bold text-zinc-900 dark:text-zinc-100">
                Enabled Project Policies ({attachedPolicies.length})
              </span>
              <p className="text-xs text-zinc-500 dark:text-zinc-400">
                Attach one or more named Policies to{' '}
                <strong className="font-semibold text-zinc-800 dark:text-zinc-200">
                  {project.name}
                </strong>
                . When 2+ Policies are attached, creators can pick a Policy per seed.
              </p>
            </div>
          </div>
          <span className="text-xs font-mono font-semibold text-zinc-500 dark:text-zinc-400 shrink-0">
            {overriddenStagesCount === 0
              ? t('details.project.settingsConfig.inheritsOrgPolicy')
              : overriddenStagesCount === 1
                ? '1 stage overridden'
                : `${overriddenStagesCount} stages overridden`}
          </span>
        </div>

        <div className="flex items-center gap-2 flex-wrap">
          {(policyDefinitions.length > 0
            ? policyDefinitions
            : attachedPolicies.map((a) => ({
                id: a.policy_id,
                slug: a.policy_slug,
                name: a.policy_name,
              }))
          ).map((def) => {
            const isAttached = attachedPolicies.some(
              (a) => a.policy_id === def.id
            )
            const isDefault = def.id === defaultAttachedPolicyId
            const isInspected = def.id === activePolicyId
            if (!isAttached && !canManage) return null

            return (
              <div
                key={def.id}
                className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border text-sm transition ${
                  isAttached
                    ? isInspected
                      ? 'border-teal-500 bg-teal-500/10 text-zinc-900 dark:text-zinc-100'
                      : 'border-zinc-200 dark:border-zinc-700 bg-zinc-50 dark:bg-zinc-800/70 text-zinc-800 dark:text-zinc-200'
                    : 'border-dashed border-zinc-300 dark:border-zinc-700 text-zinc-400 dark:text-zinc-500'
                }`}
              >
                {canManage && policyDefinitions.length > 1 && (
                  <button
                    type="button"
                    disabled={isUpdatingAttached}
                    onClick={() => void handleToggleAttachPolicy(def.id)}
                    title={
                      isAttached
                        ? 'Detach policy from project'
                        : 'Attach policy to project'
                    }
                    className={`w-4 h-4 rounded flex items-center justify-center border transition cursor-pointer ${
                      isAttached
                        ? 'bg-teal-600 border-teal-600 text-white'
                        : 'border-zinc-300 dark:border-zinc-600 hover:border-teal-500'
                    }`}
                  >
                    {isAttached && <Check size={10} />}
                  </button>
                )}

                <button
                  type="button"
                  onClick={() => {
                    if (isAttached) setInspectedPolicyId(def.id)
                    else if (canManage) void handleToggleAttachPolicy(def.id)
                  }}
                  className="font-semibold cursor-pointer"
                >
                  {def.name}
                </button>

                {isDefault ? (
                  <span className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded text-xs font-semibold bg-amber-500/15 text-amber-700 dark:text-amber-300 border border-amber-500/30">
                    <Star size={10} className="fill-current" />
                    <span>Default</span>
                  </span>
                ) : isAttached && canManage ? (
                  <button
                    type="button"
                    disabled={isUpdatingAttached}
                    onClick={() => void handleMakeDefaultPolicy(def.id)}
                    title="Set as default policy for new seeds in this project"
                    className="text-xs text-zinc-400 hover:text-amber-600 dark:hover:text-amber-400 cursor-pointer"
                  >
                    Make default
                  </button>
                ) : null}
              </div>
            )
          })}
        </div>
      </div>

      {/* Policies Table */}
      <EntityTableCard>
        <EntityTableHeaderRow>
          <th className="py-3 px-4">{t('routes.table.stage')}</th>
          <th className="py-3 px-4">{t('routes.table.agent')}</th>
          <th className="py-3 px-4">Approval Gate</th>
          <th className="py-3 px-4">{t('routes.table.limits')}</th>
          <th className="py-3 px-4">{t('routes.table.status')}</th>
          {canManage && (
            <th className="py-3 px-4 text-right">
              {t('routes.table.actions')}
            </th>
          )}
        </EntityTableHeaderRow>
        <tbody className="divide-y divide-zinc-200 dark:divide-zinc-700/80">
            {orderedPolicies.map((pol) => {
              const meta = STAGE_METADATA[pol.stage]
              const agent = pol.agent_id ? agentsById.get(pol.agent_id) : null
              const overrideCount = (pol.overridden_fields || []).length
              const isOverridden = overrideCount > 0
              const isAgentMissingOrPaused =
                pol.enabled &&
                (!agent || !agent.enabled || Boolean(agent.archived_at))

              return (
                <tr
                  key={pol.stage}
                  onClick={() => {
                    if (canManage) {
                      setSelectedStage(pol.stage)
                      setDrawerOpen(true)
                    }
                  }}
                  className={`transition-colors ${
                    canManage
                      ? 'cursor-pointer hover:bg-zinc-50/80 dark:hover:bg-zinc-800/40'
                      : ''
                  } ${!pol.enabled ? 'opacity-60' : ''}`}
                >
                  {/* 1. Stage */}
                  <td className="py-3.5 px-4 max-w-[220px]">
                    <div className="flex items-center gap-3 min-w-0">
                      <span className="w-6 h-6 rounded-lg bg-zinc-100 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700/80 font-mono text-xs font-bold text-zinc-500 dark:text-zinc-400 flex items-center justify-center shrink-0">
                        {meta.stepNumber}
                      </span>
                      <div className="min-w-0">
                        <div className="flex items-center gap-2">
                          <StageBadge stage={pol.stage} />
                          {isOverridden ? (
                            <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-xs font-semibold bg-teal-500/10 text-teal-600 dark:text-teal-400 border border-teal-500/25 shrink-0">
                              {overrideCount === 1
                                ? t('details.project.settingsConfig.oneOverride')
                                : t('details.project.settingsConfig.overridesCount', {
                                    count: overrideCount,
                                  })}
                            </span>
                          ) : (
                            <span className="inline-flex items-center px-1.5 py-0.5 rounded text-xs font-medium bg-zinc-100 dark:bg-zinc-800 text-zinc-500 dark:text-zinc-400 border border-zinc-200 dark:border-zinc-700/80 shrink-0">
                              {t('details.project.settingsConfig.inherited')}
                            </span>
                          )}
                        </div>
                        <p
                          title={meta.shortDescription}
                          className="text-xs text-zinc-500 dark:text-zinc-400 truncate mt-1"
                        >
                          {meta.shortDescription}
                        </p>
                      </div>
                    </div>
                  </td>

                  {/* 2. Agent */}
                  <td className="py-3.5 px-4 whitespace-nowrap">
                    {!pol.enabled ? (
                      <span className="text-xs text-zinc-400">-</span>
                    ) : agent && !agent.archived_at ? (
                      <div className="flex items-center gap-2">
                        <div className="w-7 h-7 rounded-lg bg-zinc-100 dark:bg-zinc-800 text-zinc-600 dark:text-zinc-400 border border-zinc-200 dark:border-zinc-700/80 flex items-center justify-center shrink-0">
                          <Bot size={14} />
                        </div>
                        <div className="flex items-center gap-1.5">
                          <span className="text-xs font-semibold text-zinc-900 dark:text-zinc-100">
                            {agent.name}
                          </span>
                          <span className="font-mono text-xs text-zinc-500 dark:text-zinc-400">
                            @{agent.handle}
                          </span>
                        </div>
                      </div>
                    ) : (
                      <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-amber-600 dark:text-amber-400">
                        <AlertTriangle size={13} />
                        <span>No agent assigned</span>
                      </span>
                    )}
                  </td>

                  {/* 4. Approval Gate */}
                  <td className="py-3.5 px-4 max-w-[190px]">
                    {!pol.enabled ? (
                      <span className="text-xs text-zinc-400">-</span>
                    ) : pol.requires_approval ? (
                      <div
                        className="flex flex-col gap-0.5 min-w-0"
                        title={`${pol.min_approvers}+ ${formatRoleLabel(pol.min_approver_role)} · ${pol.allow_self_approval ? 'Self-approval allowed' : 'Distinct approver required'}${pol.allow_auto_approve ? ' · Auto-approve in autonomous mode' : ''}`}
                      >
                        <div className="inline-flex items-center gap-1.5 text-xs font-medium text-zinc-900 dark:text-zinc-100 truncate">
                          <ShieldCheck
                            size={14}
                            className="text-teal-500 shrink-0"
                          />
                          <span className="truncate">
                            {pol.min_approvers}+{' '}
                            {formatRoleLabel(pol.min_approver_role)}
                          </span>
                        </div>
                        <div className="text-xs text-zinc-500 dark:text-zinc-400 pl-5 truncate">
                          {pol.allow_self_approval
                            ? 'Self-ok'
                            : 'Distinct approver'}
                          {pol.allow_auto_approve
                            ? ' · Auto-ok'
                            : ''}
                        </div>
                      </div>
                    ) : (
                      <div className="inline-flex items-center gap-1.5 text-xs font-medium text-zinc-700 dark:text-zinc-300 whitespace-nowrap">
                        <Zap size={14} className="text-amber-500 shrink-0" />
                        <span>Auto-advance</span>
                      </div>
                    )}
                  </td>

                  {/* 5. Limits */}
                  <td className="py-3.5 px-4 whitespace-nowrap">
                    {!pol.enabled ? (
                      <span className="text-xs text-zinc-400">-</span>
                    ) : (
                      <div className="flex items-center gap-1.5 font-mono text-xs text-zinc-600 dark:text-zinc-300">
                        <span>
                          {pol.max_attempts}{' '}
                          {pol.max_attempts === 1 ? 'attempt' : 'attempts'}
                        </span>
                        <span className="text-zinc-400">·</span>
                        <span>{pol.timeout_minutes}m</span>
                        {pol.stage === 'ideate' && (
                          <>
                            <span className="text-zinc-400">·</span>
                            <span>
                              {pol.min_acceptance_criteria ?? 1}–{pol.max_acceptance_criteria ?? 6} criteria
                            </span>
                          </>
                        )}
                        {pol.stage === 'plan' && (
                          <>
                            <span className="text-zinc-400">·</span>
                            <span>≤ {pol.max_tasks ?? 5} tasks</span>
                          </>
                        )}
                        {(pol.instructions || pol.inherited_instructions) && (
                          <span
                            className="ml-1 px-1.5 py-0.5 rounded text-xs font-medium bg-zinc-100 dark:bg-zinc-800 text-zinc-500 dark:text-zinc-400 border border-zinc-200 dark:border-zinc-700/80"
                            title={pol.instructions ? 'Has project stage instructions' : 'Uses organization stage instructions'}
                          >
                            Instructions
                          </span>
                        )}
                      </div>
                    )}
                  </td>

                  {/* 6. Status */}
                  <td className="py-3.5 px-4 whitespace-nowrap">
                    {!pol.enabled ? (
                      <span className="inline-flex items-center gap-1.5 text-xs text-zinc-500 dark:text-zinc-400">
                        <span className="w-2 h-2 rounded-full bg-zinc-400" />
                        <span>{t('routes.table.skipped')}</span>
                      </span>
                    ) : isAgentMissingOrPaused ? (
                      <span className="inline-flex items-center gap-1.5 text-xs font-medium text-amber-600 dark:text-amber-400">
                        <span className="w-2 h-2 rounded-full bg-amber-500" />
                        <span>Needs Agent</span>
                      </span>
                    ) : (
                      <div className="inline-flex items-center gap-2">
                        <span className="inline-flex items-center gap-1.5 text-xs text-zinc-700 dark:text-zinc-300">
                          <span className="w-2 h-2 rounded-full bg-emerald-500" />
                          <span>{t('routes.table.enforced')}</span>
                        </span>
                        {meta.isRequired && (
                          <span className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded text-xs font-medium bg-zinc-100 dark:bg-zinc-800 text-zinc-500 dark:text-zinc-400 border border-zinc-200 dark:border-zinc-700/80">
                            <Lock size={9} />
                            <span>Required</span>
                          </span>
                        )}
                      </div>
                    )}
                  </td>

                  {/* 7. Actions */}
                  {canManage && (
                    <td
                      className="py-3.5 px-4 text-right whitespace-nowrap"
                      onClick={(e) => e.stopPropagation()}
                    >
                      <ActionMenu
                        items={[
                          {
                            label: isOverridden
                              ? 'Edit Override'
                              : 'Override Stage Policy',
                            icon: <Edit2 size={14} />,
                            onClick: () => {
                              setSelectedStage(pol.stage)
                              setDrawerOpen(true)
                            },
                          },
                          ...(isOverridden
                            ? [
                                {
                                  label: t(
                                    'details.project.settingsConfig.resetToDefault'
                                  ),
                                  icon: <RotateCcw size={14} />,
                                  onClick: () => handleResetStage(pol.stage),
                                },
                              ]
                            : []),
                        ]}
                      />
                    </td>
                  )}
                </tr>
              )
            })}
          </tbody>
      </EntityTableCard>

      <PolicyDrawer
        isOpen={drawerOpen}
        onClose={() => {
          setDrawerOpen(false)
          setSelectedStage(null)
        }}
        policy={selectedPolicy}
        projectId={project.id}
        projectName={project.name}
        policyDefinitionId={activePolicyId}
        policyDefinitionName={activePolicyMeta?.policy_name || null}
      />
    </div>
  )
}
