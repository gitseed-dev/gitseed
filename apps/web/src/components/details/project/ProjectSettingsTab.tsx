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
  FolderGit2,
  Globe,
  Layers,
  Lock,
  Play,
  RotateCcw,
  Sliders,
  SlidersHorizontal,
  Terminal,
  Webhook,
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
import { ProjectAvatarEditor } from '../../common/ProjectAvatar'
import { SegmentedControl } from '../../common/SegmentedControl'
import { ToggleSwitch } from '../../common/ToggleSwitch'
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

type SettingsSectionId =
  | 'general'
  | 'repositories'
  | 'environment'
  | 'webhooks'
  | 'budgets'

function resolveInitialSection(section: string | null | undefined): SettingsSectionId {
  const s = (section || '').trim().toLowerCase()
  if (s === 'repositories' || s === 'repos') return 'repositories'
  if (s === 'sandbox' || s === 'environment' || s === 'runner') return 'environment'
  if (s === 'webhooks' || s === 'pr') return 'webhooks'
  if (s === 'budget' || s === 'budgets' || s === 'access') return 'budgets'
  return 'general'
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
  const [activeSection, setActiveSection] = useState<SettingsSectionId>(() =>
    resolveInitialSection(initialSection)
  )
  const [showAdvancedEnv, setShowAdvancedEnv] = useState(false)

  // General form state
  const [name, setName] = useState(project.name)
  const [slug, setSlug] = useState(project.slug)
  const [description, setDescription] = useState(project.description || '')
  const [visibility, setVisibility] = useState<ProjectVisibility>(
    project.visibility
  )
  const [tagsInput, setTagsInput] = useState((project.tags || []).join(', '))
  const [avatarDataUrl, setAvatarDataUrl] = useState<string | null>(
    project.sandbox_config?.avatar_data_url || null
  )
  const [avatarColor, setAvatarColor] = useState<string | null>(
    project.sandbox_config?.avatar_color || null
  )

  const remoteRepos = useMemo(() => {
    const backendById = new Map(backends.map((b) => [b.id, b]))
    return repos.filter((r) => {
      const b = backendById.get(r.backend_id)
      return b && (b.provider || '').toLowerCase() !== 'local'
    })
  }, [repos, backends])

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
  const [autoUpdateDocsAndAdrs, setAutoUpdateDocsAndAdrs] = useState<boolean>(
    project.sandbox_config?.auto_update_docs_and_adrs !== false
  )
  const [followUpMode, setFollowUpMode] = useState<
    'off' | 'suggest' | 'auto_stage' | 'auto_chain'
  >(project.sandbox_config?.follow_up_mode || 'suggest')
  const [followUpMaxPerSeed, setFollowUpMaxPerSeed] = useState<string>(
    String(project.sandbox_config?.follow_up_max_per_seed ?? 2)
  )
  const [followUpMaxChainDepth, setFollowUpMaxChainDepth] = useState<string>(
    String(project.sandbox_config?.follow_up_max_chain_depth ?? 2)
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
    parsedTags.join(',') !== (project.tags || []).join(',') ||
    (avatarDataUrl || '') !== (project.sandbox_config?.avatar_data_url || '') ||
    (avatarColor || '') !== (project.sandbox_config?.avatar_color || '')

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
    autoUpdateDocsAndAdrs !==
    (project.sandbox_config?.auto_update_docs_and_adrs !== false) ||
    followUpMode !== (project.sandbox_config?.follow_up_mode || 'suggest') ||
    followUpMaxPerSeed !==
    String(project.sandbox_config?.follow_up_max_per_seed ?? 2) ||
    followUpMaxChainDepth !==
    String(project.sandbox_config?.follow_up_max_chain_depth ?? 2) ||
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
    setAutoUpdateDocsAndAdrs(
      project.sandbox_config?.auto_update_docs_and_adrs !== false
    )
    setFollowUpMode(project.sandbox_config?.follow_up_mode || 'suggest')
    setFollowUpMaxPerSeed(
      String(project.sandbox_config?.follow_up_max_per_seed ?? 2)
    )
    setFollowUpMaxChainDepth(
      String(project.sandbox_config?.follow_up_max_chain_depth ?? 2)
    )
    setDefaultWorkflowTrack(
      (project.sandbox_config?.default_workflow_track as
        | WorkflowTrack
        | undefined) || ''
    )
    setAvatarDataUrl(project.sandbox_config?.avatar_data_url || null)
    setAvatarColor(project.sandbox_config?.avatar_color || null)
  }, [project, orgSettings])

  useEffect(() => {
    if (!initialSection) return
    setActiveSection(resolveInitialSection(initialSection))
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

      const nextSandboxConfig: Record<string, unknown> = {
        ...project.sandbox_config,
        avatar_data_url: avatarDataUrl || '',
        avatar_color: avatarColor || '',
      }

      await api.projects.update(project.id, {
        name: name.trim(),
        slug: slug.trim().toLowerCase(),
        description: description.trim(),
        visibility,
        tags: parsedTags,
        sandbox_config: nextSandboxConfig,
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
        auto_update_docs_and_adrs: autoUpdateDocsAndAdrs,
        follow_up_mode: followUpMode,
        follow_up_max_per_seed: Math.max(
          1,
          Math.min(3, Number.parseInt(followUpMaxPerSeed, 10) || 2)
        ),
        follow_up_max_chain_depth: (() => {
          const parsed = Number.parseInt(followUpMaxChainDepth, 10)
          return Number.isNaN(parsed) ? 2 : Math.max(0, Math.min(20, parsed))
        })(),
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

  const advancedEnvSummary = [
    sandboxImage.trim() ? sandboxImage.trim() : null,
    runnerImage.trim() ? 'Custom runner' : null,
    requireTestsPass ? 'Test gate' : null,
    enableDependencyCache ? 'Dep cache' : null,
    enableWarmWorkspace ? 'Warm workspace' : null,
    blockedPathsInput.trim() ? 'Blocked paths' : null,
  ]
    .filter(Boolean)
    .join(' · ')

  const navItems: Array<{
    id: SettingsSectionId
    label: string
    icon: React.ReactNode
    dirty?: boolean
  }> = [
    { id: 'general', label: 'General', icon: <Sliders size={15} />, dirty: isGeneralDirty },
    { id: 'repositories', label: 'Repositories', icon: <FolderGit2 size={15} /> },
    { id: 'environment', label: 'Environment & Runner', icon: <Terminal size={15} />, dirty: isSandboxDirty },
    { id: 'webhooks', label: 'Webhooks & PRs', icon: <Webhook size={15} /> },
    { id: 'budgets', label: 'Budgets & Access', icon: <DollarSign size={15} />, dirty: isBudgetDirty },
  ]

  return (
    <div className="flex flex-col gap-5">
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

      {/* Mobile horizontal section pills */}
      <div className="flex lg:hidden items-center gap-1.5 overflow-x-auto pb-1 no-scrollbar">
        {navItems.map((item) => {
          const active = activeSection === item.id
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => setActiveSection(item.id)}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-semibold whitespace-nowrap border transition cursor-pointer shrink-0 ${
                active
                  ? 'bg-teal-500/12 border-teal-500/35 text-teal-700 dark:text-teal-300'
                  : 'bg-white/80 dark:bg-zinc-900/70 border-zinc-200/80 dark:border-zinc-700/80 text-zinc-600 dark:text-zinc-300 hover:text-zinc-900 dark:hover:text-zinc-100'
              }`}
            >
              {item.icon}
              <span>{item.label}</span>
              {item.dirty && <span className="w-1.5 h-1.5 rounded-full bg-amber-500" />}
            </button>
          )
        })}
      </div>

      <div className="flex flex-col lg:flex-row items-start gap-6">
        {/* Desktop sticky left-rail navigation */}
        <nav
          aria-label="Project settings sections"
          className="hidden lg:flex flex-col gap-1 w-56 shrink-0 sticky top-6"
        >
          {navItems.map((item) => {
            const active = activeSection === item.id
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => setActiveSection(item.id)}
                className={`w-full flex items-center justify-between gap-2 px-3 py-2.5 rounded-xl text-[13px] font-semibold transition cursor-pointer text-left ${
                  active
                    ? 'bg-teal-500/12 text-teal-700 dark:text-teal-300 border border-teal-500/25 shadow-2xs'
                    : 'text-zinc-600 dark:text-zinc-400 hover:text-zinc-900 dark:hover:text-zinc-100 hover:bg-zinc-100/80 dark:hover:bg-zinc-800/60 border border-transparent'
                }`}
              >
                <span className="inline-flex items-center gap-2.5 min-w-0">
                  <span className={active ? 'text-teal-600 dark:text-teal-400' : 'text-zinc-400'}>
                    {item.icon}
                  </span>
                  <span className="truncate">{item.label}</span>
                </span>
                {item.dirty && (
                  <span
                    className="w-2 h-2 rounded-full bg-amber-500 shrink-0"
                    title="Unsaved changes"
                  />
                )}
              </button>
            )
          })}
        </nav>

        <div className="flex-1 min-w-0 w-full flex flex-col gap-6">
      {/* 1. General & Metadata + Danger Zone */}
      {activeSection === 'general' && (
      <>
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
          <div className="pb-4 border-b border-zinc-200/70 dark:border-zinc-800/80 flex flex-col gap-2">
            <label className="text-xs font-bold uppercase tracking-wider text-zinc-500 dark:text-zinc-400">
              Project Avatar
            </label>
            <ProjectAvatarEditor
              project={{ name: name || project.name, slug: slug || project.slug }}
              avatarDataUrl={avatarDataUrl}
              avatarColor={avatarColor}
              onChangeAvatarDataUrl={setAvatarDataUrl}
              onChangeAvatarColor={setAvatarColor}
              remoteRepos={remoteRepos}
              onImportFromRepo={
                canManage
                  ? async (repoId) => {
                      const updated = await api.projects.importAvatarFromRepo(
                        project.id,
                        repoId
                      )
                      setAvatarDataUrl(
                        updated.sandbox_config?.avatar_data_url || null
                      )
                      await invalidateProject()
                      flashSaved('Imported avatar from repository.')
                    }
                  : undefined
              }
              disabled={!canManage}
            />
          </div>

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
                className="w-full px-3.5 py-2 text-sm rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 resize-y disabled:opacity-60"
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
                className="w-full px-3.5 py-2 text-sm rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 disabled:opacity-60"
              />
            </div>
          </div>
        </div>
      </form>
      <ProjectAccessAndDangerCards
        project={project}
        backends={backends}
        canManage={canManage}
        sections="danger"
        confirmArchiveOpen={confirmArchiveOpen}
        setConfirmArchiveOpen={setConfirmArchiveOpen}
        onToggleBackendsRestricted={handleToggleBackendsRestricted}
        onToggleAllowedBackend={handleToggleAllowedBackend}
        onArchiveOrRestore={handleArchiveOrRestore}
      />
      </>
      )}

      {/* 2. Target Git Repositories */}
      {activeSection === 'repositories' && (
      <ProjectRepositoriesCard
        project={project}
        repos={repos}
        canManage={canManage}
      />
      )}

      {/* 3. Environment & Runner */}
      {activeSection === 'environment' && (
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

        <div className="divide-y divide-zinc-200/80 dark:divide-zinc-800">
          {/* Primary: Stack Preset + Run & Test Commands */}
          <div className="p-6 flex flex-col gap-4">
            <div className="flex flex-col gap-1.5">
              <label
                htmlFor="project-settings-stack-preset"
                className="text-xs font-semibold text-zinc-600 dark:text-zinc-400 flex items-center gap-1.5"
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
                className="w-full px-3.5 py-2 text-sm font-medium rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 disabled:opacity-60 cursor-pointer"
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

            {(selectedPresetDef.callout || resolvedSandboxCfg?.environment_note) && (
              <div className="p-3 rounded-xl bg-amber-500/10 border border-amber-500/30 text-xs text-amber-800 dark:text-amber-300 leading-relaxed">
                {selectedPresetDef.callout || resolvedSandboxCfg?.environment_note}
              </div>
            )}

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div className="flex flex-col gap-1.5">
                <label className="text-xs font-semibold text-zinc-600 dark:text-zinc-400 flex items-center gap-1.5">
                  <Play size={12} className="text-teal-600 dark:text-teal-400" />
                  <span>Default Run Command</span>
                </label>
                <input
                  type="text"
                  value={sandboxRunCmd}
                  disabled={!canManage}
                  onChange={(e) => setSandboxRunCmd(e.target.value)}
                  placeholder="e.g. python main.py, npm run build"
                  className="w-full px-3.5 py-2 text-sm rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:border-teal-500 disabled:opacity-60"
                />
              </div>

              <div className="flex flex-col gap-1.5">
                <label className="text-xs font-semibold text-zinc-600 dark:text-zinc-400 flex items-center gap-1.5">
                  <FlaskConical size={12} className="text-teal-600 dark:text-teal-400" />
                  <span>Default Test Command</span>
                </label>
                <input
                  type="text"
                  value={sandboxTestCmd}
                  disabled={!canManage}
                  onChange={(e) => setSandboxTestCmd(e.target.value)}
                  placeholder="e.g. pytest -v, npm test"
                  className="w-full px-3.5 py-2 text-sm rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:border-teal-500 disabled:opacity-60"
                />
              </div>
            </div>
          </div>

          {/* Interactive Sessions & Workflow Defaults (Clean Divided Rows) */}
          <div className="divide-y divide-zinc-200/70 dark:divide-zinc-800/80">
            <div className="px-6 py-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div className="flex flex-col gap-0.5 min-w-0">
                <span className="text-sm font-medium text-zinc-900 dark:text-zinc-100">
                  Auto-sleep idle sessions
                </span>
                <span className="text-xs text-zinc-500 dark:text-zinc-400">
                  Sleep idle Coding Agent &amp; Terminal containers while keeping workspace files resumable. Turn off for no idle limit.
                </span>
              </div>
              <div className="flex items-center gap-3 shrink-0">
                {autoSleepSessions && (
                  <div className="inline-flex items-center gap-1.5">
                    <input
                      type="number"
                      data-testid="project-settings-session-idle-minutes"
                      min={1}
                      max={1440}
                      value={sessionIdleMinutes}
                      disabled={!canManage}
                      onChange={(e) => setSessionIdleMinutes(e.target.value)}
                      aria-label="Idle sleep timeout in minutes"
                      className="w-20 px-2.5 py-1 text-sm tabular-nums rounded-lg bg-zinc-50 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700 text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 disabled:opacity-60"
                    />
                    <span className="text-xs text-zinc-500 dark:text-zinc-400">min</span>
                  </div>
                )}
                <span data-testid="project-settings-auto-sleep-toggle">
                  <ToggleSwitch
                    size="sm"
                    checked={autoSleepSessions}
                    disabled={!canManage}
                    onChange={setAutoSleepSessions}
                    ariaLabel="Auto-sleep idle sessions"
                  />
                </span>
              </div>
            </div>

            <div className="px-6 py-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div className="flex flex-col gap-0.5 min-w-0">
                <span className="text-sm font-medium text-zinc-900 dark:text-zinc-100">
                  Default workflow track
                </span>
                <span className="text-xs text-zinc-500 dark:text-zinc-400">
                  Pre-selected track when creating new seeds in this project.
                </span>
              </div>
              <select
                value={defaultWorkflowTrack}
                disabled={!canManage}
                onChange={(e) =>
                  setDefaultWorkflowTrack(e.target.value as WorkflowTrack | '')
                }
                aria-label="Default workflow track"
                className="sm:w-64 px-3 py-1.5 text-sm rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 disabled:opacity-60 cursor-pointer shrink-0"
              >
                <option value="">
                  Inherit Org Default ({orgSettings?.default_workflow_track || 'streamlined'})
                </option>
                <option value="streamlined">Streamlined (2 human stops)</option>
                <option value="full">Full SDLC (All gates)</option>
                <option value="fast_track">Fast-Track (Skip to Execute)</option>
              </select>
            </div>

            <div className="px-6 py-4 flex items-center justify-between gap-4">
              <div className="flex flex-col gap-0.5 min-w-0">
                <span className="text-sm font-medium text-zinc-900 dark:text-zinc-100">
                  Stage new seeds by default
                </span>
                <span className="text-xs text-zinc-500 dark:text-zinc-400">
                  Create new seeds in Staged status so a human must click Start Work first.
                </span>
              </div>
              <ToggleSwitch
                size="sm"
                checked={stageSeedsByDefault}
                disabled={!canManage}
                onChange={setStageSeedsByDefault}
                ariaLabel="Stage new seeds by default"
              />
            </div>

            <div className="px-6 py-4 flex items-center justify-between gap-4">
              <div className="flex flex-col gap-0.5 min-w-0">
                <span className="text-sm font-medium text-zinc-900 dark:text-zinc-100">
                  Keep repo specs &amp; ADRs in sync
                </span>
                <span className="text-xs text-zinc-500 dark:text-zinc-400">
                  Automatically consult existing <code className="font-mono">AGENTS.md</code>, specs, and ADRs during Ideate/Review and update or add numbered ADRs in the same PR when architecture or contracts change.
                </span>
              </div>
              <span data-testid="project-settings-auto-docs-adrs-toggle">
                <ToggleSwitch
                  size="sm"
                  checked={autoUpdateDocsAndAdrs}
                  disabled={!canManage}
                  onChange={setAutoUpdateDocsAndAdrs}
                  ariaLabel="Keep repo specs and ADRs in sync"
                />
              </span>
            </div>
            <div className="px-6 py-4 space-y-3">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                <div className="flex flex-col gap-0.5 min-w-0">
                  <span className="text-sm font-medium text-zinc-900 dark:text-zinc-100">
                    Follow-up seeds
                  </span>
                  <span className="text-xs text-zinc-500 dark:text-zinc-400">
                    Let agents propose concrete follow-ups from completed seeds — suggest only, auto-stage as drafts, or chain autonomously within depth &amp; budget caps.
                  </span>
                </div>
                <select
                  data-testid="project-settings-follow-up-mode"
                  aria-label="Follow-up seeds mode"
                  disabled={!canManage}
                  value={followUpMode}
                  onChange={(e) =>
                    setFollowUpMode(
                      e.target.value as 'off' | 'suggest' | 'auto_stage' | 'auto_chain'
                    )
                  }
                  className="sm:w-64 px-3 py-1.5 text-sm rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 disabled:opacity-60 cursor-pointer shrink-0"
                >
                  <option value="suggest">Suggest only (default)</option>
                  <option value="auto_stage">Auto-stage as drafts on merge</option>
                  <option value="auto_chain">Autonomous chain on merge</option>
                  <option value="off">Off</option>
                </select>
              </div>
              {followUpMode !== 'off' && (
                <div className="flex flex-wrap items-center gap-4 pt-1 text-xs">
                  <label className="flex items-center gap-2 text-zinc-600 dark:text-zinc-300">
                    <span>Max per seed</span>
                    <input
                      type="number"
                      min={1}
                      max={3}
                      disabled={!canManage}
                      value={followUpMaxPerSeed}
                      onChange={(e) => setFollowUpMaxPerSeed(e.target.value)}
                      className="w-16 rounded-lg border border-zinc-200 dark:border-zinc-700/80 bg-zinc-50 dark:bg-zinc-800/60 px-2 py-1 text-xs text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 disabled:opacity-60"
                    />
                  </label>
                  {followUpMode === 'auto_chain' && (
                    <label className="flex items-center gap-2 text-zinc-600 dark:text-zinc-300">
                      <span>Max chain depth</span>
                      <input
                        type="number"
                        min={0}
                        max={20}
                        disabled={!canManage}
                        value={followUpMaxChainDepth}
                        onChange={(e) => setFollowUpMaxChainDepth(e.target.value)}
                        className="w-16 rounded-lg border border-zinc-200 dark:border-zinc-700/80 bg-zinc-50 dark:bg-zinc-800/60 px-2 py-1 text-xs text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 disabled:opacity-60"
                      />
                      <span className="text-[11px] text-zinc-500 dark:text-zinc-400">
                        (0 = unlimited)
                      </span>
                    </label>
                  )}
                  {followUpMode === 'auto_chain' && (
                    <span className="text-xs text-zinc-500 dark:text-zinc-400">
                      Chained seeds still obey project policy gates &amp; USD budgets.
                    </span>
                  )}
                </div>
              )}
            </div>
          </div>

          {/* Collapsible Advanced Container & Execution Options */}
          <div>
            <button
              type="button"
              data-testid="project-settings-advanced-env-toggle"
              aria-expanded={showAdvancedEnv}
              onClick={() => setShowAdvancedEnv((v) => !v)}
              className="w-full px-6 py-3.5 bg-zinc-50/60 dark:bg-zinc-800/30 hover:bg-zinc-100/70 dark:hover:bg-zinc-800/50 flex items-center justify-between gap-3 text-left transition cursor-pointer"
            >
              <span className="inline-flex items-center gap-2 text-xs font-semibold text-zinc-700 dark:text-zinc-300">
                <SlidersHorizontal size={13} className="text-zinc-400" />
                <span>Advanced container &amp; execution options</span>
              </span>
              <span className="inline-flex items-center gap-2 min-w-0">
                {advancedEnvSummary && (
                  <span className="text-xs text-zinc-500 dark:text-zinc-400 truncate max-w-[260px] hidden sm:inline">
                    {advancedEnvSummary}
                  </span>
                )}
                <ChevronDown
                  size={15}
                  className={`text-zinc-400 shrink-0 transition-transform ${
                    showAdvancedEnv ? 'rotate-180' : ''
                  }`}
                />
              </span>
            </button>

            {showAdvancedEnv && (
              <div className="divide-y divide-zinc-200/70 dark:divide-zinc-800/80 border-t border-zinc-200/80 dark:border-zinc-800">
                <div className="p-6 flex flex-col gap-4">
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    <div className="flex flex-col gap-1.5">
                      <label className="text-xs font-semibold text-zinc-600 dark:text-zinc-400">
                        Sandbox Container Image
                      </label>
                      <input
                        type="text"
                        list="project-settings-sandbox-images"
                        value={sandboxImage}
                        disabled={!canManage}
                        onChange={(e) => setSandboxImage(e.target.value)}
                        placeholder="e.g. python:3.12-slim, node:22-bookworm-slim"
                        className="w-full px-3.5 py-2 text-sm rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:border-teal-500 disabled:opacity-60"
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
                      <label className="text-xs font-semibold text-zinc-600 dark:text-zinc-400">
                        Setup Command <span className="font-normal text-zinc-400">(optional)</span>
                      </label>
                      <input
                        type="text"
                        value={sandboxSetupCmd}
                        disabled={!canManage}
                        onChange={(e) => setSandboxSetupCmd(e.target.value)}
                        placeholder="e.g. pip install -q -r requirements.txt"
                        className="w-full px-3.5 py-2 text-sm rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:border-teal-500 disabled:opacity-60"
                      />
                    </div>

                    <div className="flex flex-col gap-1.5">
                      <label className="text-xs font-semibold text-zinc-600 dark:text-zinc-400">
                        Artifact Globs <span className="font-normal text-zinc-400">(comma-separated)</span>
                      </label>
                      <input
                        type="text"
                        value={sandboxGlobsInput}
                        disabled={!canManage}
                        onChange={(e) => setSandboxGlobsInput(e.target.value)}
                        placeholder="e.g. **/*.apk, dist/*, *.whl"
                        className="w-full px-3.5 py-2 text-sm rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:border-teal-500 disabled:opacity-60"
                      />
                    </div>

                    <div className="flex flex-col gap-1.5">
                      <label className="text-xs font-semibold text-zinc-600 dark:text-zinc-400">
                        Protected / Blocked File Paths
                      </label>
                      <input
                        type="text"
                        value={blockedPathsInput}
                        disabled={!canManage}
                        onChange={(e) => setBlockedPathsInput(e.target.value)}
                        placeholder="e.g. .github/workflows/*, *.env*, infra/**"
                        className="w-full px-3.5 py-2 text-sm rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:border-teal-500 disabled:opacity-60"
                      />
                    </div>
                  </div>

                  {/* Agent Runner Image + Custom Dockerfile Generator */}
                  <div className="p-4 rounded-xl bg-zinc-50/80 dark:bg-zinc-800/40 border border-zinc-200/80 dark:border-zinc-700/70 flex flex-col gap-3">
                    <div className="flex flex-col gap-1.5">
                      <label className="text-xs font-semibold text-zinc-700 dark:text-zinc-300 flex items-center justify-between gap-2">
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
                        className="w-full px-3.5 py-2 text-sm rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:border-teal-500 disabled:opacity-60"
                      />
                    </div>

                    <div>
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
                              Build once with Docker so 5-stage agent runs, <code className="font-mono">@coder</code> sessions, and interactive terminals share the exact same toolchain:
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
                </div>

                {/* Clean Divided Execution & Caching Toggle Rows */}
                <div className="divide-y divide-zinc-200/70 dark:divide-zinc-800/80">
                  <div className="px-6 py-3.5 flex items-center justify-between gap-4">
                    <div className="flex flex-col gap-0.5 min-w-0">
                      <span className="text-sm font-medium text-zinc-900 dark:text-zinc-100">
                        Deterministic supervisor test gate
                      </span>
                      <span className="text-xs text-zinc-500 dark:text-zinc-400">
                        Require passing <code className="font-mono">test_command</code> in the supervisor before Execute &amp; Review succeed.
                      </span>
                    </div>
                    <ToggleSwitch
                      size="sm"
                      checked={requireTestsPass}
                      disabled={!canManage}
                      onChange={setRequireTestsPass}
                      ariaLabel="Deterministic supervisor test gate"
                    />
                  </div>

                  <div className="px-6 py-3.5 flex items-center justify-between gap-4">
                    <div className="flex flex-col gap-0.5 min-w-0">
                      <span className="text-sm font-medium text-zinc-900 dark:text-zinc-100">
                        Warm dependency cache volume
                      </span>
                      <span className="text-xs text-zinc-500 dark:text-zinc-400">
                        Mount per-project package cache (<code className="font-mono">uv</code>, <code className="font-mono">pip</code>, <code className="font-mono">npm</code>, <code className="font-mono">pnpm</code>, <code className="font-mono">go</code>) across runs.
                      </span>
                    </div>
                    <ToggleSwitch
                      size="sm"
                      checked={enableDependencyCache}
                      disabled={!canManage}
                      onChange={setEnableDependencyCache}
                      ariaLabel="Warm dependency cache volume"
                    />
                  </div>

                  <div className="px-6 py-3.5 flex items-center justify-between gap-4">
                    <div className="flex flex-col gap-0.5 min-w-0">
                      <span className="text-sm font-medium text-zinc-900 dark:text-zinc-100">
                        Warm seed workspace volume
                      </span>
                      <span className="text-xs text-zinc-500 dark:text-zinc-400">
                        Reuse <code className="font-mono">/workspace</code> per seed with incremental <code className="font-mono">git fetch</code> instead of cold cloning.
                      </span>
                    </div>
                    <ToggleSwitch
                      size="sm"
                      checked={enableWarmWorkspace}
                      disabled={!canManage}
                      onChange={setEnableWarmWorkspace}
                      ariaLabel="Warm seed workspace volume"
                    />
                  </div>

                  <div className="px-6 py-3.5 flex items-center justify-between gap-4">
                    <div className="flex flex-col gap-0.5 min-w-0">
                      <span className="text-sm font-medium text-zinc-900 dark:text-zinc-100">
                        Batch sequential tasks
                      </span>
                      <span className="text-xs text-zinc-500 dark:text-zinc-400">
                        Execute sequential pending tasks inside the same warm container &amp; agent session (<code className="font-mono">--continue</code>).
                      </span>
                    </div>
                    <ToggleSwitch
                      size="sm"
                      checked={batchExecuteTasks}
                      disabled={!canManage}
                      onChange={setBatchExecuteTasks}
                      ariaLabel="Batch sequential tasks"
                    />
                  </div>

                  <div className="px-6 py-3.5 flex items-center justify-between gap-4">
                    <div className="flex flex-col gap-0.5 min-w-0">
                      <span className="text-sm font-medium text-zinc-900 dark:text-zinc-100">
                        Strict CLI execution mode
                      </span>
                      <span className="text-xs text-zinc-500 dark:text-zinc-400">
                        Disable single-shot gateway synthesis fallback so CLI errors fail fast.
                      </span>
                    </div>
                    <ToggleSwitch
                      size="sm"
                      checked={strictCliExecution}
                      disabled={!canManage}
                      onChange={setStrictCliExecution}
                      ariaLabel="Strict CLI execution mode"
                    />
                  </div>

                  <div className="px-6 py-3.5 flex items-center justify-between gap-4">
                    <div className="flex flex-col gap-0.5 min-w-0">
                      <span className="text-sm font-medium text-zinc-900 dark:text-zinc-100">
                        Git clone depth
                      </span>
                      <span className="text-xs text-zinc-500 dark:text-zinc-400">
                        Shallow clone commit depth for faster runs (<code className="font-mono">0</code> for full history).
                      </span>
                    </div>
                    <input
                      type="number"
                      min={0}
                      max={10000}
                      value={gitCloneDepth}
                      disabled={!canManage}
                      onChange={(e) => setGitCloneDepth(e.target.value)}
                      placeholder="50"
                      aria-label="Git clone depth"
                      className="w-24 px-3 py-1.5 text-sm tabular-nums rounded-xl bg-zinc-50 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 disabled:opacity-60 shrink-0"
                    />
                  </div>
                </div>
              </div>
            )}
          </div>
        </div>
      </form>
      )}

      {/* 4. Git Webhooks & PR Automation */}
      {activeSection === 'webhooks' && (
      <ProjectWebhooksCard project={project} canManage={canManage} />
      )}

      {/* 5. Spend, Concurrency & Backend Access */}
      {activeSection === 'budgets' && (
      <>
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
                <span className="absolute left-3 text-xs text-zinc-400 pointer-events-none">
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
                  className="w-28 pl-6 pr-3 py-1.5 text-sm tabular-nums rounded-xl bg-zinc-50 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:border-teal-500"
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
                <span className="absolute left-3 text-xs text-zinc-400 pointer-events-none">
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
                  className="w-28 pl-6 pr-3 py-1.5 text-sm tabular-nums rounded-xl bg-zinc-50 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:border-teal-500"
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
                <span className="absolute left-3 text-xs text-zinc-400 pointer-events-none">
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
                  className="w-28 pl-6 pr-3 py-1.5 text-sm tabular-nums rounded-xl bg-zinc-50 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:border-teal-500"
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
                className="w-28 px-3 py-1.5 text-sm tabular-nums rounded-xl bg-zinc-50 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:border-teal-500"
              />
            </div>
          </div>
        </div>
      </form>

      {/* Backend Access Boundary */}
      <ProjectAccessAndDangerCards
        project={project}
        backends={backends}
        canManage={canManage}
        sections="access"
        confirmArchiveOpen={confirmArchiveOpen}
        setConfirmArchiveOpen={setConfirmArchiveOpen}
        onToggleBackendsRestricted={handleToggleBackendsRestricted}
        onToggleAllowedBackend={handleToggleAllowedBackend}
        onArchiveOrRestore={handleArchiveOrRestore}
      />
      </>
      )}
        </div>
      </div>
    </div>
  )
}
