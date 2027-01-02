import React, { useEffect, useMemo, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertCircle,
  Check,
  ChevronDown,
  Copy,
  DollarSign,
  FileCode2,
  FlaskConical,
  Globe,
  Layers,
  Lock,
  Play,
  RotateCcw,
  Sliders,
  Terminal,
} from 'lucide-react'
import { Button } from '@heroui/react'
import { api } from '../../../api/client'
import { queryKeys } from '../../../api/queryClient'
import {
  buildCustomRunnerDockerfile,
  getStackPreset,
  inferStackPresetFromConfig,
  STACK_PRESETS,
  type StackPresetId,
} from '../../../constants/sandboxPresets'
import { useAuth } from '../../../context/AuthContext'
import { SegmentedControl } from '../../common/SegmentedControl'
import { ProjectAccessAndDangerCards } from './ProjectAccessAndDangerCards'
import { ProjectRepositoriesCard } from './ProjectRepositoriesCard'
import { ProjectWebhooksCard } from './ProjectWebhooksCard'
import { useData } from '../../../context/DataContext'
import { useTranslation } from '../../../context/I18nContext'
import type {
  Project,
  ProjectRepository,
  ProjectVisibility,
  WorkflowTrack,
} from '../../../types'

export interface ProjectSettingsTabProps {
  project: Project
  repos: ProjectRepository[]
  canManage: boolean
  initialSection?: string | null
}

