import React, { useEffect, useMemo, useState } from 'react'
import {
  AlertCircle,
  AlertTriangle,
  Bot,
  Edit2,
  Layers,
  Lock,
  Plus,
  Power,
  ShieldCheck,
  Star,
  Trash2,
  Zap,
} from 'lucide-react'
import { Button } from '@heroui/react'
import { useQueryClient } from '@tanstack/react-query'
import { api, ApiError } from '../api/client'
import { queryKeys } from '../api/queryClient'
import { ActionMenu } from '../components/common/ActionMenu'
import { ConfirmDialog } from '../components/common/ConfirmDialog'
import { Modal } from '../components/common/Modal'
import { SegmentedControl } from '../components/common/SegmentedControl'
import { StageBadge } from '../components/common/StageBadge'
import {
  EntityPageLayout,
  EntityTableCard,
  EntityTableHeaderRow,
} from '../components/layout/EntityPageLayout'
import { PolicyDrawer } from '../components/modals/PolicyDrawer'
import { useAuth } from '../context/AuthContext'
import { useData } from '../context/DataContext'
import { useTranslation } from '../context/I18nContext'
import {
  computeNamedPolicyUsage,
  formatRoleLabel,
  getUncoveredStages,
  ORDERED_STAGES,
  STAGE_METADATA,
} from '../utils/policies'
import type { PolicyDefinition, SeedStage, StagePolicy } from '../types'

type PolicyFilterTab = 'all' | 'enforced' | 'skipped'

