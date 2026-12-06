import React, { Suspense, lazy, useEffect, useMemo, useState } from 'react'
import {
  Archive,
  BookOpen,
  Bot,
  CalendarClock,
  Edit2,
  FolderGit2,
  Loader2,
  Plus,
  Power,
  RotateCcw,
  Terminal,
} from 'lucide-react'
import { Button } from '@heroui/react'
import { useQueryClient } from '@tanstack/react-query'
import { api, ApiError } from '../api/client'
import { queryKeys } from '../api/queryClient'
import { ActionMenu } from '../components/common/ActionMenu'
import { ConfirmDialog } from '../components/common/ConfirmDialog'
import { RuntimeIcon } from '../components/common/ProviderIcon'
import { SegmentedControl } from '../components/common/SegmentedControl'
import { StageBadge } from '../components/common/StageBadge'
import { Tooltip } from '../components/common/Tooltip'
import {
  EntityPageLayout,
  EntityTableCard,
  EntityTableHeaderRow,
  SortableTh,
} from '../components/layout/EntityPageLayout'
import { AgentDrawer } from '../components/modals/AgentDrawer'
import { SkillDrawer } from '../components/modals/SkillDrawer'
import { SkillsTable, type SkillSortKey } from '../components/modals/agent/SkillsTable'

const LazyAgentBenchmarksPanel = lazy(() =>
  import('../components/modals/agent/AgentBenchmarksPanel').then((m) => ({
    default: m.AgentBenchmarksPanel,
  }))
)
import { useData } from '../context/DataContext'
import { useTranslation } from '../context/I18nContext'
import { usePagination } from '../hooks/usePagination'
import { useTableSort } from '../hooks/useTableSort'
import {
  getAgentActiveRuns,
  getRuntimeDefinition,
  getUniqueOverrideStages,
  isAgentUsed,
  resolveAgentUsage,
} from '../utils/agents'
import type {
  Agent,
  AgentKind,
  AgentProjectStageOverride,
  Skill,
} from '../types'

function formatOverrideTooltip(overrides: AgentProjectStageOverride[]): string {
  const lines = overrides.slice(0, 6).map((ov) => {
    const stageLabels = ov.stages
      .map((s) => s.charAt(0).toUpperCase() + s.slice(1))
      .join(', ')
    return `${ov.project_slug}: ${stageLabels}`
  })
  if (overrides.length > 6) {
    lines.push(`+${overrides.length - 6} more`)
  }
  return `Project stage overrides — ${lines.join(' · ')}`
}

type AgentsPrimaryTab = 'agents' | 'skills' | 'benchmarks'
type AgentStatusFilter = 'enabled' | 'paused' | 'archived' | 'all'