export const ProjectSettingsTab: React.FC<ProjectSettingsTabProps> = ({
  project,
  repos,
  canManage,
  initialSection = null,
}) => {
  const queryClient = useQueryClient()
  const { user } = useAuth()
  const { backends, orgSettings } = useData()
  const { t } = useTranslation()
  const isOrgAdmin = user?.org_role === 'admin'

  // General form state
  const [name, setName] = useState(project.name)
  const [slug, setSlug] = useState(project.slug)
  const [description, setDescription] = useState(project.description || '')
  const [visibility, setVisibility] = useState<ProjectVisibility>(
    project.visibility
  )
  const [tagsInput, setTagsInput] = useState((project.tags || []).join(', '))

  // Spend & Concurrency overrides
  const [monthlyBudget, setMonthlyBudget] = useState<string>(
    project.monthly_budget !== null && project.monthly_budget !== undefined
      ? String(project.monthly_budget)
      : ''
  )
  const [seedBudgetCap, setSeedBudgetCap] = useState<string>(
    project.seed_budget_cap !== null && project.seed_budget_cap !== undefined
      ? String(project.seed_budget_cap)
      : ''
  )
  const [spendCheckpoint, setSpendCheckpoint] = useState<string>(
    project.spend_checkpoint !== null && project.spend_checkpoint !== undefined
      ? String(project.spend_checkpoint)
      : ''
  )
  const [maxConcurrentRuns, setMaxConcurrentRuns] = useState<string>(
    project.max_concurrent_runs !== null &&
      project.max_concurrent_runs !== undefined
      ? String(project.max_concurrent_runs)
      : ''
  )

  // Sandbox & Test Commands (project.sandbox_config)
  const [stackPreset, setStackPreset] = useState<StackPresetId>(() =>
    inferStackPresetFromConfig(project.sandbox_config)
  )
  const [sandboxImage, setSandboxImage] = useState<string>(
    project.sandbox_config?.image || ''
  )
  const [runnerImage, setRunnerImage] = useState<string>(
    project.sandbox_config?.runner_image || ''
  )
  const [showDockerfileHelper, setShowDockerfileHelper] = useState(false)
  const [copiedDockerfile, setCopiedDockerfile] = useState(false)
  const [sandboxSetupCmd, setSandboxSetupCmd] = useState<string>(
    project.sandbox_config?.setup_command || ''
  )
  const [sandboxRunCmd, setSandboxRunCmd] = useState<string>(
    project.sandbox_config?.run_command || ''
  )
  const [sandboxTestCmd, setSandboxTestCmd] = useState<string>(
    project.sandbox_config?.test_command || ''
  )
  const [sandboxGlobsInput, setSandboxGlobsInput] = useState<string>(
    (project.sandbox_config?.artifact_globs || []).join(', ')
  )
  const [blockedPathsInput, setBlockedPathsInput] = useState<string>(
    (project.sandbox_config?.blocked_paths || []).join(', ')
  )
  const [requireTestsPass, setRequireTestsPass] = useState<boolean>(
    Boolean(project.sandbox_config?.require_tests_pass)
  )
  const [enableDependencyCache, setEnableDependencyCache] = useState<boolean>(
    project.sandbox_config?.enable_dependency_cache !== false
  )
  const [enableWarmWorkspace, setEnableWarmWorkspace] = useState<boolean>(
    Boolean(project.sandbox_config?.enable_warm_workspace)
  )
  const [batchExecuteTasks, setBatchExecuteTasks] = useState<boolean>(
    project.sandbox_config?.batch_execute_tasks !== false
  )
  const [strictCliExecution, setStrictCliExecution] = useState<boolean>(
    Boolean(project.sandbox_config?.strict_cli_execution)
  )
  const [gitCloneDepth, setGitCloneDepth] = useState<string>(
    project.sandbox_config?.git_clone_depth !== undefined &&
      project.sandbox_config?.git_clone_depth !== null
      ? String(project.sandbox_config.git_clone_depth)
      : '50'
  )
  const [autoRebaseSeedBranch, setAutoRebaseSeedBranch] = useState<boolean>(
    project.sandbox_config?.auto_rebase_seed_branch !== false
  )
  const [stageSeedsByDefault, setStageSeedsByDefault] = useState<boolean>(
    project.sandbox_config?.stage_seeds_by_default !== undefined &&
      project.sandbox_config?.stage_seeds_by_default !== null
      ? Boolean(project.sandbox_config.stage_seeds_by_default)
      : Boolean(orgSettings?.default_stage_seeds)
  )
  const [defaultWorkflowTrack, setDefaultWorkflowTrack] = useState<
    WorkflowTrack | ''
  >(
    (project.sandbox_config?.default_workflow_track as WorkflowTrack | undefined) ||
    ''
  )
  const initialIdleMinutes = project.sandbox_config?.session_idle_minutes
  const [autoSleepSessions, setAutoSleepSessions] = useState<boolean>(
    initialIdleMinutes !== 0
  )
  const [sessionIdleMinutes, setSessionIdleMinutes] = useState<string>(
    typeof initialIdleMinutes === 'number' && initialIdleMinutes > 0
      ? String(initialIdleMinutes)
      : '30'
  )

  const [isSavingGeneral, setIsSavingGeneral] = useState(false)
  const [isSavingBudget, setIsSavingBudget] = useState(false)
  const [isSavingSandbox, setIsSavingSandbox] = useState(false)
  const [savedNotice, setSavedNotice] = useState<string | null>(null)
  const [errorMessage, setErrorMessage] = useState<string | null>(null)
  const [confirmArchiveOpen, setConfirmArchiveOpen] = useState(false)

  const parsedTags = tagsInput
    .split(',')
    .map((tag) => tag.trim())
    .filter(Boolean)

  const isGeneralDirty =
    name.trim() !== project.name ||
    slug.trim().toLowerCase() !== project.slug ||
    description.trim() !== (project.description || '').trim() ||
    visibility !== project.visibility ||
    parsedTags.join(',') !== (project.tags || []).join(',')

  const normalizeNum = (val: string | number | null | undefined): number | null => {
    if (val === null || val === undefined) return null
    const str = String(val).trim()
    if (!str) return null
    const num = Number(str)
    return Number.isFinite(num) ? num : null
  }

  const isBudgetDirty =
    normalizeNum(monthlyBudget) !== normalizeNum(project.monthly_budget) ||
    normalizeNum(seedBudgetCap) !== normalizeNum(project.seed_budget_cap) ||
    normalizeNum(spendCheckpoint) !== normalizeNum(project.spend_checkpoint) ||
    normalizeNum(maxConcurrentRuns) !== normalizeNum(project.max_concurrent_runs)

  const parsedSandboxGlobs = sandboxGlobsInput
    .split(',')
    .map((g) => g.trim())
    .filter(Boolean)

  const parsedBlockedPaths = blockedPathsInput
    .split(',')
    .map((p) => p.trim())
    .filter(Boolean)

  const { data: resolvedSandboxCfg } = useQuery({
    queryKey: queryKeys.projectSandboxConfig(project.id),
    queryFn: () => api.projects.getSandboxConfig(project.id),
    staleTime: 30_000,
  })

  const selectedPresetDef = useMemo(() => getStackPreset(stackPreset), [stackPreset])
  const dockerfilePresetId = useMemo<StackPresetId>(() => {
    if (stackPreset !== 'auto') return stackPreset
    const det = (resolvedSandboxCfg?.detected_stack || '').trim().toLowerCase()
    if (STACK_PRESETS.some((p) => p.id === det)) return det as StackPresetId
    return 'auto'
  }, [resolvedSandboxCfg?.detected_stack, stackPreset])

  const generatedDockerfile = useMemo(
    () =>
      buildCustomRunnerDockerfile({
        presetId: dockerfilePresetId,
        projectSlug: project.slug,
      }),
    [dockerfilePresetId, project.slug]
  )

  const handleSelectStackPreset = (nextPresetId: StackPresetId) => {
    setStackPreset(nextPresetId)
    if (nextPresetId === 'auto') {
      setSandboxImage('')
      setSandboxRunCmd('')
      setSandboxTestCmd('')
      setSandboxGlobsInput('')
      return
    }
    if (nextPresetId === 'custom') return
    const def = getStackPreset(nextPresetId)
    setSandboxImage(def.image)
    setSandboxRunCmd(def.runCommand)
    setSandboxTestCmd(def.testCommand)
    setSandboxGlobsInput(def.artifactGlobs.join(', '))
  }

  const isSandboxDirty =
    stackPreset !== inferStackPresetFromConfig(project.sandbox_config) ||
    sandboxImage.trim() !== (project.sandbox_config?.image || '').trim() ||
    (isOrgAdmin &&
      runnerImage.trim() !== (project.sandbox_config?.runner_image || '').trim()) ||
    sandboxSetupCmd.trim() !==
    (project.sandbox_config?.setup_command || '').trim() ||
    sandboxRunCmd.trim() !==
    (project.sandbox_config?.run_command || '').trim() ||
    sandboxTestCmd.trim() !==
    (project.sandbox_config?.test_command || '').trim() ||
    parsedSandboxGlobs.join(',') !==
    (project.sandbox_config?.artifact_globs || []).join(',') ||
    parsedBlockedPaths.join(',') !==
    (project.sandbox_config?.blocked_paths || []).join(',') ||
    requireTestsPass !== Boolean(project.sandbox_config?.require_tests_pass) ||
    enableDependencyCache !==
    (project.sandbox_config?.enable_dependency_cache !== false) ||
    enableWarmWorkspace !==
    Boolean(project.sandbox_config?.enable_warm_workspace) ||
    (() => {
      const savedIdle = project.sandbox_config?.session_idle_minutes
      const currentIdle = autoSleepSessions
        ? Math.max(1, parseInt(sessionIdleMinutes.trim(), 10) || 30)
        : 0
      const savedEnabled = savedIdle !== 0
      if (autoSleepSessions !== savedEnabled) return true
      if (!autoSleepSessions) return false
      return (
        typeof savedIdle === 'number' &&
        savedIdle > 0 &&
        currentIdle !== savedIdle
      ) || (savedIdle === undefined && currentIdle !== 30)
    })() ||
    batchExecuteTasks !==
    (project.sandbox_config?.batch_execute_tasks !== false) ||
    strictCliExecution !==
    Boolean(project.sandbox_config?.strict_cli_execution) ||
    (normalizeNum(gitCloneDepth) ?? 50) !==
    (normalizeNum(project.sandbox_config?.git_clone_depth) ?? 50) ||
    autoRebaseSeedBranch !==
    (project.sandbox_config?.auto_rebase_seed_branch !== false) ||
    stageSeedsByDefault !==
    (project.sandbox_config?.stage_seeds_by_default !== undefined &&
      project.sandbox_config?.stage_seeds_by_default !== null
      ? Boolean(project.sandbox_config.stage_seeds_by_default)
      : Boolean(orgSettings?.default_stage_seeds)) ||
    defaultWorkflowTrack !==
    ((project.sandbox_config?.default_workflow_track as
      | WorkflowTrack
      | undefined) || '')

  useEffect(() => {
    setName(project.name)
    setSlug(project.slug)
    setDescription(project.description || '')
    setVisibility(project.visibility)
    setTagsInput((project.tags || []).join(', '))
    setMonthlyBudget(
      project.monthly_budget !== null && project.monthly_budget !== undefined
        ? String(project.monthly_budget)
        : ''
    )
    setSeedBudgetCap(
      project.seed_budget_cap !== null && project.seed_budget_cap !== undefined
        ? String(project.seed_budget_cap)
        : ''
    )
    setSpendCheckpoint(
      project.spend_checkpoint !== null &&
        project.spend_checkpoint !== undefined
        ? String(project.spend_checkpoint)
        : ''
    )
    setMaxConcurrentRuns(
      project.max_concurrent_runs !== null &&
        project.max_concurrent_runs !== undefined
        ? String(project.max_concurrent_runs)
        : ''
    )
    setStackPreset(inferStackPresetFromConfig(project.sandbox_config))
    setSandboxImage(project.sandbox_config?.image || '')
    setRunnerImage(project.sandbox_config?.runner_image || '')
    setSandboxSetupCmd(project.sandbox_config?.setup_command || '')
    setSandboxRunCmd(project.sandbox_config?.run_command || '')
    setSandboxTestCmd(project.sandbox_config?.test_command || '')
    setSandboxGlobsInput(
      (project.sandbox_config?.artifact_globs || []).join(', ')
    )
    setBlockedPathsInput(
      (project.sandbox_config?.blocked_paths || []).join(', ')
    )
    setRequireTestsPass(Boolean(project.sandbox_config?.require_tests_pass))
    setEnableDependencyCache(
      project.sandbox_config?.enable_dependency_cache !== false
    )
    setEnableWarmWorkspace(
      Boolean(project.sandbox_config?.enable_warm_workspace)
    )
    setBatchExecuteTasks(
      project.sandbox_config?.batch_execute_tasks !== false
    )
    setStrictCliExecution(
      Boolean(project.sandbox_config?.strict_cli_execution)
    )
    setGitCloneDepth(
      project.sandbox_config?.git_clone_depth !== undefined &&
        project.sandbox_config?.git_clone_depth !== null
        ? String(project.sandbox_config.git_clone_depth)
        : '50'
    )
    setAutoRebaseSeedBranch(
      project.sandbox_config?.auto_rebase_seed_branch !== false
    )
    setStageSeedsByDefault(
      project.sandbox_config?.stage_seeds_by_default !== undefined &&
        project.sandbox_config?.stage_seeds_by_default !== null
        ? Boolean(project.sandbox_config.stage_seeds_by_default)
        : Boolean(orgSettings?.default_stage_seeds)
    )
    setDefaultWorkflowTrack(
      (project.sandbox_config?.default_workflow_track as
        | WorkflowTrack
        | undefined) || ''
    )
  }, [project, orgSettings])

  useEffect(() => {
    if (!initialSection) return
    const el = document.getElementById(`project-settings-${initialSection}`)
    if (el) {
      el.scrollIntoView({ behavior: 'smooth', block: 'start' })
    }
  }, [initialSection])

  const flashSaved = (msg: string) => {
    setSavedNotice(msg)
    window.setTimeout(() => setSavedNotice(null), 2500)
  }

  const invalidateProject = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: queryKeys.projects }),
      queryClient.invalidateQueries({
        queryKey: queryKeys.projectDetail(project.id),
      }),
      queryClient.invalidateQueries({ queryKey: queryKeys.activity }),
    ])
  }

  const handleSaveGeneral = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!canManage) return
    setIsSavingGeneral(true)
    setErrorMessage(null)
    try {
      const parsedTags = tagsInput
        .split(',')
        .map((tag) => tag.trim())
        .filter(Boolean)

      await api.projects.update(project.id, {
        name: name.trim(),
        slug: slug.trim().toLowerCase(),
        description: description.trim(),
        visibility,
        tags: parsedTags,
      })
      await invalidateProject()
      flashSaved('General project settings saved.')
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : 'Failed to save general settings.'
      )
    } finally {
      setIsSavingGeneral(false)
    }
  }

  const handleSaveBudgetOverrides = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!canManage) return
    setIsSavingBudget(true)
    setErrorMessage(null)
    try {
      const mb =
        monthlyBudget.trim() === '' ? null : parseFloat(monthlyBudget.trim())
      const sbc =
        seedBudgetCap.trim() === '' ? null : parseFloat(seedBudgetCap.trim())
      const sc =
        spendCheckpoint.trim() === ''
          ? null
          : parseFloat(spendCheckpoint.trim())
      const mcr =
        maxConcurrentRuns.trim() === ''
          ? null
          : parseInt(maxConcurrentRuns.trim(), 10)

      await api.projects.update(project.id, {
        monthly_budget: mb,
        seed_budget_cap: sbc,
        spend_checkpoint: sc,
        max_concurrent_runs: mcr,
      })
      await invalidateProject()
      flashSaved('Spend and concurrency overrides saved.')
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : 'Failed to save spend overrides.'
      )
    } finally {
      setIsSavingBudget(false)
    }
  }

  const handleSaveSandboxConfig = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!canManage) return
    setIsSavingSandbox(true)
    setErrorMessage(null)
    try {
      const parsedDepth = parseInt(gitCloneDepth.trim(), 10)
      const parsedIdleMinutes = parseInt(sessionIdleMinutes.trim(), 10)
      const nextCfg: Record<string, unknown> = {
        ...project.sandbox_config,
        require_tests_pass: requireTestsPass,
        enable_dependency_cache: enableDependencyCache,
        enable_warm_workspace: enableWarmWorkspace,
        batch_execute_tasks: batchExecuteTasks,
        strict_cli_execution: strictCliExecution,
        git_clone_depth: Number.isFinite(parsedDepth) && parsedDepth >= 0 ? parsedDepth : 50,
        session_idle_minutes: autoSleepSessions
          ? Number.isFinite(parsedIdleMinutes) && parsedIdleMinutes >= 1
            ? Math.min(1440, parsedIdleMinutes)
            : 30
          : 0,
        auto_rebase_seed_branch: autoRebaseSeedBranch,
        stage_seeds_by_default: stageSeedsByDefault,
        blocked_paths: parsedBlockedPaths,
      }
      if (defaultWorkflowTrack) {
        nextCfg.default_workflow_track = defaultWorkflowTrack
      } else {
        delete nextCfg.default_workflow_track
      }
      if (stackPreset && stackPreset !== 'auto') {
        nextCfg.stack_preset = stackPreset
      } else {
        nextCfg.stack_preset = 'auto'
      }
      if (sandboxImage.trim()) nextCfg.image = sandboxImage.trim()
      else delete nextCfg.image
      if (isOrgAdmin) {
        nextCfg.runner_image = runnerImage.trim()
      } else {
        delete nextCfg.runner_image
      }
      if (sandboxSetupCmd.trim()) nextCfg.setup_command = sandboxSetupCmd.trim()
      else delete nextCfg.setup_command
      if (sandboxRunCmd.trim()) nextCfg.run_command = sandboxRunCmd.trim()
      else delete nextCfg.run_command
      if (sandboxTestCmd.trim()) nextCfg.test_command = sandboxTestCmd.trim()
      else delete nextCfg.test_command
      if (parsedSandboxGlobs.length > 0) {
        nextCfg.artifact_globs = parsedSandboxGlobs
      } else {
        delete nextCfg.artifact_globs
      }

      await api.projects.update(project.id, {
        sandbox_config: nextCfg,
      })
      await Promise.all([
        invalidateProject(),
        queryClient.invalidateQueries({
          queryKey: ['projects', project.id, 'sandboxConfig'],
        }),
      ])
      flashSaved('Sandbox & test commands saved.')
    } catch (err) {
      setErrorMessage(
        err instanceof Error
          ? err.message
          : 'Failed to save sandbox configuration.'
      )
    } finally {
      setIsSavingSandbox(false)
    }
  }

  const handleToggleBackendsRestricted = async (restricted: boolean) => {
    if (!canManage || restricted === project.backends_restricted) return
    setErrorMessage(null)
    try {
      await api.projects.update(project.id, {
        backends_restricted: restricted,
      })
      await invalidateProject()
    } catch (err) {
      setErrorMessage(
        err instanceof Error
          ? err.message
          : 'Failed to update backend access boundary.'
      )
    }
  }

  const handleToggleAllowedBackend = async (
    backendId: string,
    isAllowed: boolean
  ) => {
    if (!canManage) return
    setErrorMessage(null)
    try {
      if (isAllowed) {
        await api.projects.disallowBackend(project.id, backendId)
      } else {
        await api.projects.allowBackend(project.id, backendId)
      }
      await invalidateProject()
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : 'Failed to update backend access.'
      )
    }
  }

  const handleArchiveOrRestore = async () => {
    if (!canManage) return
    setErrorMessage(null)
    try {
      if (project.archived_at) {
        await api.projects.restore(project.id)
      } else {
        await api.projects.archive(project.id)
      }
      await invalidateProject()
      setConfirmArchiveOpen(false)
    } catch (err) {
      setErrorMessage(
        err instanceof Error
          ? err.message
          : 'Failed to change project archive state.'
      )
    }
  }

  const orgMonthlyDefault = orgSettings?.default_monthly_budget || '500.00'
  const orgSeedCapDefault = orgSettings?.default_seed_budget_cap || '25.00'
  const orgCheckpointDefault = orgSettings?.default_spend_checkpoint || '10.00'
  const orgConcurrencyDefault = orgSettings?.default_project_concurrency ?? 2

  return (
    <div className="flex flex-col gap-6">
      {errorMessage && (
        <div className="p-3.5 rounded-xl bg-rose-500/10 border border-rose-500/30 text-xs text-rose-600 dark:text-rose-400 font-medium flex items-center gap-2">
          <AlertCircle size={15} className="shrink-0" />
          <span>{errorMessage}</span>
        </div>
      )}

      {savedNotice && (
        <div className="p-3.5 rounded-xl bg-emerald-500/10 border border-emerald-500/30 text-xs text-emerald-700 dark:text-emerald-300 font-semibold flex items-center gap-2">
          <Check size={15} className="shrink-0" />
          <span>{savedNotice}</span>
        </div>
      )}

      {/* 1. General & Metadata */}
      <form
        id="project-settings-general"
        onSubmit={handleSaveGeneral}
        className="bg-white/88 dark:bg-zinc-900/88 backdrop-blur-xl border border-zinc-200/80 dark:border-zinc-700/80 rounded-2xl shadow-xs overflow-hidden"
      >
        <div className="px-6 py-4 border-b border-zinc-200 dark:border-zinc-700/80 flex items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="w-8 h-8 rounded-xl bg-teal-500/10 border border-teal-500/20 text-teal-600 dark:text-teal-400 flex items-center justify-center shrink-0">
              <Sliders size={16} />
            </div>
            <div>
              <h3 className="font-heading text-sm sm:text-base font-bold text-zinc-900 dark:text-zinc-100">
                {t('details.project.generalTitle')}
              </h3>
              <p className="text-xs text-zinc-500 dark:text-zinc-400">
                Project identity, URL slug, visibility, and organizational tags
              </p>
            </div>
          </div>
          {canManage && (
            <Button
              type="submit"
              variant="primary"
              size="sm"
              isDisabled={isSavingGeneral || !isGeneralDirty || !name.trim()}
              className="rounded-xl font-semibold cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed"
            >
              {isSavingGeneral ? 'Saving...' : t('common.save')}
            </Button>
          )}
        </div>

        <div className="p-6 flex flex-col gap-5">
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
            <div className="flex flex-col gap-1.5">
              <label className="text-xs font-bold uppercase tracking-wider text-zinc-500 dark:text-zinc-400">
                {t('modals.project.nameLabel')}
              </label>
              <input
                type="text"
                value={name}
                disabled={!canManage}
                onChange={(e) => setName(e.target.value)}
                className="w-full px-3.5 py-2 text-sm rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 disabled:opacity-60"
              />
            </div>

            <div className="flex flex-col gap-1.5">
              <label className="text-xs font-bold uppercase tracking-wider text-zinc-500 dark:text-zinc-400">
                {t('modals.project.slugLabel')}
              </label>
              <input
                type="text"
                value={slug}
                disabled={!canManage}
                onChange={(e) =>
                  setSlug(
                    e.target.value
                      .toLowerCase()
                      .replace(/[^a-z0-9-]/g, '-')
                      .slice(0, 63)
                  )
                }
                className="w-full px-3.5 py-2 text-sm font-mono rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 disabled:opacity-60"
              />
            </div>

            <div className="flex flex-col gap-1.5">
              <label className="text-xs font-bold uppercase tracking-wider text-zinc-500 dark:text-zinc-400">
                {t('modals.project.visibilityLabel')}
              </label>
              <SegmentedControl<ProjectVisibility>
                ariaLabel={t('modals.project.visibilityLabel')}
                selectedId={visibility}
                onSelect={(val: ProjectVisibility) =>
                  canManage && setVisibility(val)
                }
                disabled={!canManage}
                className="w-full grid grid-cols-2"
                items={[
                  {
                    id: 'private',
                    label: t('modals.project.visibilityOptions.private'),
                    icon: <Lock size={13} />,
                  },
                  {
                    id: 'public',
                    label: t('modals.project.visibilityOptions.public'),
                    icon: <Globe size={13} />,
                  },
                ]}
              />
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div className="flex flex-col gap-1.5">
              <label className="text-xs font-bold uppercase tracking-wider text-zinc-500 dark:text-zinc-400">
                {t('modals.project.descLabel')}
              </label>
              <textarea
                rows={2}
                value={description}
                disabled={!canManage}
                onChange={(e) => setDescription(e.target.value)}
                placeholder={t('modals.project.descPlaceholder')}
                className="w-full px-3.5 py-2 text-xs rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 resize-y disabled:opacity-60"
              />
            </div>

            <div className="flex flex-col gap-1.5">
              <label className="text-xs font-bold uppercase tracking-wider text-zinc-500 dark:text-zinc-400">
                {t('modals.project.tagsLabel')}
              </label>
              <input
                type="text"
                value={tagsInput}
                disabled={!canManage}
                onChange={(e) => setTagsInput(e.target.value)}
                placeholder={t('modals.project.tagsPlaceholder')}
                className="w-full px-3.5 py-2 text-xs font-mono rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 disabled:opacity-60"
              />
            </div>
          </div>
        </div>
      </form>

      {/* 2. Target Git Repositories */}
      <ProjectRepositoriesCard
        project={project}
        repos={repos}
        canManage={canManage}
      />

      {/* 3. Sandbox & Test Commands */}
      <form
        id="project-settings-sandbox"
        onSubmit={handleSaveSandboxConfig}
        className="bg-white/88 dark:bg-zinc-900/88 backdrop-blur-xl border border-zinc-200/80 dark:border-zinc-700/80 rounded-2xl shadow-xs overflow-hidden"
      >
        <div className="px-6 py-4 border-b border-zinc-200 dark:border-zinc-700/80 flex items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="w-8 h-8 rounded-xl bg-teal-500/10 border border-teal-500/20 text-teal-600 dark:text-teal-400 flex items-center justify-center shrink-0">
              <Terminal size={16} />
            </div>
            <div>
              <h3 className="font-heading text-sm sm:text-base font-bold text-zinc-900 dark:text-zinc-100 flex items-center gap-2 flex-wrap">
                <span>Sandbox &amp; Test Commands</span>
                {resolvedSandboxCfg && (
                  <span
                    data-testid="sandbox-detected-badge"
                    className="px-2 py-0.5 rounded-full text-xs font-semibold bg-teal-500/10 text-teal-700 dark:text-teal-300 border border-teal-500/25 font-sans"
                  >
                    {resolvedSandboxCfg.source === 'project_settings'
                      ? `Preset: ${resolvedSandboxCfg.detected_label || selectedPresetDef.shortLabel}`
                      : resolvedSandboxCfg.source === 'run_json'
                        ? `From .gitseed/run.json (${resolvedSandboxCfg.image})`
                        : resolvedSandboxCfg.source === 'auto_detected'
                          ? `Detected: ${resolvedSandboxCfg.detected_label || resolvedSandboxCfg.image}`
                          : `Default: ${resolvedSandboxCfg.detected_label || resolvedSandboxCfg.image}`}
                  </span>
                )}
              </h3>
              <p className="text-xs text-zinc-500 dark:text-zinc-400">
                Choose a curated stack preset or override container images and verification commands. <code className="font-mono text-xs">.gitseed/run.json</code> in the repo is used automatically when fields are left on Auto-detect.
              </p>
            </div>
          </div>
          {canManage && (
            <div className="flex items-center gap-2 shrink-0">
              {(stackPreset !== 'auto' ||
                sandboxImage ||
                sandboxSetupCmd ||
                sandboxRunCmd ||
                sandboxTestCmd ||
                sandboxGlobsInput) && (
                  <button
                    type="button"
                    onClick={() => {
                      setStackPreset('auto')
                      setSandboxImage('')
                      setSandboxSetupCmd('')
                      setSandboxRunCmd('')
                      setSandboxTestCmd('')
                      setSandboxGlobsInput('')
                    }}
                    className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-xs font-semibold text-zinc-500 hover:text-teal-600 dark:hover:text-teal-400 cursor-pointer"
                  >
                    <RotateCcw size={12} />
                    <span>Reset to Auto</span>
                  </button>
                )}
              <Button
                type="submit"
                variant="primary"
                size="sm"
                isDisabled={isSavingSandbox || !isSandboxDirty}
                className="rounded-xl font-semibold cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed"
              >
                {isSavingSandbox ? 'Saving...' : t('common.save')}
              </Button>
            </div>
          )}
        </div>

        <div className="p-6 flex flex-col gap-4">
          {/* Curated Stack Preset Selector */}
          <div className="p-4 rounded-xl bg-zinc-50/80 dark:bg-zinc-800/40 border border-zinc-200/80 dark:border-zinc-700/70 flex flex-col gap-3">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4 items-start">
              <div className="flex flex-col gap-1.5">
                <label
                  htmlFor="project-settings-stack-preset"
                  className="text-xs font-bold uppercase tracking-wider text-zinc-500 dark:text-zinc-400 flex items-center gap-1.5"
                >
                  <Layers size={12} className="text-teal-600 dark:text-teal-400" />
                  <span>Environment Preset</span>
                </label>
                <select
                  id="project-settings-stack-preset"
                  data-testid="project-settings-stack-preset"
                  value={stackPreset}
                  disabled={!canManage}
                  onChange={(e) => handleSelectStackPreset(e.target.value as StackPresetId)}
                  className="w-full px-3.5 py-2 text-xs font-semibold rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 disabled:opacity-60 cursor-pointer"
                >
                  {STACK_PRESETS.map((preset) => (
                    <option key={preset.id} value={preset.id}>
                      {preset.label}
                    </option>
                  ))}
                </select>
                <span className="text-xs text-zinc-500 dark:text-zinc-400">
                  {selectedPresetDef.description}
                </span>
              </div>

              <div className="flex flex-col gap-1.5">
                <label className="text-xs font-bold uppercase tracking-wider text-zinc-500 dark:text-zinc-400 flex items-center justify-between gap-2">
                  <span>Agent Runner Image (5-Stage SDLC &amp; @agent Chat)</span>
                  <span className="px-1.5 py-0.5 rounded text-[10px] font-semibold bg-zinc-200/70 dark:bg-zinc-800 text-zinc-600 dark:text-zinc-400">
                    Org Admin
                  </span>
                </label>
                <input
                  type="text"
                  data-testid="project-settings-runner-image"
                  value={runnerImage}
                  disabled={!canManage || !isOrgAdmin}
                  onChange={(e) => setRunnerImage(e.target.value)}
                  placeholder="Default: GitSeed runner image (must extend ghcr.io/gitseed-dev/runner)"
                  className="w-full px-3.5 py-2 text-xs font-mono rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 disabled:opacity-60"
                />
                <span className="text-xs text-zinc-500 dark:text-zinc-400">
                  Unlike the Sandbox Image below (used for interactive Terminals &amp; test jobs), the Agent Runner Image must include GitSeed&apos;s supervisor &amp; agent CLIs.
                </span>
              </div>
            </div>

            {(selectedPresetDef.callout || resolvedSandboxCfg?.environment_note) && (
              <div className="p-3 rounded-xl bg-amber-500/10 border border-amber-500/30 text-xs text-amber-800 dark:text-amber-300 leading-relaxed">
                {selectedPresetDef.callout || resolvedSandboxCfg?.environment_note}
              </div>
            )}

            {/* Reproducible Custom Runner Dockerfile Generator */}
            <div className="pt-1 border-t border-zinc-200/70 dark:border-zinc-700/60">
              <button
                type="button"
                data-testid="custom-runner-dockerfile-toggle"
                onClick={() => setShowDockerfileHelper((v) => !v)}
                className="inline-flex items-center gap-1.5 text-xs font-semibold text-teal-600 dark:text-teal-400 hover:underline cursor-pointer"
              >
                <FileCode2 size={13} />
                <span>Generate Reproducible Custom Runner Dockerfile</span>
                <ChevronDown
                  size={13}
                  className={`transition-transform ${showDockerfileHelper ? 'rotate-180' : ''}`}
                />
              </button>

              {showDockerfileHelper && (
                <div className="mt-3 p-3.5 rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700/80 flex flex-col gap-2.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-xs text-zinc-600 dark:text-zinc-300">
                      Build once with Docker so 5-stage agent runs, <code className="font-mono">@coder</code> sessions, and interactive terminals share the exact same reproducible toolchain:
                    </span>
                    <div className="flex items-center gap-2">
                      {canManage && isOrgAdmin && runnerImage.trim() !== generatedDockerfile.imageTag && (
                        <button
                          type="button"
                          onClick={() => setRunnerImage(generatedDockerfile.imageTag)}
                          className="px-2.5 py-1 rounded-lg text-xs font-semibold bg-teal-500/10 text-teal-700 dark:text-teal-300 border border-teal-500/25 hover:bg-teal-500/20 cursor-pointer"
                        >
                          Use {generatedDockerfile.imageTag}
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => {
                          navigator.clipboard?.writeText(generatedDockerfile.dockerfile)
                          setCopiedDockerfile(true)
                          window.setTimeout(() => setCopiedDockerfile(false), 2000)
                        }}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-semibold bg-zinc-100 dark:bg-zinc-800 text-zinc-700 dark:text-zinc-200 border border-zinc-200 dark:border-zinc-700 hover:border-teal-500/40 cursor-pointer"
                      >
                        {copiedDockerfile ? <Check size={12} /> : <Copy size={12} />}
                        <span>{copiedDockerfile ? 'Copied' : 'Copy Dockerfile'}</span>
                      </button>
                    </div>
                  </div>
                  <pre className="p-3 rounded-lg bg-zinc-950 text-zinc-100 text-xs font-mono overflow-x-auto leading-relaxed">
                    {generatedDockerfile.dockerfile}
                  </pre>
                  <div className="text-xs text-zinc-500 dark:text-zinc-400 font-mono">
                    Build: <code className="text-zinc-800 dark:text-zinc-200">{generatedDockerfile.buildCommand}</code>
                  </div>
                </div>
              )}
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div className="flex flex-col gap-1.5">
              <label className="text-xs font-bold uppercase tracking-wider text-zinc-500 dark:text-zinc-400 flex items-center gap-1.5">
                <Play size={12} className="text-teal-600 dark:text-teal-400" />
                <span>Default Run Command</span>
              </label>
              <input
                type="text"
                value={sandboxRunCmd}
                disabled={!canManage}
                onChange={(e) => setSandboxRunCmd(e.target.value)}
                placeholder="e.g. python main.py, npm run build, ./gradlew assembleDebug"
                className="w-full px-3.5 py-2 text-xs font-mono rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 disabled:opacity-60"
              />
            </div>

            <div className="flex flex-col gap-1.5">
              <label className="text-xs font-bold uppercase tracking-wider text-zinc-500 dark:text-zinc-400 flex items-center gap-1.5">
                <FlaskConical
                  size={12}
                  className="text-teal-600 dark:text-teal-400"
                />
                <span>Default Test Command (Used by Run Tab &amp; @reviewer)</span>
              </label>
              <input
                type="text"
                value={sandboxTestCmd}
                disabled={!canManage}
                onChange={(e) => setSandboxTestCmd(e.target.value)}
                placeholder="e.g. pytest -v, npm test, ./gradlew test"
                className="w-full px-3.5 py-2 text-xs font-mono rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 disabled:opacity-60"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            <div className="flex flex-col gap-1.5">
              <label className="text-xs font-bold uppercase tracking-wider text-zinc-500 dark:text-zinc-400">
                Sandbox &amp; Test Container Image
              </label>
              <input
                type="text"
                list="project-settings-sandbox-images"
                value={sandboxImage}
                disabled={!canManage}
                onChange={(e) => setSandboxImage(e.target.value)}
                placeholder="e.g. python:3.12-slim, maven:3.9-eclipse-temurin-21"
                className="w-full px-3.5 py-2 text-xs font-mono rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 disabled:opacity-60"
              />
              <datalist id="project-settings-sandbox-images">
                <option value="python:3.12-slim">Python 3.12</option>
                <option value="node:22-bookworm-slim">Node.js 22</option>
                <option value="maven:3.9-eclipse-temurin-21">Java 21 / Maven 3.9</option>
                <option value="eclipse-temurin:21-jdk">JDK 21 / Gradle</option>
                <option value="mcr.microsoft.com/dotnet/sdk:9.0">.NET 9 SDK</option>
                <option value="golang:1.23-alpine">Go 1.23</option>
                <option value="rust:1.82-slim">Rust 1.82</option>
                <option value="swift:6.0-jammy">Swift 6.0</option>
              </datalist>
            </div>

            <div className="flex flex-col gap-1.5">
              <label className="text-xs font-bold uppercase tracking-wider text-zinc-500 dark:text-zinc-400">
                Setup Command (Optional)
              </label>
              <input
                type="text"
                value={sandboxSetupCmd}
                disabled={!canManage}
                onChange={(e) => setSandboxSetupCmd(e.target.value)}
                placeholder="e.g. pip install -q -r requirements.txt"
                className="w-full px-3.5 py-2 text-xs font-mono rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 disabled:opacity-60"
              />
            </div>

            <div className="flex flex-col gap-1.5">
              <label className="text-xs font-bold uppercase tracking-wider text-zinc-500 dark:text-zinc-400">
                Artifact Globs (Comma-Separated)
              </label>
              <input
                type="text"
                value={sandboxGlobsInput}
                disabled={!canManage}
                onChange={(e) => setSandboxGlobsInput(e.target.value)}
                placeholder="e.g. **/*.apk, dist/*, *.whl"
                className="w-full px-3.5 py-2 text-xs font-mono rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 disabled:opacity-60"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-4 pt-2 border-t border-zinc-200/70 dark:border-zinc-800">
            <label className="flex items-start gap-2.5 p-3 rounded-xl bg-zinc-50/80 dark:bg-zinc-800/40 border border-zinc-200/80 dark:border-zinc-700/70 cursor-pointer">
              <input
                type="checkbox"
                checked={requireTestsPass}
                disabled={!canManage}
                onChange={(e) => setRequireTestsPass(e.target.checked)}
                className="mt-0.5 h-4 w-4 rounded accent-teal-600 cursor-pointer"
              />
              <div className="flex flex-col">
                <span className="text-xs font-bold text-zinc-900 dark:text-zinc-100">
                  Deterministic Supervisor Test Gate
                </span>
                <span className="text-xs text-zinc-500 dark:text-zinc-400">
                  Enforce passing <code className="font-mono">test_command</code> in container supervisor before Execute &amp; Review succeed
                </span>
              </div>
            </label>

            <label className="flex items-start gap-2.5 p-3 rounded-xl bg-zinc-50/80 dark:bg-zinc-800/40 border border-zinc-200/80 dark:border-zinc-700/70 cursor-pointer">
              <input
                type="checkbox"
                checked={enableDependencyCache}
                disabled={!canManage}
                onChange={(e) => setEnableDependencyCache(e.target.checked)}
                className="mt-0.5 h-4 w-4 rounded accent-teal-600 cursor-pointer"
              />
              <div className="flex flex-col">
                <span className="text-xs font-bold text-zinc-900 dark:text-zinc-100">
                  Warm Dependency Cache Volume
                </span>
                <span className="text-xs text-zinc-500 dark:text-zinc-400">
                  Mount per-project package cache (<code className="font-mono">uv</code>, <code className="font-mono">pip</code>, <code className="font-mono">npm</code>, <code className="font-mono">pnpm</code>, <code className="font-mono">go</code>) across runs
                </span>
              </div>
            </label>

            <div className="flex flex-col gap-1.5">
              <label className="text-xs font-bold uppercase tracking-wider text-zinc-500 dark:text-zinc-400">
                Protected / Blocked File Paths
              </label>
              <input
                type="text"
                value={blockedPathsInput}
                disabled={!canManage}
                onChange={(e) => setBlockedPathsInput(e.target.value)}
                placeholder="e.g. .github/workflows/*, *.env*, infra/**"
                className="w-full px-3.5 py-2 text-xs font-mono rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 disabled:opacity-60"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-4 gap-4 pt-2 border-t border-zinc-200/70 dark:border-zinc-800">
            <label className="flex items-start gap-2.5 p-3 rounded-xl bg-zinc-50/80 dark:bg-zinc-800/40 border border-zinc-200/80 dark:border-zinc-700/70 cursor-pointer">
              <input
                type="checkbox"
                checked={batchExecuteTasks}
                disabled={!canManage}
                onChange={(e) => setBatchExecuteTasks(e.target.checked)}
                className="mt-0.5 h-4 w-4 rounded accent-teal-600 cursor-pointer"
              />
              <div className="flex flex-col">
                <span className="text-xs font-bold text-zinc-900 dark:text-zinc-100">
                  Batch Sequential Tasks
                </span>
                <span className="text-xs text-zinc-500 dark:text-zinc-400">
                  Execute sequential pending tasks inside the same warm container &amp; agent session (<code className="font-mono">--continue</code>)
                </span>
              </div>
            </label>

            <label className="flex items-start gap-2.5 p-3 rounded-xl bg-zinc-50/80 dark:bg-zinc-800/40 border border-zinc-200/80 dark:border-zinc-700/70 cursor-pointer">
              <input
                type="checkbox"
                checked={enableWarmWorkspace}
                disabled={!canManage}
                onChange={(e) => setEnableWarmWorkspace(e.target.checked)}
                className="mt-0.5 h-4 w-4 rounded accent-teal-600 cursor-pointer"
              />
              <div className="flex flex-col">
                <span className="text-xs font-bold text-zinc-900 dark:text-zinc-100">
                  Warm Seed Workspace Volume
                </span>
                <span className="text-xs text-zinc-500 dark:text-zinc-400">
                  Reuse <code className="font-mono">/workspace</code> per seed with incremental <code className="font-mono">git fetch</code> instead of cold cloning
                </span>
              </div>
            </label>

            <label className="flex items-start gap-2.5 p-3 rounded-xl bg-zinc-50/80 dark:bg-zinc-800/40 border border-zinc-200/80 dark:border-zinc-700/70 cursor-pointer">
              <input
                type="checkbox"
                checked={strictCliExecution}
                disabled={!canManage}
                onChange={(e) => setStrictCliExecution(e.target.checked)}
                className="mt-0.5 h-4 w-4 rounded accent-teal-600 cursor-pointer"
              />
              <div className="flex flex-col">
                <span className="text-xs font-bold text-zinc-900 dark:text-zinc-100">
                  Strict CLI Execution Mode
                </span>
                <span className="text-xs text-zinc-500 dark:text-zinc-400">
                  Disable single-shot gateway synthesis fallback so CLI errors fail fast
                </span>
              </div>
            </label>

            <label className="flex items-start gap-2.5 p-3 rounded-xl bg-zinc-50/80 dark:bg-zinc-800/40 border border-zinc-200/80 dark:border-zinc-700/70 cursor-pointer">
              <input
                type="checkbox"
                checked={stageSeedsByDefault}
                disabled={!canManage}
                onChange={(e) => setStageSeedsByDefault(e.target.checked)}
                className="mt-0.5 h-4 w-4 rounded accent-teal-600 cursor-pointer"
              />
              <div className="flex flex-col">
                <span className="text-xs font-bold text-zinc-900 dark:text-zinc-100">
                  Stage New Seeds by Default
                </span>
                <span className="text-xs text-zinc-500 dark:text-zinc-400">
                  Create new seeds in Staged status so a human must click Start Work to initiate execution
                </span>
              </div>
            </label>

            <div className="flex flex-col gap-1.5">
              <label className="text-xs font-bold uppercase tracking-wider text-zinc-500 dark:text-zinc-400">
                Default Workflow Track
              </label>
              <select
                value={defaultWorkflowTrack}
                disabled={!canManage}
                onChange={(e) =>
                  setDefaultWorkflowTrack(e.target.value as WorkflowTrack | '')
                }
                className="w-full px-3.5 py-2 text-xs font-medium rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 disabled:opacity-60 cursor-pointer"
              >
                <option value="">
                  Inherit Org Default ({orgSettings?.default_workflow_track || 'streamlined'})
                </option>
                <option value="streamlined">
                  Streamlined (2 human stops: Spec &amp; Plan + Merge)
                </option>
                <option value="full">Full SDLC (All configured gates)</option>
                <option value="fast_track">
                  Fast-Track (Jump straight to Execute)
                </option>
              </select>
            </div>

            <div className="flex flex-col gap-1.5">
              <label className="text-xs font-bold uppercase tracking-wider text-zinc-500 dark:text-zinc-400">
                Git Clone Depth (0 = Full)
              </label>
              <input
                type="number"
                min={0}
                max={10000}
                value={gitCloneDepth}
                disabled={!canManage}
                onChange={(e) => setGitCloneDepth(e.target.value)}
                placeholder="50 (or 0 for full history)"
                className="w-full px-3.5 py-2 text-xs font-mono rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 disabled:opacity-60"
              />
            </div>

            <div className="flex flex-col gap-2 p-3 rounded-xl bg-zinc-50/80 dark:bg-zinc-800/40 border border-zinc-200/80 dark:border-zinc-700/70">
              <label className="flex items-start gap-2.5 cursor-pointer">
                <input
                  type="checkbox"
                  data-testid="project-settings-auto-sleep-toggle"
                  checked={autoSleepSessions}
                  disabled={!canManage}
                  onChange={(e) => setAutoSleepSessions(e.target.checked)}
                  className="mt-0.5 h-4 w-4 rounded accent-teal-600 cursor-pointer"
                />
                <div className="flex flex-col">
                  <span className="text-xs font-bold text-zinc-900 dark:text-zinc-100">
                    Auto-Sleep Idle Sessions
                  </span>
                  <span className="text-xs text-zinc-500 dark:text-zinc-400">
                    Sleep idle Coding Agent &amp; Terminal containers (workspace files are preserved and resumable). Uncheck for no idle limit.
                  </span>
                </div>
              </label>
              {autoSleepSessions && (
                <div className="flex items-center gap-2 pl-6">
                  <label className="text-xs font-medium text-zinc-600 dark:text-zinc-300">
                    Sleep after
                  </label>
                  <input
                    type="number"
                    data-testid="project-settings-session-idle-minutes"
                    min={1}
                    max={1440}
                    value={sessionIdleMinutes}
                    disabled={!canManage}
                    onChange={(e) => setSessionIdleMinutes(e.target.value)}
                    className="w-20 px-2.5 py-1 text-xs font-mono rounded-lg bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700 text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 disabled:opacity-60"
                  />
                  <span className="text-xs text-zinc-500 dark:text-zinc-400">
                    min idle
                  </span>
                </div>
              )}
            </div>
          </div>
        </div>
      </form>

      {/* 4. Git Webhooks & PR Automation */}
      <ProjectWebhooksCard project={project} canManage={canManage} />

      {/* 3. Spend & Concurrency Overrides */}
      <form
        id="project-settings-budget"
        onSubmit={handleSaveBudgetOverrides}
        className="bg-white/88 dark:bg-zinc-900/88 backdrop-blur-xl border border-zinc-200/80 dark:border-zinc-700/80 rounded-2xl shadow-xs overflow-hidden"
      >
        <div className="px-6 py-4 border-b border-zinc-200 dark:border-zinc-700/80 flex items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="w-8 h-8 rounded-xl bg-teal-500/10 border border-teal-500/20 text-teal-600 dark:text-teal-400 flex items-center justify-center shrink-0">
              <DollarSign size={16} />
            </div>
            <div>
              <div className="flex items-center gap-2 flex-wrap">
                <h3 className="font-heading text-sm sm:text-base font-bold text-zinc-900 dark:text-zinc-100">
                  Spend & Concurrency Overrides
                </h3>
                {project.enforcement && (
                  <span
                    title={
                      project.enforcement_detail ||
                      (project.enforcement === 'unpriced'
                        ? 'Custom or unpriced model without a known pricing catalog entry'
                        : project.enforcement === 'estimated'
                          ? 'Estimated from CLI token reports in Personal Mode'
                          : 'Enforced in real time via LiteLLM per-run virtual key max_budget')
                    }
                    className={`px-2 py-0.5 rounded-full text-xs font-semibold uppercase tracking-wide border ${project.enforcement === 'unpriced'
                        ? 'bg-zinc-500/15 text-zinc-700 dark:text-zinc-300 border-zinc-400/30'
                        : project.enforcement === 'estimated'
                          ? 'bg-amber-500/15 text-amber-800 dark:text-amber-300 border-amber-500/30'
                          : 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border-emerald-500/30'
                      }`}
                  >
                    {project.enforcement === 'unpriced'
                      ? 'Unpriced'
                      : project.enforcement === 'estimated'
                        ? 'Estimated'
                        : 'Enforced'}
                  </span>
                )}
              </div>
              <p className="text-xs text-zinc-500 dark:text-zinc-400">
                Leave blank to inherit organization-wide defaults configured in Settings
              </p>
            </div>
          </div>
          {canManage && (
            <Button
              type="submit"
              variant="primary"
              size="sm"
              isDisabled={isSavingBudget || !isBudgetDirty}
              className="rounded-xl font-semibold cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed"
            >
              {isSavingBudget ? 'Saving...' : t('common.save')}
            </Button>
          )}
        </div>

        <div className="divide-y divide-zinc-200 dark:divide-zinc-700/80">
          {/* Monthly Budget */}
          <div className="px-6 py-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div>
              <div className="flex items-center gap-2">
                <span className="text-xs font-bold text-zinc-900 dark:text-zinc-100">
                  Monthly Project Budget ($ USD)
                </span>
                {monthlyBudget.trim() !== '' ? (
                  <span className="px-1.5 py-0.5 rounded text-xs font-semibold bg-teal-500/10 text-teal-600 dark:text-teal-400 border border-teal-500/25">
                    Overridden
                  </span>
                ) : (
                  <span className="px-1.5 py-0.5 rounded text-xs font-medium bg-zinc-100 dark:bg-zinc-800 text-zinc-500 dark:text-zinc-400 border border-zinc-200 dark:border-zinc-700/80">
                    Org default: ${parseFloat(orgMonthlyDefault).toFixed(0)}/mo
                  </span>
                )}
              </div>
              <p className="text-xs text-zinc-500 dark:text-zinc-400 mt-0.5">
                Monthly metered API spend cap across all seeds in this project (Personal Mode CLI subscription estimates are excluded by default)
              </p>
            </div>
            <div className="flex items-center gap-2 shrink-0">
              {monthlyBudget.trim() !== '' && canManage && (
                <button
                  type="button"
                  onClick={() => setMonthlyBudget('')}
                  className="inline-flex items-center gap-1 text-xs font-semibold text-zinc-400 hover:text-teal-600 dark:hover:text-teal-400 cursor-pointer"
                >
                  <RotateCcw size={12} />
                  <span>Reset</span>
                </button>
              )}
              <div className="relative flex items-center">
                <span className="absolute left-3 text-xs font-mono text-zinc-400 pointer-events-none">
                  $
                </span>
                <input
                  type="number"
                  min="0"
                  step="1"
                  disabled={!canManage}
                  value={monthlyBudget}
                  onChange={(e) => setMonthlyBudget(e.target.value)}
                  placeholder={parseFloat(orgMonthlyDefault).toFixed(0)}
                  className="w-28 pl-6 pr-3 py-1.5 text-xs font-mono rounded-xl bg-zinc-50 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:border-teal-500"
                />
              </div>
            </div>
          </div>

          {/* Per-Seed Budget Cap */}
          <div className="px-6 py-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div>
              <div className="flex items-center gap-2">
                <span className="text-xs font-bold text-zinc-900 dark:text-zinc-100">
                  Per-Seed Budget Cap ($ USD)
                </span>
                {seedBudgetCap.trim() !== '' ? (
                  <span className="px-1.5 py-0.5 rounded text-xs font-semibold bg-teal-500/10 text-teal-600 dark:text-teal-400 border border-teal-500/25">
                    Overridden
                  </span>
                ) : (
                  <span className="px-1.5 py-0.5 rounded text-xs font-medium bg-zinc-100 dark:bg-zinc-800 text-zinc-500 dark:text-zinc-400 border border-zinc-200 dark:border-zinc-700/80">
                    Org default: ${parseFloat(orgSeedCapDefault).toFixed(2)}
                  </span>
                )}
              </div>
              <p className="text-xs text-zinc-500 dark:text-zinc-400 mt-0.5">
                Hard circuit breaker ceiling for each individual seed unless raised
              </p>
            </div>
            <div className="flex items-center gap-2 shrink-0">
              {seedBudgetCap.trim() !== '' && canManage && (
                <button
                  type="button"
                  onClick={() => setSeedBudgetCap('')}
                  className="inline-flex items-center gap-1 text-xs font-semibold text-zinc-400 hover:text-teal-600 dark:hover:text-teal-400 cursor-pointer"
                >
                  <RotateCcw size={12} />
                  <span>Reset</span>
                </button>
              )}
              <div className="relative flex items-center">
                <span className="absolute left-3 text-xs font-mono text-zinc-400 pointer-events-none">
                  $
                </span>
                <input
                  type="number"
                  min="0.01"
                  step="0.5"
                  disabled={!canManage}
                  value={seedBudgetCap}
                  onChange={(e) => setSeedBudgetCap(e.target.value)}
                  placeholder={parseFloat(orgSeedCapDefault).toFixed(0)}
                  className="w-28 pl-6 pr-3 py-1.5 text-xs font-mono rounded-xl bg-zinc-50 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:border-teal-500"
                />
              </div>
            </div>
          </div>

          {/* Spend Checkpoint */}
          <div className="px-6 py-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div>
              <div className="flex items-center gap-2">
                <span className="text-xs font-bold text-zinc-900 dark:text-zinc-100">
                  Spend Checkpoint ($ USD)
                </span>
                {spendCheckpoint.trim() !== '' ? (
                  <span className="px-1.5 py-0.5 rounded text-xs font-semibold bg-teal-500/10 text-teal-600 dark:text-teal-400 border border-teal-500/25">
                    Overridden
                  </span>
                ) : (
                  <span className="px-1.5 py-0.5 rounded text-xs font-medium bg-zinc-100 dark:bg-zinc-800 text-zinc-500 dark:text-zinc-400 border border-zinc-200 dark:border-zinc-700/80">
                    Org default: ${parseFloat(orgCheckpointDefault).toFixed(2)}
                  </span>
                )}
              </div>
              <p className="text-xs text-zinc-500 dark:text-zinc-400 mt-0.5">
                Pauses autonomous execution for operator confirmation at each increment
              </p>
            </div>
            <div className="flex items-center gap-2 shrink-0">
              {spendCheckpoint.trim() !== '' && canManage && (
                <button
                  type="button"
                  onClick={() => setSpendCheckpoint('')}
                  className="inline-flex items-center gap-1 text-xs font-semibold text-zinc-400 hover:text-teal-600 dark:hover:text-teal-400 cursor-pointer"
                >
                  <RotateCcw size={12} />
                  <span>Reset</span>
                </button>
              )}
              <div className="relative flex items-center">
                <span className="absolute left-3 text-xs font-mono text-zinc-400 pointer-events-none">
                  $
                </span>
                <input
                  type="number"
                  min="0.01"
                  step="0.5"
                  disabled={!canManage}
                  value={spendCheckpoint}
                  onChange={(e) => setSpendCheckpoint(e.target.value)}
                  placeholder={parseFloat(orgCheckpointDefault).toFixed(0)}
                  className="w-28 pl-6 pr-3 py-1.5 text-xs font-mono rounded-xl bg-zinc-50 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:border-teal-500"
                />
              </div>
            </div>
          </div>

          {/* Max Concurrent Runs */}
          <div className="px-6 py-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div>
              <div className="flex items-center gap-2">
                <span className="text-xs font-bold text-zinc-900 dark:text-zinc-100">
                  Max Concurrent Runs
                </span>
                {maxConcurrentRuns.trim() !== '' ? (
                  <span className="px-1.5 py-0.5 rounded text-xs font-semibold bg-teal-500/10 text-teal-600 dark:text-teal-400 border border-teal-500/25">
                    Overridden
                  </span>
                ) : (
                  <span className="px-1.5 py-0.5 rounded text-xs font-medium bg-zinc-100 dark:bg-zinc-800 text-zinc-500 dark:text-zinc-400 border border-zinc-200 dark:border-zinc-700/80">
                    Org default: {orgConcurrencyDefault} slots
                  </span>
                )}
              </div>
              <p className="text-xs text-zinc-500 dark:text-zinc-400 mt-0.5">
                Maximum parallel container runners active simultaneously for this project
              </p>
            </div>
            <div className="flex items-center gap-2 shrink-0">
              {maxConcurrentRuns.trim() !== '' && canManage && (
                <button
                  type="button"
                  onClick={() => setMaxConcurrentRuns('')}
                  className="inline-flex items-center gap-1 text-xs font-semibold text-zinc-400 hover:text-teal-600 dark:hover:text-teal-400 cursor-pointer"
                >
                  <RotateCcw size={12} />
                  <span>Reset</span>
                </button>
              )}
              <input
                type="number"
                min="0"
                max="64"
                step="1"
                disabled={!canManage}
                value={maxConcurrentRuns}
                onChange={(e) => setMaxConcurrentRuns(e.target.value)}
                placeholder={String(orgConcurrencyDefault)}
                className="w-28 px-3 py-1.5 text-xs font-mono rounded-xl bg-zinc-50 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:border-teal-500"
              />
            </div>
          </div>
        </div>
      </form>

      {/* 4. Backend Access Boundary & 5. Danger Zone */}
      <ProjectAccessAndDangerCards
        project={project}
        backends={backends}
        canManage={canManage}
        confirmArchiveOpen={confirmArchiveOpen}
        setConfirmArchiveOpen={setConfirmArchiveOpen}
        onToggleBackendsRestricted={handleToggleBackendsRestricted}
        onToggleAllowedBackend={handleToggleAllowedBackend}
        onArchiveOrRestore={handleArchiveOrRestore}
      />
    </div>
  )
}