export const PoliciesView: React.FC = () => {
  const { user } = useAuth()
  const {
    policies,
    policyDefinitions,
    agents,
    projects,
    seeds,
    activeDetailId,
    clearDetail,
  } = useData()
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const isAdmin = user?.org_role === 'admin'

  const [filterTab, setFilterTab] = useState<PolicyFilterTab>('enforced')
  const [searchQuery, setSearchQuery] = useState('')
  const [selectedPolicyDefId, setSelectedPolicyDefId] = useState<string | null>(
    null
  )
  const [selectedStage, setSelectedStage] = useState<SeedStage | null>(null)
  const [drawerOpen, setDrawerOpen] = useState(false)

  // Create / Edit Named Policy modal state
  const [policyModalOpen, setPolicyModalOpen] = useState(false)
  const [editingPolicyDef, setEditingPolicyDef] =
    useState<PolicyDefinition | null>(null)
  const [policyNameInput, setPolicyNameInput] = useState('')
  const [policyDescInput, setPolicyDescInput] = useState('')
  const [cloneFromPolicyId, setCloneFromPolicyId] = useState<string>('')
  const [makeOrgDefaultInput, setMakeOrgDefaultInput] = useState(false)
  const [isSavingPolicyDef, setIsSavingPolicyDef] = useState(false)
  const [policyModalError, setPolicyModalError] = useState<string | null>(null)
  const [pageError, setPageError] = useState<string | null>(null)
  const [deletePolicyTarget, setDeletePolicyTarget] =
    useState<PolicyDefinition | null>(null)
  const [isDeletingPolicy, setIsDeletingPolicy] = useState(false)
  const [deletePolicyError, setDeletePolicyError] = useState<string | null>(
    null
  )

  const effectivePolicyDefs: PolicyDefinition[] = useMemo(() => {
    if (policyDefinitions.length > 0) return policyDefinitions
    return [
      {
        id: 'plc_default00000',
        slug: 'default',
        name: 'Default',
        description: 'Organization default SDLC stage policy',
        is_org_default: true,
        source_backend_id: null,
        project_count: 0,
        stages: policies,
        archived_at: null,
        created_at: null,
        created_by: null,
        updated_at: null,
        updated_by: null,
      },
    ]
  }, [policyDefinitions, policies])

  const activePolicyDef = useMemo(() => {
    if (selectedPolicyDefId) {
      const matched = effectivePolicyDefs.find(
        (d) => d.id === selectedPolicyDefId || d.slug === selectedPolicyDefId
      )
      if (matched) return matched
    }
    return (
      effectivePolicyDefs.find((d) => d.is_org_default) ||
      effectivePolicyDefs[0]
    )
  }, [effectivePolicyDefs, selectedPolicyDefId])

  const activeStagesSource =
    activePolicyDef && activePolicyDef.stages.length > 0
      ? activePolicyDef.stages
      : policies

  const orderedPolicies = useMemo(
    () =>
      ORDERED_STAGES.map((st) =>
        activeStagesSource.find((p) => p.stage === st)
      ).filter((p): p is StagePolicy => Boolean(p)),
    [activeStagesSource]
  )

  const agentsById = useMemo(
    () => new Map(agents.map((a) => [a.id, a])),
    [agents]
  )

  const projectsById = useMemo(
    () => new Map(projects.map((p) => [p.id, p])),
    [projects]
  )

  const usageByPolicyId = useMemo(() => {
    const map = new Map<
      string,
      ReturnType<typeof computeNamedPolicyUsage>
    >()
    for (const def of effectivePolicyDefs) {
      map.set(def.id, computeNamedPolicyUsage(def, projects, seeds))
    }
    return map
  }, [effectivePolicyDefs, projects, seeds])

  const getPolicyUsage = (def: PolicyDefinition | null | undefined) =>
    (def && usageByPolicyId.get(def.id)) ||
    computeNamedPolicyUsage(def, projects, seeds)

  const selectedPolicy = useMemo(
    () =>
      selectedStage
        ? orderedPolicies.find((p) => p.stage === selectedStage) || null
        : null,
    [orderedPolicies, selectedStage]
  )

  const openPolicyDrawer = (stage: SeedStage) => {
    setSelectedStage(stage)
    setDrawerOpen(true)
    try {
      const sp = new URLSearchParams(window.location.search)
      sp.set('stage', stage)
      const qs = sp.toString()
      window.history.pushState(null, '', `${window.location.pathname}?${qs}`)
    } catch {
      // Ignore URL errors
    }
  }

  const closePolicyDrawer = () => {
    setDrawerOpen(false)
    setSelectedStage(null)
    clearDetail()
    try {
      const sp = new URLSearchParams(window.location.search)
      if (sp.has('stage')) {
        sp.delete('stage')
        const qs = sp.toString()
        window.history.pushState(
          null,
          '',
          qs ? `${window.location.pathname}?${qs}` : window.location.pathname
        )
      }
    } catch {
      // Ignore URL errors
    }
  }

  useEffect(() => {
    const syncFromUrl = () => {
      try {
        const sp = new URLSearchParams(window.location.search)
        const stageParam = (sp.get('stage') || activeDetailId) as SeedStage | null
        if (stageParam && ORDERED_STAGES.includes(stageParam)) {
          setSelectedStage(stageParam)
          setDrawerOpen(true)
        }
      } catch {
        // Ignore
      }
    }
    syncFromUrl()
    window.addEventListener('popstate', syncFromUrl)
    return () => window.removeEventListener('popstate', syncFromUrl)
  }, [activeDetailId])

  const enforcedCount = useMemo(
    () => orderedPolicies.filter((p) => p.enabled).length,
    [orderedPolicies]
  )
  const skippedCount = useMemo(
    () => orderedPolicies.filter((p) => !p.enabled).length,
    [orderedPolicies]
  )
  const uncoveredStages = useMemo(
    () => getUncoveredStages(orderedPolicies, agents),
    [orderedPolicies, agents]
  )

  const handleToggleStageEnabled = async (pol: StagePolicy) => {
    const meta = STAGE_METADATA[pol.stage]
    if (meta.isRequired) return
    setPageError(null)
    try {
      await api.policies.updateOrg(
        pol.stage,
        { enabled: !pol.enabled },
        activePolicyDef?.id
      )
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.policies }),
        queryClient.invalidateQueries({ queryKey: queryKeys.activity }),
      ])
    } catch (err) {
      setPageError(
        err instanceof ApiError
          ? err.detail
          : err instanceof Error
            ? err.message
            : 'Failed to toggle stage policy enabled state.'
      )
    }
  }

  const openCreatePolicyModal = () => {
    setEditingPolicyDef(null)
    setPolicyNameInput('')
    setPolicyDescInput('')
    setCloneFromPolicyId(activePolicyDef?.id || '')
    setMakeOrgDefaultInput(false)
    setPolicyModalError(null)
    setPolicyModalOpen(true)
  }

  const openEditPolicyModal = (def: PolicyDefinition) => {
    setEditingPolicyDef(def)
    setPolicyNameInput(def.name)
    setPolicyDescInput(def.description || '')
    setCloneFromPolicyId('')
    setMakeOrgDefaultInput(def.is_org_default)
    setPolicyModalError(null)
    setPolicyModalOpen(true)
  }

  const handleSavePolicyDef = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!policyNameInput.trim() || isSavingPolicyDef) return
    setIsSavingPolicyDef(true)
    setPolicyModalError(null)
    try {
      if (editingPolicyDef) {
        const updated = await api.policies.updateDefinition(
          editingPolicyDef.id,
          {
            name: policyNameInput.trim(),
            description: policyDescInput.trim(),
            ...(makeOrgDefaultInput && !editingPolicyDef.is_org_default
              ? { is_org_default: true }
              : {}),
          }
        )
        setSelectedPolicyDefId(updated.id)
      } else {
        const created = await api.policies.createDefinition({
          name: policyNameInput.trim(),
          description: policyDescInput.trim(),
          clone_from_policy_id: cloneFromPolicyId || null,
          is_org_default: makeOrgDefaultInput,
        })
        setSelectedPolicyDefId(created.id)
      }
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.policies }),
        queryClient.invalidateQueries({ queryKey: queryKeys.projects }),
        queryClient.invalidateQueries({ queryKey: queryKeys.activity }),
      ])
      setPolicyModalOpen(false)
    } catch (err) {
      setPolicyModalError(
        err instanceof ApiError
          ? err.detail
          : err instanceof Error
            ? err.message
            : 'Failed to save policy.'
      )
    } finally {
      setIsSavingPolicyDef(false)
    }
  }

  const handleSetOrgDefaultPolicy = async (def: PolicyDefinition) => {
    if (def.is_org_default) return
    setPageError(null)
    try {
      await api.policies.updateDefinition(def.id, { is_org_default: true })
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.policies }),
        queryClient.invalidateQueries({ queryKey: queryKeys.projects }),
        queryClient.invalidateQueries({ queryKey: queryKeys.activity }),
      ])
    } catch (err) {
      setPageError(
        err instanceof ApiError
          ? err.detail
          : err instanceof Error
            ? err.message
            : 'Failed to set organization default policy.'
      )
    }
  }

  const requestDeletePolicyDef = (def: PolicyDefinition) => {
    if (def.is_org_default) return
    setPageError(null)
    setDeletePolicyError(null)
    setDeletePolicyTarget(def)
  }

  const handleConfirmDeletePolicyDef = async () => {
    if (!deletePolicyTarget || deletePolicyTarget.is_org_default || isDeletingPolicy) {
      return
    }
    const usage = getPolicyUsage(deletePolicyTarget)
    if (usage.isInUse) return

    setIsDeletingPolicy(true)
    setDeletePolicyError(null)
    setPageError(null)
    try {
      await api.policies.deleteDefinition(deletePolicyTarget.id)
      if (selectedPolicyDefId === deletePolicyTarget.id) {
        setSelectedPolicyDefId(null)
      }
      setDeletePolicyTarget(null)
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.policies }),
        queryClient.invalidateQueries({ queryKey: queryKeys.projects }),
        queryClient.invalidateQueries({ queryKey: queryKeys.seeds }),
        queryClient.invalidateQueries({ queryKey: queryKeys.activity }),
      ])
    } catch (err) {
      setDeletePolicyError(
        err instanceof ApiError
          ? err.detail
          : err instanceof Error
            ? err.message
            : 'Failed to delete policy.'
      )
    } finally {
      setIsDeletingPolicy(false)
    }
  }

  const deleteTargetUsage = getPolicyUsage(deletePolicyTarget)

  const filteredPolicies = useMemo(() => {
    return orderedPolicies.filter((pol) => {
      if (filterTab === 'enforced' && !pol.enabled) return false
      if (filterTab === 'skipped' && pol.enabled) return false

      if (searchQuery.trim()) {
        const q = searchQuery.toLowerCase().trim()
        const meta = STAGE_METADATA[pol.stage]
        const ag = pol.agent_id ? agentsById.get(pol.agent_id) : undefined
        const matchStage =
          pol.stage.toLowerCase().includes(q) ||
          meta.label.toLowerCase().includes(q) ||
          meta.shortDescription.toLowerCase().includes(q)
        const matchAgent = ag
          ? ag.name.toLowerCase().includes(q) ||
            ag.handle.toLowerCase().includes(q)
          : false
        const matchRole = pol.min_approver_role.toLowerCase().includes(q)
        if (!matchStage && !matchAgent && !matchRole) return false
      }
      return true
    })
  }, [orderedPolicies, filterTab, searchQuery, agentsById])

  const tabItems = [
    { id: 'enforced', label: t('routes.tabs.enforced'), count: enforcedCount },
    ...(skippedCount > 0
      ? [{ id: 'skipped', label: t('routes.tabs.skipped'), count: skippedCount }]
      : []),
    { id: 'all', label: t('routes.tabs.all'), count: orderedPolicies.length },
  ]

  return (
    <>
      <EntityPageLayout
        title={t('routes.title')}
        subtitle={t('routes.subtitle')}
        count={enforcedCount}
        isGlobal
        storageKey="gitseed_view_policies"
        searchQuery={searchQuery}
        onSearchChange={setSearchQuery}
        searchPlaceholder={t('routes.searchPlaceholder')}
        isEmpty={filteredPolicies.length === 0}
        metrics={
          <div className="flex flex-col gap-3">
            {pageError && (
              <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-xs text-rose-600 dark:text-rose-400 font-medium flex items-center gap-2">
                <AlertCircle size={15} className="shrink-0" />
                <span>{pageError}</span>
              </div>
            )}

            {/* Named Top-Level Policies Strip */}
            <div className="p-4 rounded-2xl border border-zinc-200/80 dark:border-zinc-700/80 bg-white/88 dark:bg-zinc-900/88 backdrop-blur-xl shadow-xs flex flex-col gap-3">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2.5">
                <div className="flex items-center gap-2 min-w-0">
                  <Layers size={16} className="text-teal-500 shrink-0" />
                  <div className="min-w-0">
                    <span className="text-xs sm:text-sm font-bold text-zinc-900 dark:text-zinc-100">
                      Named Stage Policies ({effectivePolicyDefs.length})
                    </span>
                    <p className="text-xs text-zinc-500 dark:text-zinc-400">
                      Group 5-stage agent &amp; gate rules into reusable Policies (e.g. Default, Local, Frontier, Bedrock) that projects and seeds can choose from.
                    </p>
                  </div>
                </div>

                {isAdmin && (
                  <div className="flex items-center gap-2 shrink-0">
                    {activePolicyDef && !activePolicyDef.is_org_default && (
                      <button
                        type="button"
                        onClick={() =>
                          void handleSetOrgDefaultPolicy(activePolicyDef)
                        }
                        className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-xl text-xs font-semibold bg-zinc-100 hover:bg-zinc-200/80 dark:bg-zinc-800 dark:hover:bg-zinc-700 text-zinc-700 dark:text-zinc-200 border border-zinc-200 dark:border-zinc-700 transition cursor-pointer"
                      >
                        <Star size={12} className="text-amber-500" />
                        <span>Set as Default</span>
                      </button>
                    )}
                    {activePolicyDef && (
                      <button
                        type="button"
                        onClick={() => openEditPolicyModal(activePolicyDef)}
                        className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-xl text-xs font-semibold bg-zinc-100 hover:bg-zinc-200/80 dark:bg-zinc-800 dark:hover:bg-zinc-700 text-zinc-700 dark:text-zinc-200 border border-zinc-200 dark:border-zinc-700 transition cursor-pointer"
                      >
                        <Edit2 size={12} />
                        <span>Edit Policy</span>
                      </button>
                    )}
                    {activePolicyDef && !activePolicyDef.is_org_default && (
                      <button
                        type="button"
                        onClick={() => requestDeletePolicyDef(activePolicyDef)}
                        title={
                          getPolicyUsage(activePolicyDef).isInUse
                            ? 'Policy is currently in use by a project or active seed'
                            : `Delete ${activePolicyDef.name}`
                        }
                        className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-xl text-xs font-semibold bg-rose-500/10 hover:bg-rose-500/20 text-rose-600 dark:text-rose-400 border border-rose-500/25 transition cursor-pointer"
                      >
                        <Trash2 size={12} />
                        <span>Delete</span>
                      </button>
                    )}
                    <Button
                      size="sm"
                      variant="primary"
                      onClick={openCreatePolicyModal}
                      className="rounded-xl text-xs font-semibold inline-flex items-center gap-1.5 cursor-pointer"
                    >
                      <Plus size={14} />
                      <span>New Policy</span>
                    </Button>
                  </div>
                )}
              </div>

              <div className="flex items-center gap-2 flex-wrap">
                {effectivePolicyDefs.map((def) => {
                  const isActive = def.id === activePolicyDef?.id
                  const assignedHandles = ORDERED_STAGES.map((st) => {
                    const row = def.stages.find((p) => p.stage === st)
                    const ag = row?.agent_id ? agentsById.get(row.agent_id) : null
                    return ag ? `@${ag.handle}` : null
                  }).filter(Boolean)
                  const uniqueHandles = Array.from(new Set(assignedHandles))

                  const defUsage = getPolicyUsage(def)

                  return (
                    <button
                      key={def.id}
                      type="button"
                      onClick={() => setSelectedPolicyDefId(def.id)}
                      className={`px-3 py-2 rounded-xl border text-left transition cursor-pointer flex flex-col gap-0.5 min-w-[160px] max-w-[260px] ${
                        isActive
                          ? 'border-teal-500 bg-teal-500/10 text-zinc-900 dark:text-zinc-100 shadow-2xs'
                          : 'border-zinc-200 dark:border-zinc-700/80 bg-zinc-50/70 dark:bg-zinc-800/50 hover:border-zinc-300 dark:hover:border-zinc-600 text-zinc-700 dark:text-zinc-300'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-sm font-bold truncate">
                          {def.name}
                        </span>
                        <div className="flex items-center gap-1 shrink-0">
                          {defUsage.effectiveProjectCount > 0 && (
                            <span className="px-1.5 py-0.5 rounded text-xs font-medium bg-zinc-200/70 dark:bg-zinc-700/70 text-zinc-600 dark:text-zinc-300">
                              {defUsage.effectiveProjectCount}{' '}
                              {defUsage.effectiveProjectCount === 1
                                ? 'project'
                                : 'projects'}
                            </span>
                          )}
                          {def.is_org_default && (
                            <span className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded text-xs font-semibold bg-amber-500/15 text-amber-700 dark:text-amber-300 border border-amber-500/30">
                              <Star size={10} className="fill-current" />
                              <span>Default</span>
                            </span>
                          )}
                        </div>
                      </div>
                      <div className="text-xs text-zinc-500 dark:text-zinc-400 truncate font-mono">
                        {uniqueHandles.length > 0
                          ? uniqueHandles.slice(0, 2).join(', ') +
                            (uniqueHandles.length > 2
                              ? ` +${uniqueHandles.length - 2}`
                              : '')
                          : def.description || '5 SDLC stages'}
                      </div>
                    </button>
                  )
                })}
              </div>
            </div>

            {uncoveredStages.length > 0 && (
              <div className="p-3.5 rounded-2xl border border-amber-500/30 bg-amber-500/5 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <div className="flex items-center gap-2.5 text-xs text-amber-800 dark:text-amber-300">
                  <AlertTriangle size={15} className="text-amber-500 shrink-0" />
                  <span>
                    <span className="font-semibold">{t('routes.coverageGapTitle')}:</span>{' '}
                    {uncoveredStages.length === 1
                      ? t('routes.coverageGapSingle')
                      : t('routes.coverageGapPlural', { count: uncoveredStages.length })}
                  </span>
                </div>
                <div className="flex items-center gap-1.5 flex-wrap">
                  {uncoveredStages.map((pol) => (
                    <button
                      key={pol.stage}
                      type="button"
                      onClick={() => openPolicyDrawer(pol.stage)}
                      className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-white dark:bg-zinc-900 border border-amber-500/30 text-xs font-semibold text-zinc-800 dark:text-zinc-200 hover:border-amber-500 transition cursor-pointer"
                    >
                      <StageBadge stage={pol.stage} />
                      <span className="text-teal-600 dark:text-teal-400">
                        Assign →
                      </span>
                    </button>
                  ))}
                </div>
              </div>
            )}
          </div>
        }
        filterTabs={
          <div className="flex items-center gap-2 flex-nowrap shrink-0">
            <SegmentedControl
              items={tabItems}
              selectedId={filterTab}
              onSelect={(id) => setFilterTab(id as PolicyFilterTab)}
            />
          </div>
        }
        emptyMessage={
          <div className="flex flex-col items-center gap-3">
            <div className="w-11 h-11 rounded-2xl bg-zinc-100 dark:bg-zinc-800/80 border border-zinc-200/70 dark:border-zinc-700/60 text-zinc-400 flex items-center justify-center">
              <ShieldCheck size={20} />
            </div>
            <h3 className="font-heading text-base font-bold text-zinc-900 dark:text-zinc-100">
              {t('routes.noMatch')}
            </h3>
            {(filterTab !== 'enforced' || searchQuery) && (
              <button
                type="button"
                onClick={() => {
                  setFilterTab('enforced')
                  setSearchQuery('')
                }}
                className="text-xs font-semibold text-teal-600 dark:text-teal-400 hover:underline cursor-pointer"
              >
                {t('routes.clearFilter')}
              </button>
            )}
          </div>
        }
        renderList={() => (
          <EntityTableCard>
            <EntityTableHeaderRow>
              <th className="py-3 px-4 font-semibold text-zinc-500 dark:text-zinc-400">
                {t('routes.table.stage')}
              </th>
              <th className="py-3 px-4 font-semibold text-zinc-500 dark:text-zinc-400">
                {t('routes.table.agent')}
              </th>
              <th className="py-3 px-4 font-semibold text-zinc-500 dark:text-zinc-400">
                {t('routes.table.approvalGate')}
              </th>
              <th className="py-3 px-4 font-semibold text-zinc-500 dark:text-zinc-400">
                {t('routes.table.limits')}
              </th>
              <th className="py-3 px-4 font-semibold text-zinc-500 dark:text-zinc-400">
                {t('routes.table.status')}
              </th>
              <th className="py-3 px-4 text-right font-semibold text-zinc-700 dark:text-zinc-300">
                {t('routes.table.actions')}
              </th>
            </EntityTableHeaderRow>
            <tbody className="divide-y divide-zinc-200 dark:divide-zinc-800/60">
              {filteredPolicies.map((pol) => {
                const meta = STAGE_METADATA[pol.stage]
                const agent = pol.agent_id ? agentsById.get(pol.agent_id) : null
                const isAgentMissingOrPaused =
                  pol.enabled && (!agent || !agent.enabled || Boolean(agent.archived_at))
                const isSelected = selectedStage === pol.stage

                return (
                  <tr
                    key={pol.stage}
                    onClick={() => openPolicyDrawer(pol.stage)}
                    className={`transition-colors cursor-pointer ${
                      isSelected
                        ? 'bg-teal-500/[0.06] dark:bg-teal-500/10'
                        : 'hover:bg-zinc-100/80 dark:hover:bg-zinc-800/40'
                    } ${!pol.enabled ? 'opacity-60' : ''}`}
                  >
                    {/* 1. Stage */}
                    <td className="py-3.5 px-4 max-w-[230px]">
                      <div className="flex items-center gap-3 min-w-0">
                        <span className="w-6 h-6 rounded-lg bg-zinc-100 dark:bg-zinc-800 border border-zinc-200/80 dark:border-zinc-700/80 font-mono text-xs font-bold text-zinc-500 dark:text-zinc-400 flex items-center justify-center shrink-0">
                          {meta.stepNumber}
                        </span>
                        <div className="min-w-0">
                          <div className="flex items-center gap-2">
                            <StageBadge stage={pol.stage} />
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

                    {/* 2. Assigned Stage Agent */}
                    <td className="py-3.5 px-4 whitespace-nowrap">
                      {!pol.enabled ? (
                        <span className="text-xs text-zinc-400 dark:text-zinc-500">
                          -
                        </span>
                      ) : agent && !agent.archived_at ? (
                        <div className="flex items-center gap-2">
                          <div className="w-7 h-7 rounded-lg bg-zinc-100 dark:bg-zinc-800 text-zinc-600 dark:text-zinc-400 border border-zinc-200/80 dark:border-zinc-700/80 flex items-center justify-center shrink-0">
                            <Bot size={14} />
                          </div>
                          <div className="flex items-center gap-1.5">
                            <span className="text-xs font-semibold text-zinc-900 dark:text-zinc-100">
                              {agent.name}
                            </span>
                            <span className="font-mono text-xs text-zinc-500 dark:text-zinc-400">
                              @{agent.handle}
                            </span>
                            {!agent.enabled && (
                              <span className="px-1.5 py-0.5 rounded text-xs font-semibold bg-amber-500/10 text-amber-600 dark:text-amber-400 border border-amber-500/20">
                                Paused
                              </span>
                            )}
                          </div>
                        </div>
                      ) : (
                        <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-amber-600 dark:text-amber-400">
                          <AlertTriangle size={13} />
                          <span>No agent assigned</span>
                        </span>
                      )}
                    </td>

                    {/* 3. Approval Gate */}
                    <td className="py-3.5 px-4 max-w-[190px]">
                      {!pol.enabled ? (
                        <span className="text-xs text-zinc-400 dark:text-zinc-500">
                          -
                        </span>
                      ) : pol.requires_approval ? (
                        <div
                          className="flex flex-col gap-0.5 min-w-0"
                          title={`${pol.min_approvers}+ ${formatRoleLabel(pol.min_approver_role)} · ${pol.allow_self_approval ? 'Self-approval allowed' : 'Distinct approver required'}${pol.allow_auto_approve ? ' · Auto-approve in autonomous mode' : ''}`}
                        >
                          <div className="inline-flex items-center gap-1.5 text-xs font-medium text-zinc-900 dark:text-zinc-100 truncate">
                            <ShieldCheck size={14} className="text-teal-500 shrink-0" />
                            <span className="truncate">
                              {pol.min_approvers}+ {formatRoleLabel(pol.min_approver_role)}
                            </span>
                          </div>
                          <div className="text-xs text-zinc-500 dark:text-zinc-400 pl-5 truncate">
                            {pol.allow_self_approval ? 'Self-ok' : 'Distinct approver'}
                            {pol.allow_auto_approve ? ' · Auto-ok' : ''}
                          </div>
                        </div>
                      ) : (
                        <div className="inline-flex items-center gap-1.5 text-xs font-medium text-zinc-700 dark:text-zinc-300 whitespace-nowrap">
                          <Zap size={14} className="text-amber-500 shrink-0" />
                          <span>Auto-advance</span>
                        </div>
                      )}
                    </td>

                    {/* 4. Execution Limits */}
                    <td className="py-3.5 px-4 whitespace-nowrap">
                      {!pol.enabled ? (
                        <span className="text-xs text-zinc-400 dark:text-zinc-500">
                          -
                        </span>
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
                          {pol.instructions && (
                            <span
                              className="ml-1 px-1.5 py-0.5 rounded text-xs font-medium bg-zinc-100 dark:bg-zinc-800 text-zinc-500 dark:text-zinc-400 border border-zinc-200 dark:border-zinc-700/80"
                              title="Has stage instructions"
                            >
                              Instructions
                            </span>
                          )}
                        </div>
                      )}
                    </td>

                    {/* 5. Status */}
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
                            <span
                              title="Required stage (cannot be skipped)"
                              className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded text-xs font-medium bg-zinc-100 dark:bg-zinc-800 text-zinc-500 dark:text-zinc-400 border border-zinc-200/80 dark:border-zinc-700/80"
                            >
                              <Lock size={9} />
                              <span>Required</span>
                            </span>
                          )}
                        </div>
                      )}
                    </td>

                    {/* 6. Actions */}
                    <td
                      className="py-3.5 px-4 text-right whitespace-nowrap"
                      onClick={(e) => e.stopPropagation()}
                    >
                      <ActionMenu
                        items={[
                          {
                            label: t('routes.actions.configure'),
                            icon: <Edit2 size={14} />,
                            onClick: () => openPolicyDrawer(pol.stage),
                          },
                          ...(!meta.isRequired
                            ? [
                                {
                                  label: pol.enabled
                                    ? t('routes.actions.skip')
                                    : t('routes.actions.enforce'),
                                  icon: <Power size={14} />,
                                  onClick: () => handleToggleStageEnabled(pol),
                                },
                              ]
                            : []),
                        ]}
                      />
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </EntityTableCard>
        )}
      />

      <PolicyDrawer
        isOpen={drawerOpen}
        onClose={closePolicyDrawer}
        policy={selectedPolicy}
        policyDefinitionId={activePolicyDef?.id || null}
        policyDefinitionName={activePolicyDef?.name || null}
      />

      <Modal
        isOpen={policyModalOpen}
        onClose={() => setPolicyModalOpen(false)}
        title={
          editingPolicyDef
            ? `Edit Policy · ${editingPolicyDef.name}`
            : 'Create Named Policy'
        }
        size="lg"
      >
        <form onSubmit={handleSavePolicyDef} className="flex flex-col gap-4">
          {policyModalError && (
            <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-xs text-rose-600 dark:text-rose-400 font-medium flex items-center gap-2">
              <AlertCircle size={15} className="shrink-0" />
              <span>{policyModalError}</span>
            </div>
          )}

          <div className="flex flex-col gap-1.5">
            <label className="text-xs font-semibold text-zinc-700 dark:text-zinc-300">
              Policy Name *
            </label>
            <input
              type="text"
              required
              maxLength={120}
              placeholder="e.g. Local (Ollama), Frontier, Hybrid Plan + Local Code"
              value={policyNameInput}
              onChange={(e) => setPolicyNameInput(e.target.value)}
              className="h-10 px-3.5 rounded-xl bg-zinc-50 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700 text-sm text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500"
            />
          </div>

          <div className="flex flex-col gap-1.5">
            <label className="text-xs font-semibold text-zinc-700 dark:text-zinc-300">
              Description
            </label>
            <input
              type="text"
              maxLength={1000}
              placeholder="Optional summary of when projects or seeds should use this policy…"
              value={policyDescInput}
              onChange={(e) => setPolicyDescInput(e.target.value)}
              className="h-10 px-3.5 rounded-xl bg-zinc-50 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700 text-sm text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500"
            />
          </div>

          {!editingPolicyDef && effectivePolicyDefs.length > 0 && (
            <div className="flex flex-col gap-1.5">
              <label className="text-xs font-semibold text-zinc-700 dark:text-zinc-300">
                Clone Initial Stage Rules From
              </label>
              <select
                value={cloneFromPolicyId}
                onChange={(e) => setCloneFromPolicyId(e.target.value)}
                className="h-10 px-3.5 rounded-xl bg-zinc-50 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700 text-sm text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 cursor-pointer"
              >
                {effectivePolicyDefs.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.name} {d.is_org_default ? '(Org Default)' : ''}
                  </option>
                ))}
              </select>
            </div>
          )}

          {(!editingPolicyDef || !editingPolicyDef.is_org_default) && (
            <label className="inline-flex items-center gap-2 text-xs font-medium text-zinc-700 dark:text-zinc-300 cursor-pointer select-none">
              <input
                type="checkbox"
                checked={makeOrgDefaultInput}
                onChange={(e) => setMakeOrgDefaultInput(e.target.checked)}
                className="h-4 w-4 rounded accent-teal-600 cursor-pointer"
              />
              <span>Set as Organization Default Policy</span>
            </label>
          )}

          <div className="flex items-center justify-end gap-2.5 pt-2 border-t border-zinc-200 dark:border-zinc-800">
            <Button
              type="button"
              variant="secondary"
              size="sm"
              onClick={() => setPolicyModalOpen(false)}
              isDisabled={isSavingPolicyDef}
              className="rounded-xl text-xs font-semibold cursor-pointer"
            >
              Cancel
            </Button>
            <Button
              type="submit"
              variant="primary"
              size="sm"
              isDisabled={isSavingPolicyDef || !policyNameInput.trim()}
              className="rounded-xl text-xs font-semibold cursor-pointer"
            >
              {isSavingPolicyDef
                ? 'Saving...'
                : editingPolicyDef
                  ? 'Save Policy'
                  : 'Create Policy'}
            </Button>
          </div>
        </form>
      </Modal>

      <ConfirmDialog
        isOpen={Boolean(deletePolicyTarget)}
        onCancel={() => {
          if (!isDeletingPolicy) {
            setDeletePolicyTarget(null)
            setDeletePolicyError(null)
          }
        }}
        onConfirm={() => void handleConfirmDeletePolicyDef()}
        title={
          deletePolicyTarget
            ? deleteTargetUsage.isInUse
              ? `Cannot delete "${deletePolicyTarget.name}"`
              : `Delete policy "${deletePolicyTarget.name}"?`
            : 'Delete Named Policy?'
        }
        message={
          deletePolicyError ? (
            <span>{deletePolicyError}</span>
          ) : deletePolicyTarget && deleteTargetUsage.isInUse ? (
            <div className="flex flex-col gap-2">
              <p>
                <strong>{deletePolicyTarget.name}</strong> is currently in use
                and cannot be deleted without breaking existing references:
              </p>
              <ul className="list-disc pl-5 flex flex-col gap-1 text-xs">
                {deleteTargetUsage.effectiveProjectCount > 0 && (
                  <li>
                    Attached to{' '}
                    <strong>
                      {deleteTargetUsage.effectiveProjectCount}{' '}
                      {deleteTargetUsage.effectiveProjectCount === 1
                        ? 'project'
                        : 'projects'}
                    </strong>
                    {deleteTargetUsage.attachedProjects.length > 0 && (
                      <>
                        {' '}
                        (
                        {deleteTargetUsage.attachedProjects
                          .slice(0, 3)
                          .map((p) => p.name)
                          .join(', ')}
                        {deleteTargetUsage.attachedProjects.length > 3
                          ? `, +${deleteTargetUsage.attachedProjects.length - 3} more`
                          : ''}
                        )
                      </>
                    )}
                  </li>
                )}
                {deleteTargetUsage.openSeeds.length > 0 && (
                  <li>
                    Referenced by{' '}
                    <strong>
                      {deleteTargetUsage.openSeeds.length}{' '}
                      {deleteTargetUsage.openSeeds.length === 1
                        ? 'active seed'
                        : 'active seeds'}
                    </strong>{' '}
                    (
                    {deleteTargetUsage.openSeeds
                      .slice(0, 3)
                      .map((s) => {
                        const slug =
                          projectsById.get(s.project_id)?.slug || s.project_id
                        return `${slug}#${s.number}`
                      })
                      .join(', ')}
                    {deleteTargetUsage.openSeeds.length > 3
                      ? `, +${deleteTargetUsage.openSeeds.length - 3} more`
                      : ''}
                    )
                  </li>
                )}
              </ul>
              <p className="text-xs text-zinc-500 dark:text-zinc-400">
                Detach this policy in <strong>Project Settings → Policies</strong>{' '}
                and finish or reassign any active seeds before deleting it.
              </p>
            </div>
          ) : deletePolicyTarget ? (
            <span>
              Permanently delete the{' '}
              <strong>{deletePolicyTarget.name}</strong> (
              <code className="text-xs font-mono">
                {deletePolicyTarget.slug}
              </code>
              ) named policy and its 5 stage rules? This action cannot be
              undone.
            </span>
          ) : (
            ''
          )
        }
        confirmText={isDeletingPolicy ? 'Deleting...' : 'Delete Policy'}
        confirmVariant="danger"
        confirmDisabled={deleteTargetUsage.isInUse}
        isLoading={isDeletingPolicy}
      />
    </>
  )
}