export const AgentsView: React.FC = () => {
  const {
    agents,
    skills,
    policies,
    projectPoliciesByProject,
    projects,
    runs,
    activeDetailId,
    viewFilterParams,
    clearDetail,
  } = useData()
  const { t } = useTranslation()
  const queryClient = useQueryClient()

  const [primaryTab, setPrimaryTab] = useState<AgentsPrimaryTab>(() => {
    try {
      const sp = new URLSearchParams(window.location.search)
      const tabParam = sp.get('tab')
      if (tabParam === 'skills') return 'skills'
      if (tabParam === 'benchmarks') return 'benchmarks'
      return 'agents'
    } catch {
      return 'agents'
    }
  })

  useEffect(() => {
    const tab = viewFilterParams?.tab
    if (tab === 'skills' || tab === 'benchmarks' || tab === 'agents') {
      setPrimaryTab(tab)
    }
  }, [viewFilterParams])
  const [statusFilter, setStatusFilter] = useState<AgentStatusFilter>('enabled')
  const [searchQuery, setSearchQuery] = useState('')

  // Agent Drawer state
  const [drawerOpen, setDrawerOpen] = useState(false)
  const [selectedAgentId, setSelectedAgentId] = useState<string | null>(null)
  const [defaultNewKind, setDefaultNewKind] = useState<AgentKind>('stage')

  // Skill Drawer state
  const [skillDrawerOpen, setSkillDrawerOpen] = useState(false)
  const [selectedSkillId, setSelectedSkillId] = useState<string | null>(null)

  // Archive Agent confirmation
  const [archiveTarget, setArchiveTarget] = useState<Agent | null>(null)
  const [archiveError, setArchiveError] = useState<string | null>(null)
  const [isArchiving, setIsArchiving] = useState(false)

  // Delete Skill confirmation
  const [deleteSkillTarget, setDeleteSkillTarget] = useState<Skill | null>(null)
  const [deleteSkillError, setDeleteSkillError] = useState<string | null>(null)
  const [isDeletingSkill, setIsDeletingSkill] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)

  const selectedAgent = useMemo(
    () => (selectedAgentId ? agents.find((a) => a.id === selectedAgentId) || null : null),
    [agents, selectedAgentId]
  )

  const selectedSkill = useMemo(
    () => (selectedSkillId ? skills.find((s) => s.id === selectedSkillId) || null : null),
    [skills, selectedSkillId]
  )

  const handleSelectPrimaryTab = (tab: AgentsPrimaryTab) => {
    setPrimaryTab(tab)
    setSearchQuery('')
    try {
      const sp = new URLSearchParams(window.location.search)
      if (tab === 'skills' || tab === 'benchmarks') {
        sp.set('tab', tab)
      } else {
        sp.delete('tab')
      }
      const qs = sp.toString()
      window.history.pushState(
        null,
        '',
        qs ? `${window.location.pathname}?${qs}` : window.location.pathname
      )
    } catch {
      // Ignore URL errors
    }
  }

  const openAgentDrawer = (
    agent: Agent | null,
    kind: AgentKind = 'stage'
  ) => {
    setSelectedAgentId(agent ? agent.id : null)
    setDefaultNewKind(kind)
    setDrawerOpen(true)
    try {
      const sp = new URLSearchParams(window.location.search)
      sp.set('open', agent ? agent.handle : 'new')
      const qs = sp.toString()
      window.history.pushState(null, '', `${window.location.pathname}?${qs}`)
    } catch {
      // Ignore URL history errors
    }
  }

  const closeAgentDrawer = () => {
    setDrawerOpen(false)
    setSelectedAgentId(null)
    clearDetail()
    try {
      const sp = new URLSearchParams(window.location.search)
      if (sp.has('open')) {
        sp.delete('open')
        const qs = sp.toString()
        window.history.pushState(
          null,
          '',
          qs ? `${window.location.pathname}?${qs}` : window.location.pathname
        )
      }
    } catch {
      // Ignore URL history errors
    }
  }

  const openSkillDrawer = (skill: Skill | null) => {
    setSelectedSkillId(skill ? skill.id : null)
    setSkillDrawerOpen(true)
  }

  const closeSkillDrawer = () => {
    setSkillDrawerOpen(false)
    setSelectedSkillId(null)
  }

  useEffect(() => {
    const syncFromUrl = () => {
      try {
        const sp = new URLSearchParams(window.location.search)
        const tabParam = sp.get('tab')
        if (tabParam === 'skills' || tabParam === 'benchmarks') {
          setPrimaryTab(tabParam)
        } else {
          setPrimaryTab('agents')
        }
        const openParam = sp.get('open') || activeDetailId
        if (openParam === 'new') {
          setSelectedAgentId(null)
          setDrawerOpen(true)
        } else if (openParam) {
          const clean = openParam.replace(/^@/, '').toLowerCase()
          const found = agents.find(
            (a) => a.id === openParam || a.handle.toLowerCase() === clean
          )
          if (found) {
            setSelectedAgentId(found.id)
            setDrawerOpen(true)
          }
        }
      } catch {
        // Ignore
      }
    }
    syncFromUrl()
    window.addEventListener('popstate', syncFromUrl)
    return () => window.removeEventListener('popstate', syncFromUrl)
  }, [agents, activeDetailId])

  const activeAgents = useMemo(
    () => agents.filter((a) => !a.archived_at),
    [agents]
  )
  const enabledCount = useMemo(
    () => activeAgents.filter((a) => a.enabled).length,
    [activeAgents]
  )
  const pausedCount = useMemo(
    () => activeAgents.filter((a) => !a.enabled).length,
    [activeAgents]
  )
  const archivedCount = useMemo(
    () => agents.filter((a) => Boolean(a.archived_at)).length,
    [agents]
  )

  const handleToggleEnabled = async (agent: Agent) => {
    setActionError(null)
    try {
      await api.agents.update(agent.id, { enabled: !agent.enabled })
      await queryClient.invalidateQueries({ queryKey: queryKeys.agents })
    } catch (err) {
      setActionError(
        err instanceof ApiError
          ? err.detail
          : err instanceof Error
            ? err.message
            : 'Failed to update agent status.'
      )
    }
  }

  const handleRestoreAgent = async (agent: Agent) => {
    setActionError(null)
    try {
      await api.agents.restore(agent.id)
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.agents }),
        queryClient.invalidateQueries({ queryKey: queryKeys.activity }),
      ])
      closeAgentDrawer()
    } catch (err) {
      setActionError(
        err instanceof ApiError
          ? err.detail
          : err instanceof Error
            ? err.message
            : 'Failed to restore agent.'
      )
    }
  }

  const handleConfirmArchive = async () => {
    if (!archiveTarget || isArchiving) return
    setIsArchiving(true)
    setArchiveError(null)
    try {
      await api.agents.archive(archiveTarget.id)
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.agents }),
        queryClient.invalidateQueries({ queryKey: queryKeys.policies }),
        queryClient.invalidateQueries({ queryKey: queryKeys.activity }),
      ])
      setArchiveTarget(null)
      closeAgentDrawer()
    } catch (err) {
      if (err instanceof ApiError) {
        setArchiveError(err.detail)
      } else {
        setArchiveError(err instanceof Error ? err.message : 'Unable to archive agent')
      }
    } finally {
      setIsArchiving(false)
    }
  }

  const handleConfirmDeleteSkill = async () => {
    if (!deleteSkillTarget || isDeletingSkill) return
    setIsDeletingSkill(true)
    setDeleteSkillError(null)
    try {
      await api.skills.archive(deleteSkillTarget.id)
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.skills }),
        queryClient.invalidateQueries({ queryKey: queryKeys.agents }),
      ])
      setDeleteSkillTarget(null)
      closeSkillDrawer()
    } catch (err) {
      if (err instanceof ApiError) {
        setDeleteSkillError(err.detail)
      } else {
        setDeleteSkillError(err instanceof Error ? err.message : 'Unable to archive skill')
      }
    } finally {
      setIsDeletingSkill(false)
    }
  }

  const usageByAgentId = useMemo(() => {
    const map = new Map<string, ReturnType<typeof resolveAgentUsage>>()
    for (const a of agents) {
      map.set(
        a.id,
        resolveAgentUsage(a, policies, projectPoliciesByProject, projects)
      )
    }
    return map
  }, [agents, policies, projectPoliciesByProject, projects])

  const filteredAgents = useMemo(() => {
    return agents.filter((a) => {
      const isArchived = Boolean(a.archived_at)
      if (statusFilter === 'enabled' && (isArchived || !a.enabled)) return false
      if (statusFilter === 'paused' && (isArchived || a.enabled)) return false
      if (statusFilter === 'archived' && !isArchived) return false

      if (searchQuery.trim()) {
        const q = searchQuery.toLowerCase().trim()
        const usage = usageByAgentId.get(a.id)
        const matchName = a.name.toLowerCase().includes(q)
        const matchHandle = a.handle.toLowerCase().includes(q)
        const matchModel = a.model.toLowerCase().includes(q)
        const matchRuntime = a.runtime.toLowerCase().includes(q)
        const matchUsage = usage
          ? usage.org_stages.some((st) => st.toLowerCase().includes(q)) ||
            usage.project_overrides.some(
              (ov) =>
                ov.project_slug.toLowerCase().includes(q) ||
                ov.project_name.toLowerCase().includes(q) ||
                ov.stages.some((st) => st.toLowerCase().includes(q))
            ) ||
            usage.routine_names.some((rn) => rn.toLowerCase().includes(q)) ||
            (!isAgentUsed(usage) && a.kind !== 'assistant' && 'unassigned'.includes(q))
          : false
        if (!matchName && !matchHandle && !matchModel && !matchRuntime && !matchUsage) {
          return false
        }
      }
      return true
    })
  }, [agents, statusFilter, searchQuery, usageByAgentId])

  const filteredSkills = useMemo(() => {
    if (!searchQuery.trim()) return skills
    const q = searchQuery.toLowerCase().trim()
    return skills.filter(
      (s) =>
        s.name.toLowerCase().includes(q) ||
        s.slug.toLowerCase().includes(q) ||
        (s.description || '').toLowerCase().includes(q)
    )
  }, [skills, searchQuery])

  type AgentSortKey = 'name' | 'stages' | 'runtime' | 'status'

  const {
    sortedItems: sortedAgents,
    sortConfig: agentSortConfig,
    requestSort: requestAgentSort,
  } = useTableSort<Agent, AgentSortKey>({
    items: filteredAgents,
    initialKey: 'stages',
    initialDirection: 'asc',
    customComparators: {
      name: (a, b) => a.name.localeCompare(b.name),
      stages: (a, b) => {
        const stageOrder: Record<string, number> = {
          ideate: 0,
          plan: 1,
          execute: 2,
          review: 3,
          merge: 4,
        }
        const usageA =
          usageByAgentId.get(a.id) ||
          resolveAgentUsage(a, policies, projectPoliciesByProject, projects)
        const usageB =
          usageByAgentId.get(b.id) ||
          resolveAgentUsage(b, policies, projectPoliciesByProject, projects)
        const ovStagesA = getUniqueOverrideStages(usageA.project_overrides)
        const ovStagesB = getUniqueOverrideStages(usageB.project_overrides)

        const rankAgent = (ag: Agent, u: typeof usageA, ov: typeof ovStagesA): number => {
          if (u.org_stages.length > 0) return 0
          if (ov.length > 0) return 1
          if (u.routine_count > 0) return 2
          if (u.session_count > 0) return 3
          if (ag.kind === 'assistant') return 4
          return 5
        }

        const groupA = rankAgent(a, usageA, ovStagesA)
        const groupB = rankAgent(b, usageB, ovStagesB)
        if (groupA !== groupB) return groupA - groupB

        if (groupA === 0) {
          const minStageA = stageOrder[usageA.org_stages[0]] ?? 99
          const minStageB = stageOrder[usageB.org_stages[0]] ?? 99
          if (minStageA !== minStageB) return minStageA - minStageB
          if (usageA.org_stages.length !== usageB.org_stages.length) {
            return usageB.org_stages.length - usageA.org_stages.length
          }
        } else if (groupA === 1) {
          const minStageA = stageOrder[ovStagesA[0]] ?? 99
          const minStageB = stageOrder[ovStagesB[0]] ?? 99
          if (minStageA !== minStageB) return minStageA - minStageB
          if (usageA.project_overrides.length !== usageB.project_overrides.length) {
            return usageB.project_overrides.length - usageA.project_overrides.length
          }
        } else if (groupA === 2) {
          if (usageA.routine_count !== usageB.routine_count) {
            return usageB.routine_count - usageA.routine_count
          }
        } else if (groupA === 3) {
          if (usageA.session_count !== usageB.session_count) {
            return usageB.session_count - usageA.session_count
          }
        }
        return a.name.localeCompare(b.name)
      },
      runtime: (a, b) =>
        `${a.runtime}:${a.model}`.localeCompare(`${b.runtime}:${b.model}`),
      status: (a, b) => (a.enabled === b.enabled ? 0 : a.enabled ? -1 : 1),
    },
  })

  const {
    sortedItems: sortedSkills,
    sortConfig: skillSortConfig,
    requestSort: requestSkillSort,
  } = useTableSort<Skill, SkillSortKey>({
    items: filteredSkills,
    initialKey: 'name',
    initialDirection: 'asc',
    customComparators: {
      name: (a, b) => a.name.localeCompare(b.name),
      agents: (a, b) => {
        const countA = activeAgents.filter(
          (ag) => ag.skills.includes(a.id) || ag.skills.includes(a.slug)
        ).length
        const countB = activeAgents.filter(
          (ag) => ag.skills.includes(b.id) || ag.skills.includes(b.slug)
        ).length
        return countB - countA
      },
    },
  })

  const { paginatedItems: pagedAgents, paginationProps: agentsPagination } =
    usePagination({
      items: sortedAgents,
      initialPageSize: 20,
    })

  const { paginatedItems: pagedSkills, paginationProps: skillsPagination } =
    usePagination({
      items: sortedSkills,
      initialPageSize: 10,
    })

  const primaryTabItems = [
    { id: 'agents', label: t('agents.title'), count: enabledCount },
    { id: 'skills', label: t('agents.skills.title'), count: skills.length },
    { id: 'benchmarks', label: 'Benchmarks' },
  ]

  const statusTabItems = [
    { id: 'enabled', label: t('agents.tabs.enabled'), count: enabledCount },
    { id: 'paused', label: t('agents.tabs.paused'), count: pausedCount },
    ...(archivedCount > 0
      ? [{ id: 'archived', label: t('agents.tabs.archived'), count: archivedCount }]
      : []),
    { id: 'all', label: t('agents.tabs.all'), count: agents.length },
  ]

  const isSkillsTab = primaryTab === 'skills'
  const isBenchmarksTab = primaryTab === 'benchmarks'

  return (
    <>
      <EntityPageLayout
        title={t('agents.title')}
        subtitle={
          isSkillsTab
            ? t('agents.skills.subtitle')
            : isBenchmarksTab
              ? 'Empirical first-pass approval rate, rework multiplier, and cost-per-seed across agents, runtimes, models, and stages.'
              : t('agents.subtitle')
        }
        count={enabledCount}
        isGlobal
        primaryAction={
          isBenchmarksTab
            ? undefined
            : {
                label: isSkillsTab ? t('agents.skills.create') : t('agents.register'),
                onClick: () =>
                  isSkillsTab ? openSkillDrawer(null) : openAgentDrawer(null, 'stage'),
              }
        }
        storageKey="gitseed_view_agents"
        metrics={
          actionError ? (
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
          ) : undefined
        }
        searchQuery={searchQuery}
        onSearchChange={setSearchQuery}
        searchPlaceholder={
          isSkillsTab
            ? t('agents.skills.searchPlaceholder')
            : isBenchmarksTab
              ? 'Filter benchmarks by @agent, model, runtime, or stage...'
              : t('agents.searchPlaceholder')
        }
        isEmpty={
          isBenchmarksTab
            ? false
            : isSkillsTab
              ? filteredSkills.length === 0
              : filteredAgents.length === 0
        }
        filterTabs={
          <div className="flex items-center gap-3 flex-nowrap shrink-0">
            <SegmentedControl
              items={primaryTabItems}
              selectedId={primaryTab}
              onSelect={(id) => handleSelectPrimaryTab(id as AgentsPrimaryTab)}
            />
            {primaryTab === 'agents' && (
              <>
                <div className="h-5 w-px bg-zinc-200 dark:bg-zinc-800 shrink-0" />
                <SegmentedControl
                  items={statusTabItems}
                  selectedId={statusFilter}
                  onSelect={(id) => setStatusFilter(id as AgentStatusFilter)}
                />
              </>
            )}
          </div>
        }
        emptyMessage={
          isSkillsTab ? (
            searchQuery ? (
              <div className="flex flex-col items-center gap-3">
                <div className="w-11 h-11 rounded-2xl bg-zinc-100 dark:bg-zinc-800/80 border border-zinc-200/70 dark:border-zinc-700/60 text-zinc-400 flex items-center justify-center">
                  <BookOpen size={20} />
                </div>
                <h3 className="font-heading text-base font-bold text-zinc-900 dark:text-zinc-100">
                  No skills match the current search
                </h3>
                <button
                  type="button"
                  onClick={() => setSearchQuery('')}
                  className="text-xs font-semibold text-teal-600 dark:text-teal-400 hover:underline cursor-pointer"
                >
                  Clear search
                </button>
              </div>
            ) : (
              <div className="flex flex-col items-center gap-3">
                <div className="w-11 h-11 rounded-2xl bg-teal-500/10 border border-teal-500/20 text-teal-600 dark:text-teal-400 flex items-center justify-center">
                  <BookOpen size={20} />
                </div>
                <h3 className="font-heading text-base font-bold text-zinc-900 dark:text-zinc-100">
                  No skills defined yet
                </h3>
                <p className="text-xs sm:text-sm text-zinc-500 dark:text-zinc-400 max-w-md leading-relaxed">
                  Create a reusable Markdown skill playbook and attach it to any agent.
                </p>
                <Button
                  type="button"
                  variant="primary"
                  size="sm"
                  onClick={() => openSkillDrawer(null)}
                  className="mt-1 rounded-xl text-xs font-semibold flex items-center gap-1.5 shadow-md shadow-teal-600/20 cursor-pointer"
                >
                  <Plus size={14} />
                  <span>Create First Skill</span>
                </Button>
              </div>
            )
          ) : agents.length === 0 && !searchQuery && statusFilter === 'enabled' ? (
            <div className="flex flex-col items-center gap-3">
              <div className="w-11 h-11 rounded-2xl bg-teal-500/10 border border-teal-500/20 text-teal-600 dark:text-teal-400 flex items-center justify-center">
                <Bot size={20} />
              </div>
              <h3 className="font-heading text-base font-bold text-zinc-900 dark:text-zinc-100">
                No agents registered yet
              </h3>
              <p className="text-xs sm:text-sm text-zinc-500 dark:text-zinc-400 max-w-md leading-relaxed">
                Register stage and interactive coding agents backed by your preferred CLI runtimes, models, and skills.
              </p>
              <Button
                type="button"
                variant="primary"
                size="sm"
                onClick={() => openAgentDrawer(null, 'stage')}
                className="mt-1 rounded-xl text-xs font-semibold flex items-center gap-1.5 shadow-md shadow-teal-600/20 cursor-pointer"
              >
                <Plus size={14} />
                <span>Register First Agent</span>
              </Button>
            </div>
          ) : (
            <div className="flex flex-col items-center gap-3">
              <div className="w-11 h-11 rounded-2xl bg-zinc-100 dark:bg-zinc-800/80 border border-zinc-200/70 dark:border-zinc-700/60 text-zinc-400 flex items-center justify-center">
                <Bot size={20} />
              </div>
              <h3 className="font-heading text-base font-bold text-zinc-900 dark:text-zinc-100">
                {t('agents.noMatch')}
              </h3>
              {(statusFilter !== 'enabled' || searchQuery) && (
                <button
                  type="button"
                  onClick={() => {
                    setStatusFilter('enabled')
                    setSearchQuery('')
                  }}
                  className="text-xs font-semibold text-teal-600 dark:text-teal-400 hover:underline cursor-pointer"
                >
                  {t('agents.clearFilter')}
                </button>
              )}
            </div>
          )
        }
        pagination={
          isBenchmarksTab
            ? undefined
            : isSkillsTab
              ? skillsPagination
              : agentsPagination
        }
        renderList={() =>
          isBenchmarksTab ? (
            <Suspense
              fallback={
                <div className="py-16 flex items-center justify-center gap-2 text-sm text-zinc-500 dark:text-zinc-400">
                  <Loader2 size={15} className="animate-spin text-teal-500" />
                  <span>Loading benchmarks…</span>
                </div>
              }
            >
              <LazyAgentBenchmarksPanel
                projects={projects}
                searchQuery={searchQuery}
              />
            </Suspense>
          ) : isSkillsTab ? (
            <SkillsTable
              skills={pagedSkills}
              agents={agents}
              selectedSkillId={selectedSkillId}
              sortKey={skillSortConfig.key}
              sortDirection={skillSortConfig.direction}
              onSort={requestSkillSort}
              onSelectSkill={(skill) => openSkillDrawer(skill)}
              onDeleteSkill={(skill) => {
                setDeleteSkillError(null)
                setDeleteSkillTarget(skill)
              }}
            />
          ) : (
            <EntityTableCard>
              <EntityTableHeaderRow>
                <SortableTh<AgentSortKey>
                  sortKey="name"
                  currentSortKey={agentSortConfig.key}
                  currentSortDirection={agentSortConfig.direction}
                  onSort={requestAgentSort}
                >
                  {t('agents.table.agent')}
                </SortableTh>
                <SortableTh<AgentSortKey>
                  sortKey="stages"
                  currentSortKey={agentSortConfig.key}
                  currentSortDirection={agentSortConfig.direction}
                  onSort={requestAgentSort}
                >
                  {t('agents.table.usedIn')}
                </SortableTh>
                <SortableTh<AgentSortKey>
                  sortKey="runtime"
                  currentSortKey={agentSortConfig.key}
                  currentSortDirection={agentSortConfig.direction}
                  onSort={requestAgentSort}
                >
                  {t('agents.table.runtimeModel')}
                </SortableTh>
                <th className="py-3 px-4 text-left font-semibold text-zinc-700 dark:text-zinc-300">
                  First-Pass · $/Seed
                </th>
                <SortableTh<AgentSortKey>
                  sortKey="status"
                  currentSortKey={agentSortConfig.key}
                  currentSortDirection={agentSortConfig.direction}
                  onSort={requestAgentSort}
                >
                  {t('agents.table.status')}
                </SortableTh>
                <th className="py-3 px-4 text-right font-semibold text-zinc-700 dark:text-zinc-300">
                  {t('agents.table.actions')}
                </th>
              </EntityTableHeaderRow>
              <tbody className="divide-y divide-zinc-200 dark:divide-zinc-800/60">
                {pagedAgents.map((agent) => {
                  const usage =
                    usageByAgentId.get(agent.id) ||
                    resolveAgentUsage(
                      agent,
                      policies,
                      projectPoliciesByProject,
                      projects
                    )
                  const overrideStages = getUniqueOverrideStages(
                    usage.project_overrides
                  )
                  const activeRuns = getAgentActiveRuns(agent.id, runs)
                  const runtimeDef = getRuntimeDefinition(agent.runtime)
                  const isArchived = Boolean(agent.archived_at)
                  const isSelected = selectedAgentId === agent.id

                  return (
                    <tr
                      key={agent.id}
                      onClick={() => openAgentDrawer(agent)}
                      className={`transition-colors cursor-pointer ${isSelected
                          ? 'bg-teal-500/[0.06] dark:bg-teal-500/10'
                          : 'hover:bg-zinc-100/80 dark:hover:bg-zinc-800/40'
                        } ${!agent.enabled || isArchived ? 'opacity-60' : ''}`}
                    >
                      <td className="py-3.5 px-4">
                        <div className="flex items-center gap-3 min-w-0">
                          <div className="w-8 h-8 rounded-xl bg-zinc-100 dark:bg-zinc-800 text-zinc-600 dark:text-zinc-400 border border-zinc-200/80 dark:border-zinc-700/80 flex items-center justify-center shrink-0">
                            <Bot size={15} />
                          </div>
                          <div className="flex items-center gap-2 min-w-0">
                            <span className="font-semibold text-xs text-zinc-900 dark:text-zinc-100 truncate">
                              {agent.name}
                            </span>
                            <span className="font-mono text-xs text-zinc-500 dark:text-zinc-400">
                              @{agent.handle}
                            </span>
                          </div>
                        </div>
                      </td>

                      <td className="py-3.5 px-4 whitespace-nowrap">
                        {agent.kind === 'assistant' && !isAgentUsed(usage) ? (
                          <span className="text-xs text-zinc-600 dark:text-zinc-300">
                            {t('agents.systemAssistant.badge')}
                          </span>
                        ) : isAgentUsed(usage) || agent.kind === 'assistant' ? (
                          <div className="flex items-center gap-1.5 flex-wrap">
                            {agent.kind === 'assistant' && (
                              <span className="text-xs text-zinc-600 dark:text-zinc-300">
                                {t('agents.systemAssistant.badge')}
                              </span>
                            )}

                            {usage.org_stages.map((st) => (
                              <StageBadge key={`org-${st}`} stage={st} />
                            ))}

                            {usage.org_stages.length > 0 &&
                              usage.project_overrides.length > 0 && (
                                <Tooltip
                                  content={formatOverrideTooltip(
                                    usage.project_overrides
                                  )}
                                >
                                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-xs font-medium bg-zinc-100 dark:bg-zinc-800/80 text-zinc-600 dark:text-zinc-300 border border-zinc-200/80 dark:border-zinc-700/70 tabular-nums">
                                    <FolderGit2 size={11} className="shrink-0 text-zinc-400" />
                                    <span>
                                      +{usage.project_overrides.length}{' '}
                                      {usage.project_overrides.length === 1
                                        ? 'project'
                                        : 'projects'}
                                    </span>
                                  </span>
                                </Tooltip>
                              )}

                            {usage.org_stages.length === 0 &&
                              overrideStages.length > 0 && (
                                <>
                                  {overrideStages.map((st) => (
                                    <StageBadge key={`ov-${st}`} stage={st} />
                                  ))}
                                  <Tooltip
                                    content={formatOverrideTooltip(
                                      usage.project_overrides
                                    )}
                                  >
                                    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-xs font-medium bg-zinc-100 dark:bg-zinc-800/80 text-zinc-600 dark:text-zinc-300 border border-zinc-200/80 dark:border-zinc-700/70 tabular-nums">
                                      <FolderGit2
                                        size={11}
                                        className="shrink-0 text-zinc-400"
                                      />
                                      <span>
                                        {usage.project_overrides.length === 1
                                          ? `in ${usage.project_overrides[0].project_slug}`
                                          : `in ${usage.project_overrides.length} projects`}
                                      </span>
                                    </span>
                                  </Tooltip>
                                </>
                              )}

                            {usage.routine_count > 0 && (
                              <Tooltip
                                content={
                                  usage.routine_names.length > 0
                                    ? `Active routines — ${usage.routine_names.join(', ')}${
                                        usage.routine_count > usage.routine_names.length
                                          ? ` (+${usage.routine_count - usage.routine_names.length} more)`
                                          : ''
                                      }`
                                    : 'Assigned to active routines'
                                }
                              >
                                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-xs font-medium bg-teal-500/10 text-teal-700 dark:text-teal-300 border border-teal-500/20 tabular-nums">
                                  <CalendarClock size={11} className="shrink-0" />
                                  <span>
                                    {usage.routine_count === 1
                                      ? '1 routine'
                                      : `${usage.routine_count} routines`}
                                  </span>
                                </span>
                              </Tooltip>
                            )}

                            {usage.session_count > 0 && (
                              <Tooltip content="Active or saved interactive coding sessions">
                                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-xs font-medium bg-zinc-100 dark:bg-zinc-800/80 text-zinc-600 dark:text-zinc-300 border border-zinc-200/80 dark:border-zinc-700/70 tabular-nums">
                                  <Terminal size={11} className="shrink-0 text-zinc-400" />
                                  <span>
                                    {usage.session_count === 1
                                      ? '1 session'
                                      : `${usage.session_count} sessions`}
                                  </span>
                                </span>
                              </Tooltip>
                            )}
                          </div>
                        ) : (
                          <span className="text-xs text-zinc-400 dark:text-zinc-500">
                            Unassigned
                          </span>
                        )}
                      </td>

                      <td className="py-3.5 px-4 whitespace-nowrap">
                        <div className="flex items-center gap-1.5 text-xs">
                          <RuntimeIcon runtime={agent.runtime} size={13} />
                          <span className="font-medium text-zinc-800 dark:text-zinc-200">
                            {runtimeDef.shortLabel}
                          </span>
                          <span className="text-zinc-400">·</span>
                          <span className="font-mono text-zinc-500 dark:text-zinc-400">
                            {agent.model}
                          </span>
                        </div>
                      </td>

                      <td className="py-3.5 px-4 whitespace-nowrap">
                        {agent.run_count > 0 ? (
                          <div className="flex items-center gap-2 text-xs font-mono">
                            <span
                              className={
                                (agent.first_pass_rate ?? 0) >= 80
                                  ? 'font-semibold text-emerald-600 dark:text-emerald-400'
                                  : (agent.first_pass_rate ?? 0) >= 50
                                    ? 'font-semibold text-amber-600 dark:text-amber-400'
                                    : 'font-semibold text-rose-600 dark:text-rose-400'
                              }
                            >
                              {agent.first_pass_rate != null
                                ? `${agent.first_pass_rate.toFixed(0)}%`
                                : '-'}
                            </span>
                            <span className="text-zinc-400">·</span>
                            <span className="text-zinc-700 dark:text-zinc-300">
                              ${Number(agent.avg_cost_per_seed || 0).toFixed(2)}/seed
                            </span>
                          </div>
                        ) : (
                          <span className="text-xs text-zinc-400 dark:text-zinc-500">
                            No runs yet
                          </span>
                        )}
                      </td>

                      <td className="py-3.5 px-4 whitespace-nowrap">
                        {activeRuns.length > 0 ? (
                          <span className="inline-flex items-center gap-1.5 text-xs font-medium text-sky-600 dark:text-sky-400">
                            <span className="w-2 h-2 rounded-full bg-sky-500 animate-pulse" />
                            <span>Running ({activeRuns.length})</span>
                          </span>
                        ) : isArchived ? (
                          <span className="inline-flex items-center gap-1.5 text-xs text-zinc-400">
                            <span className="w-2 h-2 rounded-full bg-zinc-400" />
                            <span>Archived</span>
                          </span>
                        ) : agent.enabled ? (
                          <span className="inline-flex items-center gap-1.5 text-xs text-zinc-700 dark:text-zinc-300">
                            <span className="w-2 h-2 rounded-full bg-emerald-500" />
                            <span>{t('agents.status.enabled')}</span>
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1.5 text-xs text-zinc-500 dark:text-zinc-400">
                            <span className="w-2 h-2 rounded-full bg-zinc-400" />
                            <span>{t('agents.status.paused')}</span>
                          </span>
                        )}
                      </td>

                      <td
                        className="py-3.5 px-4 text-right whitespace-nowrap"
                        onClick={(e) => e.stopPropagation()}
                      >
                        <ActionMenu
                          items={[
                            {
                              label: t('agents.actions.edit'),
                              icon: <Edit2 size={14} />,
                              onClick: () => openAgentDrawer(agent),
                            },
                            ...(!isArchived
                              ? [
                                {
                                  label: agent.enabled
                                    ? t('agents.actions.pause')
                                    : t('agents.actions.enable'),
                                  icon: <Power size={14} />,
                                  onClick: () => handleToggleEnabled(agent),
                                },
                                {
                                  label: 'Archive Agent',
                                  icon: <Archive size={14} />,
                                  variant: 'danger' as const,
                                  onClick: () => {
                                    setArchiveError(null)
                                    setArchiveTarget(agent)
                                  },
                                },
                              ]
                              : [
                                {
                                  label: 'Restore Agent',
                                  icon: <RotateCcw size={14} />,
                                  onClick: () => handleRestoreAgent(agent),
                                },
                              ]),
                          ]}
                        />
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </EntityTableCard>
          )
        }
      />

      <AgentDrawer
        isOpen={drawerOpen}
        onClose={closeAgentDrawer}
        agentToEdit={selectedAgent}
        defaultKind={defaultNewKind}
        onArchive={(agent) => {
          setArchiveError(null)
          setArchiveTarget(agent)
        }}
        onRestore={handleRestoreAgent}
        onNavigateToSkills={() => {
          handleSelectPrimaryTab('skills')
          openSkillDrawer(null)
        }}
      />

      <SkillDrawer
        isOpen={skillDrawerOpen}
        onClose={closeSkillDrawer}
        skillToEdit={selectedSkill}
        onDelete={(skill) => {
          setDeleteSkillError(null)
          setDeleteSkillTarget(skill)
        }}
      />

      <ConfirmDialog
        isOpen={Boolean(archiveTarget)}
        onCancel={() => {
          if (!isArchiving) {
            setArchiveTarget(null)
            setArchiveError(null)
          }
        }}
        onConfirm={handleConfirmArchive}
        title={
          archiveTarget
            ? `Archive @${archiveTarget.handle}?`
            : 'Archive Agent?'
        }
        message={
          archiveError ||
          (archiveTarget
            ? `This will archive ${archiveTarget.name} (@${archiveTarget.handle}) and remove it from active dispatch. You can restore it later from the Archived tab.`
            : '')
        }
        confirmText={isArchiving ? 'Archiving...' : 'Archive Agent'}
        confirmVariant="danger"
        isLoading={isArchiving}
      />

      <ConfirmDialog
        isOpen={Boolean(deleteSkillTarget)}
        onCancel={() => {
          if (!isDeletingSkill) {
            setDeleteSkillTarget(null)
            setDeleteSkillError(null)
          }
        }}
        onConfirm={handleConfirmDeleteSkill}
        title={
          deleteSkillTarget
            ? `Archive skill "${deleteSkillTarget.name}"?`
            : 'Archive Skill?'
        }
        message={
          deleteSkillError ||
          (deleteSkillTarget
            ? `This will archive the skill "${deleteSkillTarget.name}" (${deleteSkillTarget.slug}). Skills attached to an active agent cannot be archived until detached.`
            : '')
        }
        confirmText={isDeletingSkill ? 'Archiving...' : 'Archive Skill'}
        confirmVariant="danger"
        isLoading={isDeletingSkill}
      />
    </>
  )
}
