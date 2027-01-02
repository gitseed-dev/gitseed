import React, { useEffect, useMemo, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Button } from '@heroui/react'
import {
  AlertCircle,
  Ban,
  Bot,
  ChevronDown,
  ChevronRight,
  FolderGit2,
  GitBranch,
  Globe,
  Layers,
  Lock,
  Plus,
  RefreshCw,
  RotateCcw,
  SlidersHorizontal,
} from 'lucide-react'
import { api } from '../../api/client'
import { queryKeys } from '../../api/queryClient'
import { Modal } from '../common/Modal'
import {
  PROJECT_AVATAR_COLORS,
  ProjectAvatarEditor,
} from '../common/ProjectAvatar'
import { ProviderIcon } from '../common/ProviderIcon'
import { SegmentedControl } from '../common/SegmentedControl'
import { StageBadge } from '../common/StageBadge'
import { useData } from '../../context/DataContext'
import { useTranslation } from '../../context/I18nContext'
import {
  getBackendRepositories,
  getEnabledBackendRepositories,
} from '../../utils/backends'
import { filterStageAgentsForStage } from '../../utils/agents'
import { ORDERED_STAGES, STAGE_METADATA } from '../../utils/policies'
import { deriveProjectSlug } from '../../utils/projects'
import {
  buildPresetSandboxPatch,
  getStackPreset,
  inferStackPresetFromConfig,
  STACK_PRESETS,
  type StackPresetId,
} from '../../constants/sandboxPresets'
import type { Project, ProjectVisibility, SeedStage } from '../../types'

export type ProjectRepoSetupMode = 'existing' | 'create' | 'local' | 'none'

const REPO_ACRONYMS = new Set([
  'api',
  'ui',
  'ux',
  'cli',
  'sdk',
  'mcp',
  'db',
  'ai',
  'ml',
  'sql',
  'http',
  'grpc',
  'ssr',
  'k8s',
])

export function humanizeRepoName(fullName: string): string {
  const leaf = fullName.trim().split('/').pop()?.replace(/\.git$/i, '') || ''
  if (!leaf) return ''
  return leaf
    .split(/[-_.\s]+/)
    .filter(Boolean)
    .map((word) => {
      const low = word.toLowerCase()
      if (low === 'ios') return 'iOS'
      if (low === 'macos') return 'macOS'
      if (REPO_ACRONYMS.has(low)) return low.toUpperCase()
      return low.charAt(0).toUpperCase() + low.slice(1)
    })
    .join(' ')
}

export interface ProjectModalProps {
  isOpen: boolean
  onClose: () => void
  project?: Project | null
  initialRepoMode?: ProjectRepoSetupMode
  onSaved?: (project: Project) => void
}

export const ProjectModalForm: React.FC<{
  onClose: () => void
  project?: Project | null
  initialRepoMode?: ProjectRepoSetupMode
  onSaved?: (project: Project) => void
}> = ({ onClose, project = null, initialRepoMode, onSaved }) => {
  const queryClient = useQueryClient()
  const { backends, agents, policies, orgSettings } = useData()
  const { t } = useTranslation()

  const isEditing = Boolean(project)
  const gitBackends = useMemo(
    () =>
      backends.filter(
        (b) => b.type === 'git' && b.enabled && b.provider !== 'local'
      ),
    [backends]
  )
  const stageAgents = useMemo(
    () => agents.filter((a) => !a.archived_at && a.kind === 'stage'),
    [agents]
  )

  const orgDefaultByStage = useMemo(() => {
    const validAgentIds = new Set(stageAgents.map((a) => a.id))
    const map: Record<SeedStage, string> = {
      ideate: '',
      plan: '',
      execute: '',
      review: '',
      merge: '',
    }
    for (const st of ORDERED_STAGES) {
      const pol = policies.find((p) => p.stage === st)
      const meta = STAGE_METADATA[st]
      if (pol && !pol.enabled && !meta.isRequired) {
        map[st] = '__skip__'
      } else if (pol?.agent_id && validAgentIds.has(pol.agent_id)) {
        map[st] = pol.agent_id
      } else {
        map[st] = ''
      }
    }
    return map
  }, [policies, stageAgents])

  const [stageSelections, setStageSelections] = useState<Record<SeedStage, string>>(
    () => ({ ...orgDefaultByStage })
  )
  const [stageSelectionsTouched, setStageSelectionsTouched] = useState(false)

  useEffect(() => {
    if (!stageSelectionsTouched) {
      setStageSelections({ ...orgDefaultByStage })
    }
  }, [orgDefaultByStage, stageSelectionsTouched])

  const customizedStages = useMemo(
    () =>
      ORDERED_STAGES.filter(
        (st) => stageSelections[st] !== orgDefaultByStage[st]
      ),
    [stageSelections, orgDefaultByStage]
  )

  const handleStageSelectionChange = (stage: SeedStage, value: string) => {
    setStageSelectionsTouched(true)
    setStageSelections((prev) => ({
      ...prev,
      [stage]: value,
    }))
  }

  const handleResetStageAgents = () => {
    setStageSelections({ ...orgDefaultByStage })
    setStageSelectionsTouched(false)
  }

  const [name, setName] = useState(project?.name || '')
  const [nameTouched, setNameTouched] = useState(Boolean(project))
  const [slug, setSlug] = useState(project?.slug || '')
  const [slugTouched, setSlugTouched] = useState(Boolean(project))
  const [editingSlug, setEditingSlug] = useState(false)
  const [showAdvanced, setShowAdvanced] = useState(false)
  const [avatarDataUrl, setAvatarDataUrl] = useState<string | null>(
    project?.sandbox_config?.avatar_data_url || null
  )
  const [avatarColor, setAvatarColor] = useState<string | null>(() => {
    if (project) {
      return project.sandbox_config?.avatar_color || null
    }
    const idx = Math.floor(Math.random() * PROJECT_AVATAR_COLORS.length)
    return PROJECT_AVATAR_COLORS[idx]?.id || 'teal'
  })
  const [avatarTouched, setAvatarTouched] = useState(false)

  const [visibility, setVisibility] = useState<ProjectVisibility>(
    project?.visibility || 'private'
  )
  const [monthlyBudget, setMonthlyBudget] = useState<string>(
    project?.monthly_budget !== null && project?.monthly_budget !== undefined
      ? String(project.monthly_budget)
      : ''
  )
  const [description, setDescription] = useState(project?.description || '')
  const [tagsInput, setTagsInput] = useState((project?.tags || []).join(', '))
  const [stackPreset, setStackPreset] = useState<StackPresetId>(() =>
    inferStackPresetFromConfig(project?.sandbox_config)
  )
  const [stackPresetTouched, setStackPresetTouched] = useState(false)
  const selectedPresetDef = useMemo(() => getStackPreset(stackPreset), [stackPreset])

  // Optional initial repository attachment when creating a project
  const [gitBackendId, setGitBackendId] = useState<string>(
    gitBackends[0]?.id || ''
  )
  const [repoMode, setRepoMode] = useState<ProjectRepoSetupMode>(() => {
    if (initialRepoMode) return initialRepoMode
    return gitBackends.length > 0 ? 'existing' : 'local'
  })
  const [repoFullName, setRepoFullName] = useState('')
  const [localWorkspacePath, setLocalWorkspacePath] = useState('')
  const [defaultBranch, setDefaultBranch] = useState('main')
  const [useCustomRepoInput, setUseCustomRepoInput] = useState(false)
  const [newRepoName, setNewRepoName] = useState('')
  const [newRepoNameTouched, setNewRepoNameTouched] = useState(false)
  const [newRepoPrivate, setNewRepoPrivate] = useState(true)
  const [isSyncingBackendRepos, setIsSyncingBackendRepos] = useState(false)
  const autoDiscoveredIdsRef = useRef<Set<string>>(new Set())

  const selectedGitBackend = useMemo(
    () => gitBackends.find((b) => b.id === (gitBackendId || gitBackends[0]?.id)),
    [gitBackends, gitBackendId]
  )
  const availableBackendRepos = useMemo(
    () => getEnabledBackendRepositories(selectedGitBackend),
    [selectedGitBackend]
  )

  useEffect(() => {
    if (
      isEditing ||
      !selectedGitBackend ||
      getBackendRepositories(selectedGitBackend).length > 0 ||
      autoDiscoveredIdsRef.current.has(selectedGitBackend.id)
    ) {
      return
    }
    autoDiscoveredIdsRef.current.add(selectedGitBackend.id)
    setIsSyncingBackendRepos(true)
    api.backends
      .discoverRepos(selectedGitBackend.id)
      .then(() => {
        queryClient.invalidateQueries({ queryKey: queryKeys.backends })
      })
      .catch(() => {
        // Ignore background auto-discovery errors
      })
      .finally(() => {
        setIsSyncingBackendRepos(false)
      })
  }, [isEditing, selectedGitBackend, queryClient])

  const handleSyncBackendRepos = async () => {
    if (!selectedGitBackend) return
    setIsSyncingBackendRepos(true)
    setError(null)
    try {
      await api.backends.discoverRepos(selectedGitBackend.id)
      await queryClient.invalidateQueries({ queryKey: queryKeys.backends })
      setUseCustomRepoInput(false)
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : 'Failed to sync repositories from Git provider.'
      )
    } finally {
      setIsSyncingBackendRepos(false)
    }
  }

  const [isSubmitting, setIsSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [createdDraftProject, setCreatedDraftProject] = useState<Project | null>(null)
  const [createdRemoteRepo, setCreatedRemoteRepo] = useState<{
    backendId: string
    name: string
    fullName: string
    defaultBranch: string
  } | null>(null)
  const [attachedRepoKey, setAttachedRepoKey] = useState<string | null>(null)

  useEffect(() => {
    setCreatedDraftProject(null)
    setCreatedRemoteRepo(null)
    setAttachedRepoKey(null)
  }, [project])

  const effectiveSlug = slugTouched ? slug : deriveProjectSlug(name)
  const orgDefaultBudget = orgSettings?.default_monthly_budget
    ? parseFloat(orgSettings.default_monthly_budget).toFixed(0)
    : '500'

  const handleNameChange = (val: string) => {
    setName(val)
    setNameTouched(val.trim().length > 0)
    const derived = deriveProjectSlug(val)
    if (!slugTouched) {
      setSlug(derived)
    }
    if (!newRepoNameTouched) {
      setNewRepoName(derived)
    }
  }

  const autoFillFromRepo = (fullName: string) => {
    if (isEditing || nameTouched) return
    const humanized = humanizeRepoName(fullName)
    if (!humanized) return
    setName(humanized)
    const derived = deriveProjectSlug(humanized)
    if (!slugTouched) {
      setSlug(derived)
    }
    if (!newRepoNameTouched) {
      setNewRepoName(derived)
    }
  }

  const effectiveNewRepoName = (
    newRepoNameTouched ? newRepoName : effectiveSlug
  ).trim()

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    const trimmedName = name.trim()
    const finalSlug = effectiveSlug.trim().toLowerCase()

    if (!trimmedName) {
      setError('Project name is required.')
      return
    }
    if (finalSlug.length < 2) {
      setError('Project slug must be at least 2 characters.')
      return
    }

    const trimmedRepo = repoFullName.trim()
    if (
      !isEditing &&
      repoMode === 'existing' &&
      trimmedRepo &&
      (!trimmedRepo.includes('/') || trimmedRepo.length < 3)
    ) {
      setError('Repository must be in owner/repo format (e.g. acme/payments-api).')
      return
    }
    if (!isEditing && repoMode === 'create' && !effectiveNewRepoName) {
      setError('Enter a name for the new repository.')
      return
    }

    let parsedBudget: number | null = null
    if (monthlyBudget.trim() !== '') {
      const num = parseFloat(monthlyBudget.trim())
      if (!Number.isFinite(num) || num < 0) {
        setError('Monthly budget must be a valid non-negative amount.')
        return
      }
      parsedBudget = num
    }

    const parsedTags = tagsInput
      .split(',')
      .map((tag) => tag.trim())
      .filter(Boolean)

    setIsSubmitting(true)
    setError(null)

    try {
      let saved: Project
      const buildEditedSandboxConfig = (
        existing?: Record<string, unknown> | null
      ): Record<string, unknown> | undefined => {
        if (!stackPresetTouched && !avatarTouched) return undefined
        const next: Record<string, unknown> = { ...existing }
        if (stackPresetTouched) {
          if (stackPreset === 'auto') {
            next.stack_preset = 'auto'
            delete next.image
            delete next.run_command
            delete next.test_command
            delete next.artifact_globs
          } else {
            Object.assign(next, buildPresetSandboxPatch(stackPreset))
          }
        }
        if (avatarTouched) {
          next.avatar_data_url = avatarDataUrl || ''
          next.avatar_color = avatarColor || ''
        }
        return next
      }

      if (isEditing && project) {
        const nextSandboxCfg = buildEditedSandboxConfig(
          project.sandbox_config as Record<string, unknown> | undefined
        )
        saved = await api.projects.update(project.id, {
          name: trimmedName,
          slug: finalSlug,
          description: description.trim(),
          tags: parsedTags,
          visibility,
          monthly_budget: parsedBudget,
          ...(nextSandboxCfg !== undefined ? { sandbox_config: nextSandboxCfg } : {}),
        })
      } else {
        let targetRepoFullName = trimmedRepo
        let targetDefaultBranch = defaultBranch.trim() || 'main'
        const baseSandboxCfg: Record<string, unknown> =
          stackPreset !== 'auto' && stackPreset !== 'custom'
            ? { ...buildPresetSandboxPatch(stackPreset) }
            : {}
        if (avatarDataUrl) baseSandboxCfg.avatar_data_url = avatarDataUrl
        if (avatarColor) baseSandboxCfg.avatar_color = avatarColor
        const createSandboxCfg =
          Object.keys(baseSandboxCfg).length > 0 ? baseSandboxCfg : undefined

        if (createdDraftProject) {
          saved = await api.projects.update(createdDraftProject.id, {
            name: trimmedName,
            slug: finalSlug,
            description: description.trim(),
            tags: parsedTags,
            visibility,
            monthly_budget: parsedBudget,
            ...(createSandboxCfg ? { sandbox_config: createSandboxCfg } : {}),
          })
          setCreatedDraftProject(saved)
        } else {
          saved = await api.projects.create({
            name: trimmedName,
            slug: finalSlug,
            description: description.trim(),
            tags: parsedTags,
            visibility,
            monthly_budget: parsedBudget,
            ...(createSandboxCfg ? { sandbox_config: createSandboxCfg } : {}),
          })
          setCreatedDraftProject(saved)
        }

        if (repoMode === 'local') {
          const localKey = `local:${localWorkspacePath.trim()}:${targetDefaultBranch}`
          if (attachedRepoKey !== localKey) {
            await api.localWorkspaces.init(saved.id, {
              workspace_path: localWorkspacePath.trim() || null,
              default_branch: targetDefaultBranch,
            })
            setAttachedRepoKey(localKey)
            await queryClient.invalidateQueries({ queryKey: queryKeys.backends })
          }
        } else if (repoMode === 'create' && gitBackendId && effectiveNewRepoName) {
          if (
            createdRemoteRepo &&
            createdRemoteRepo.backendId === gitBackendId &&
            createdRemoteRepo.name === effectiveNewRepoName
          ) {
            targetRepoFullName = createdRemoteRepo.fullName
            targetDefaultBranch = createdRemoteRepo.defaultBranch
          } else {
            const createdRemote = await api.backends.createRepo(gitBackendId, {
              name: effectiveNewRepoName,
              description: description.trim(),
              private: newRepoPrivate,
              auto_init: true,
            })
            targetRepoFullName = createdRemote.full_name
            targetDefaultBranch = createdRemote.default_branch || 'main'
            setCreatedRemoteRepo({
              backendId: gitBackendId,
              name: effectiveNewRepoName,
              fullName: targetRepoFullName,
              defaultBranch: targetDefaultBranch,
            })
            await queryClient.invalidateQueries({ queryKey: queryKeys.backends })
          }
          const attachKey = `${gitBackendId}:${targetRepoFullName}`
          if (targetRepoFullName && attachedRepoKey !== attachKey) {
            await api.projects.addRepo(saved.id, {
              backend_id: gitBackendId,
              full_name: targetRepoFullName,
              default_branch: targetDefaultBranch,
              is_primary: true,
            })
            setAttachedRepoKey(attachKey)
          }
        } else if (repoMode === 'existing' && targetRepoFullName && gitBackendId) {
          const attachKey = `${gitBackendId}:${targetRepoFullName}`
          if (attachedRepoKey !== attachKey) {
            await api.projects.addRepo(saved.id, {
              backend_id: gitBackendId,
              full_name: targetRepoFullName,
              default_branch: targetDefaultBranch,
              is_primary: true,
            })
            setAttachedRepoKey(attachKey)
          }
        }

        if (customizedStages.length > 0) {
          await Promise.all(
            customizedStages.map((stage) => {
              const val = stageSelections[stage]
              const orgVal = orgDefaultByStage[stage]
              if (val === '__skip__') {
                return api.policies.updateProject(saved.id, stage, {
                  enabled: false,
                })
              }
              return api.policies.updateProject(saved.id, stage, {
                ...(orgVal === '__skip__' ? { enabled: true } : {}),
                agent_id: val || null,
              })
            })
          )
        }
      }

      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.projects }),
        queryClient.invalidateQueries({ queryKey: queryKeys.projectDetail(saved.id) }),
        queryClient.invalidateQueries({ queryKey: queryKeys.projectRepos(saved.id) }),
        queryClient.invalidateQueries({ queryKey: queryKeys.projectMembers(saved.id) }),
        queryClient.invalidateQueries({ queryKey: queryKeys.projectPolicies(saved.id) }),
        queryClient.invalidateQueries({ queryKey: queryKeys.activity }),
      ])

      onSaved?.(saved)
      onClose()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save project.')
    } finally {
      setIsSubmitting(false)
    }
  }

  const advancedSummary = [
    visibility === 'public'
      ? t('modals.project.visibilityOptions.public')
      : t('modals.project.visibilityOptions.private'),
    monthlyBudget.trim() !== ''
      ? `$${monthlyBudget.trim()}/mo`
      : `$${orgDefaultBudget}/mo default`,
    !isEditing
      ? customizedStages.length > 0
        ? `${customizedStages.length} custom stage${customizedStages.length === 1 ? '' : 's'}`
        : 'Org default agents'
      : null,
    tagsInput.trim()
      ? `${tagsInput.split(',').filter((x) => x.trim()).length} tag${tagsInput.split(',').filter((x) => x.trim()).length === 1 ? '' : 's'}`
      : null,
  ]
    .filter(Boolean)
    .join(' · ')

  const nameAndDescriptionSection = (
    <div className="flex flex-col gap-3.5">
      {/* Name + Slug */}
      <div className="flex flex-col gap-1.5">
        <div className="flex items-center justify-between gap-2">
          <label className="text-xs font-semibold text-zinc-700 dark:text-zinc-300">
            {t('modals.project.nameLabel')} <span className="text-rose-500">*</span>
          </label>
          {(name.trim().length > 0 || editingSlug || slugTouched) && (
            <div className="flex items-center gap-1.5 text-xs font-mono">
              <span className="text-zinc-400 dark:text-zinc-500">
                {t('modals.project.slugLabel').toLowerCase()}:
              </span>
              {editingSlug ? (
                <div className="flex items-center gap-1.5">
                  <input
                    type="text"
                    value={slug}
                    onChange={(e) => {
                      setSlugTouched(true)
                      setSlug(
                        e.target.value
                          .toLowerCase()
                          .replace(/[^a-z0-9-]/g, '-')
                          .slice(0, 63)
                      )
                    }}
                    placeholder={t('modals.project.slugPlaceholder')}
                    className="px-2 py-0.5 text-xs font-mono rounded-lg bg-zinc-100 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700/80 text-teal-600 dark:text-teal-400 focus:outline-none focus:border-teal-500 w-40"
                  />
                  <button
                    type="button"
                    onClick={() => setEditingSlug(false)}
                    className="text-xs font-sans font-semibold text-teal-600 dark:text-teal-400 hover:underline cursor-pointer"
                  >
                    {t('modals.project.slugDone')}
                  </button>
                </div>
              ) : (
                <div className="flex items-center gap-1.5">
                  <span className="text-teal-600 dark:text-teal-400 font-semibold">
                    {effectiveSlug}
                  </span>
                  <button
                    type="button"
                    onClick={() => {
                      if (!slugTouched) setSlug(effectiveSlug)
                      setEditingSlug(true)
                    }}
                    className="text-xs font-sans font-medium text-zinc-400 hover:text-zinc-700 dark:hover:text-zinc-200 cursor-pointer"
                  >
                    {t('modals.project.slugEdit')}
                  </button>
                </div>
              )}
            </div>
          )}
        </div>
        <input
          type="text"
          data-testid="project-modal-name-input"
          value={name}
          onChange={(e) => handleNameChange(e.target.value)}
          placeholder={t('modals.project.namePlaceholder')}
          autoFocus={isEditing}
          required
          className="w-full h-10 px-3.5 text-sm rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:ring-2 focus:ring-teal-500/30 focus:border-teal-500"
        />
      </div>

      {/* Compact Description */}
      <div className="flex flex-col gap-1.5">
        <label className="text-xs font-semibold text-zinc-700 dark:text-zinc-300">
          {t('modals.project.descLabel')}{' '}
          <span className="font-normal text-zinc-400">(optional)</span>
        </label>
        <input
          type="text"
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          placeholder={t('modals.project.descPlaceholder')}
          className="w-full h-10 px-3.5 text-sm rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:ring-2 focus:ring-teal-500/30 focus:border-teal-500"
        />
      </div>

      {/* Avatar & Accent */}
      <div className="flex flex-col gap-1.5">
        <label className="text-xs font-semibold text-zinc-700 dark:text-zinc-300">
          Avatar <span className="font-normal text-zinc-400">(optional)</span>
        </label>
        <ProjectAvatarEditor
          project={{ name: name || 'Project', slug: effectiveSlug || 'project' }}
          avatarDataUrl={avatarDataUrl}
          avatarColor={avatarColor}
          onChangeAvatarDataUrl={(next) => {
            setAvatarTouched(true)
            setAvatarDataUrl(next)
          }}
          onChangeAvatarColor={(next) => {
            setAvatarTouched(true)
            setAvatarColor(next)
          }}
        />
      </div>
    </div>
  )

  return (
    <form onSubmit={handleSubmit} className="flex flex-col gap-4">
      {error && (
        <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-xs text-rose-600 dark:text-rose-400 font-medium flex items-center gap-2">
          <AlertCircle size={15} className="shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {isEditing && nameAndDescriptionSection}

      {/* Primary Repository (Create mode — first so selecting a repo auto-populates Name & Slug) */}
      {!isEditing && (
        <div className="flex flex-col gap-3 p-3.5 rounded-xl bg-zinc-50/70 dark:bg-zinc-800/30 border border-zinc-200 dark:border-zinc-700/80">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <label className="text-xs font-semibold text-zinc-700 dark:text-zinc-300">
              {t('modals.project.repositoryLabel')}{' '}
              <span className="font-normal text-zinc-400">(optional)</span>
            </label>
            <div className="inline-flex items-center rounded-lg p-0.5 bg-zinc-200/70 dark:bg-zinc-800 border border-zinc-300/60 dark:border-zinc-700">
              {gitBackends.length > 0 && (
                <>
                  <button
                    type="button"
                    onClick={() => setRepoMode('existing')}
                    className={`px-2.5 py-1 rounded-md text-xs font-semibold transition cursor-pointer ${
                      repoMode === 'existing'
                        ? 'bg-white dark:bg-zinc-900 text-teal-700 dark:text-teal-300 shadow-2xs'
                        : 'text-zinc-600 dark:text-zinc-400 hover:text-zinc-900 dark:hover:text-zinc-200'
                    }`}
                  >
                    Existing
                  </button>
                  <button
                    type="button"
                    onClick={() => setRepoMode('create')}
                    className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-md text-xs font-semibold transition cursor-pointer ${
                      repoMode === 'create'
                        ? 'bg-white dark:bg-zinc-900 text-teal-700 dark:text-teal-300 shadow-2xs'
                        : 'text-zinc-600 dark:text-zinc-400 hover:text-zinc-900 dark:hover:text-zinc-200'
                    }`}
                  >
                    <Plus size={11} />
                    New remote
                  </button>
                </>
              )}
              <button
                type="button"
                data-testid="project-repo-mode-local"
                onClick={() => setRepoMode('local')}
                className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-md text-xs font-semibold transition cursor-pointer ${
                  repoMode === 'local'
                    ? 'bg-white dark:bg-zinc-900 text-teal-700 dark:text-teal-300 shadow-2xs'
                    : 'text-zinc-600 dark:text-zinc-400 hover:text-zinc-900 dark:hover:text-zinc-200'
                }`}
              >
                <FolderGit2 size={11} />
                Local Git
              </button>
              {gitBackends.length === 0 && (
                <button
                  type="button"
                  onClick={() => setRepoMode('none')}
                  className={`px-2.5 py-1 rounded-md text-xs font-semibold transition cursor-pointer ${
                    repoMode === 'none'
                      ? 'bg-white dark:bg-zinc-900 text-teal-700 dark:text-teal-300 shadow-2xs'
                      : 'text-zinc-600 dark:text-zinc-400 hover:text-zinc-900 dark:hover:text-zinc-200'
                  }`}
                >
                  Skip
                </button>
              )}
            </div>
          </div>

          {repoMode === 'local' ? (
            <div className="flex flex-col gap-2">
              <div className="grid grid-cols-1 sm:grid-cols-12 gap-2.5">
                <div className="sm:col-span-9">
                  <div className="relative flex items-center">
                    <FolderGit2
                      size={14}
                      className="absolute left-3 text-teal-500 pointer-events-none"
                    />
                    <input
                      type="text"
                      data-testid="local-workspace-path-input"
                      value={localWorkspacePath}
                      onChange={(e) => setLocalWorkspacePath(e.target.value)}
                      placeholder="Path (optional, e.g. /workspaces/my-app)"
                      className="w-full h-9 pl-8 pr-3 text-sm rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:border-teal-500"
                    />
                  </div>
                </div>
                <div className="sm:col-span-3">
                  <div className="relative flex items-center">
                    <GitBranch
                      size={13}
                      className="absolute left-2.5 text-zinc-400 pointer-events-none"
                    />
                    <input
                      type="text"
                      aria-label="Default branch"
                      value={defaultBranch}
                      onChange={(e) => setDefaultBranch(e.target.value)}
                      placeholder="main"
                      className="w-full h-9 pl-7 pr-2.5 text-sm rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:border-teal-500"
                    />
                  </div>
                </div>
              </div>
              <p className="text-xs text-zinc-500 dark:text-zinc-400">
                Leave path blank for a managed on-device Git repo — no GitHub or GitLab account required.
              </p>
            </div>
          ) : repoMode === 'none' || gitBackends.length === 0 ? (
            <p className="text-xs text-zinc-500 dark:text-zinc-400">
              No repository attached yet — attach at least one repository in Project Settings before creating seeds or sessions.
            </p>
          ) : repoMode === 'create' ? (
            <div className="grid grid-cols-1 sm:grid-cols-12 gap-2.5">
              {gitBackends.length > 1 && (
                <div className="sm:col-span-4">
                  <select
                    aria-label="Git provider"
                    value={gitBackendId}
                    onChange={(e) => setGitBackendId(e.target.value)}
                    className="w-full h-9 px-3 text-sm font-medium rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700/80 text-zinc-800 dark:text-zinc-200 focus:outline-none focus:border-teal-500 cursor-pointer"
                  >
                    {gitBackends.map((b) => (
                      <option key={b.id} value={b.id}>
                        {b.name}
                      </option>
                    ))}
                  </select>
                </div>
              )}
              <div className={gitBackends.length > 1 ? 'sm:col-span-5' : 'sm:col-span-8'}>
                <div className="relative flex items-center">
                  {selectedGitBackend && (
                    <span className="absolute left-3 text-zinc-400 pointer-events-none">
                      <ProviderIcon
                        type="git"
                        provider={selectedGitBackend.provider || 'github'}
                        size={14}
                      />
                    </span>
                  )}
                  <input
                    type="text"
                    aria-label="New repository name"
                    value={effectiveNewRepoName}
                    onChange={(e) => {
                      setNewRepoNameTouched(true)
                      setNewRepoName(e.target.value)
                    }}
                    placeholder={effectiveSlug || 'new-repo-name (or org/repo)'}
                    className="w-full h-9 pl-8 pr-3 text-sm rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:border-teal-500"
                  />
                </div>
              </div>
              <div className={gitBackends.length > 1 ? 'sm:col-span-3' : 'sm:col-span-4'}>
                <div className="grid grid-cols-2 gap-1 h-9 p-1 rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700/80">
                  <button
                    type="button"
                    onClick={() => setNewRepoPrivate(true)}
                    className={`rounded-lg text-xs font-semibold flex items-center justify-center gap-1 transition cursor-pointer ${
                      newRepoPrivate
                        ? 'bg-teal-500/15 text-teal-700 dark:text-teal-300'
                        : 'text-zinc-500 hover:text-zinc-800 dark:hover:text-zinc-200'
                    }`}
                  >
                    <Lock size={11} />
                    Private
                  </button>
                  <button
                    type="button"
                    onClick={() => setNewRepoPrivate(false)}
                    className={`rounded-lg text-xs font-semibold flex items-center justify-center gap-1 transition cursor-pointer ${
                      !newRepoPrivate
                        ? 'bg-teal-500/15 text-teal-700 dark:text-teal-300'
                        : 'text-zinc-500 hover:text-zinc-800 dark:hover:text-zinc-200'
                    }`}
                  >
                    <Globe size={11} />
                    Public
                  </button>
                </div>
              </div>
            </div>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-12 gap-2.5">
              {gitBackends.length > 1 && (
                <div className="sm:col-span-4">
                  <select
                    aria-label="Git provider"
                    value={gitBackendId}
                    onChange={(e) => {
                      setGitBackendId(e.target.value)
                      setRepoFullName('')
                      setDefaultBranch('main')
                      setUseCustomRepoInput(false)
                    }}
                    className="w-full h-9 px-3 text-sm font-medium rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700/80 text-zinc-800 dark:text-zinc-200 focus:outline-none focus:border-teal-500 cursor-pointer"
                  >
                    {gitBackends.map((b) => (
                      <option key={b.id} value={b.id}>
                        {b.name}
                      </option>
                    ))}
                  </select>
                </div>
              )}
              <div className={gitBackends.length > 1 ? 'sm:col-span-5' : 'sm:col-span-9'}>
                <div className="flex items-center gap-1.5">
                  {availableBackendRepos.length > 0 && !useCustomRepoInput ? (
                    <select
                      aria-label="Repository"
                      value={repoFullName}
                      onChange={(e) => {
                        const val = e.target.value
                        if (val === '__custom__') {
                          setUseCustomRepoInput(true)
                          setRepoFullName('')
                          return
                        }
                        setRepoFullName(val)
                        autoFillFromRepo(val)
                        const matched = availableBackendRepos.find(
                          (r) => r.full_name === val
                        )
                        if (matched) {
                          setDefaultBranch(matched.default_branch || 'main')
                        }
                      }}
                      className="flex-1 min-w-0 h-9 px-3 text-sm rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 cursor-pointer"
                    >
                      <option value="">Select a repository…</option>
                      {availableBackendRepos.map((r) => (
                        <option key={r.full_name} value={r.full_name}>
                          {r.full_name}
                        </option>
                      ))}
                      <option value="__custom__">Enter owner/repo manually…</option>
                    </select>
                  ) : (
                    <div className="relative flex-1 min-w-0 flex items-center">
                      {selectedGitBackend && (
                        <span className="absolute left-3 text-zinc-400 pointer-events-none">
                          <ProviderIcon
                            type="git"
                            provider={selectedGitBackend.provider || 'github'}
                            size={14}
                          />
                        </span>
                      )}
                      <input
                        type="text"
                        aria-label="Repository"
                        value={repoFullName}
                        onChange={(e) => {
                          setRepoFullName(e.target.value)
                          autoFillFromRepo(e.target.value)
                        }}
                        placeholder="owner/repo"
                        className="w-full h-9 pl-8 pr-3 text-sm rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:border-teal-500"
                      />
                    </div>
                  )}
                  {selectedGitBackend && selectedGitBackend.provider !== 'local' && (
                    <button
                      type="button"
                      onClick={handleSyncBackendRepos}
                      disabled={isSyncingBackendRepos}
                      title="Sync repositories from provider"
                      aria-label="Sync repositories"
                      className="h-9 w-9 shrink-0 inline-flex items-center justify-center rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700/80 text-zinc-500 hover:text-teal-600 dark:hover:text-teal-400 hover:border-teal-500/40 transition cursor-pointer disabled:opacity-50"
                    >
                      <RefreshCw
                        size={13}
                        className={isSyncingBackendRepos ? 'animate-spin' : ''}
                      />
                    </button>
                  )}
                </div>
              </div>
              <div className="sm:col-span-3">
                <div className="relative flex items-center">
                  <GitBranch
                    size={13}
                    className="absolute left-2.5 text-zinc-400 pointer-events-none"
                  />
                  <input
                    type="text"
                    aria-label="Default branch"
                    value={defaultBranch}
                    onChange={(e) => setDefaultBranch(e.target.value)}
                    placeholder="main"
                    className="w-full h-9 pl-7 pr-2.5 text-sm rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:border-teal-500"
                  />
                </div>
              </div>
            </div>
          )}
        </div>
      )}

      {!isEditing && nameAndDescriptionSection}

      {/* Project Environment Preset (Create & Edit) */}
      <div className="flex flex-col gap-2 p-3.5 rounded-xl bg-zinc-50/70 dark:bg-zinc-800/30 border border-zinc-200 dark:border-zinc-700/80">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <label
            htmlFor="project-modal-stack-preset"
            className="text-xs font-semibold text-zinc-700 dark:text-zinc-300 flex items-center gap-1.5"
          >
            <Layers size={13} className="text-teal-600 dark:text-teal-400" />
            <span>Project Environment</span>
          </label>
          {selectedPresetDef.image ? (
            <span className="px-2 py-0.5 rounded-md text-xs font-mono bg-teal-500/10 text-teal-700 dark:text-teal-300 border border-teal-500/25">
              {selectedPresetDef.image}
              {selectedPresetDef.testCommand ? ` · ${selectedPresetDef.testCommand}` : ''}
            </span>
          ) : (
            <span className="text-xs text-zinc-400 dark:text-zinc-500">
              {stackPreset === 'custom'
                ? 'Configure in Project Settings'
                : 'Auto-detected from repo manifests'}
            </span>
          )}
        </div>

        <select
          id="project-modal-stack-preset"
          data-testid="project-stack-preset-select"
          value={stackPreset}
          onChange={(e) => {
            setStackPresetTouched(true)
            setStackPreset(e.target.value as StackPresetId)
          }}
          className="w-full h-10 px-3 text-sm font-medium rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 cursor-pointer"
        >
          {STACK_PRESETS.map((preset) => (
            <option key={preset.id} value={preset.id}>
              {preset.label}
            </option>
          ))}
        </select>

        {selectedPresetDef.requiresCustomRunnerToolchain && (
          <p className="text-xs text-zinc-500 dark:text-zinc-400 leading-relaxed">
            For 5-stage agent runs that compile in-container, Project Settings provides a reproducible Custom Runner Dockerfile generator.
          </p>
        )}

        {selectedPresetDef.callout && (
          <div className="p-2.5 rounded-lg bg-amber-500/10 border border-amber-500/30 text-xs text-amber-800 dark:text-amber-300 leading-relaxed">
            {selectedPresetDef.callout}
          </div>
        )}
      </div>

      {/* Collapsible Advanced Options (Tags, Visibility, Budget, Stage Agents) */}
      <div className="rounded-xl border border-zinc-200/80 dark:border-zinc-700/80 bg-zinc-50/40 dark:bg-zinc-900/30 overflow-hidden">
        <button
          type="button"
          data-testid="project-modal-advanced-toggle"
          aria-expanded={showAdvanced}
          onClick={() => setShowAdvanced((v) => !v)}
          className="w-full px-3.5 py-2.5 flex items-center justify-between gap-2 text-left hover:bg-zinc-100/70 dark:hover:bg-zinc-800/40 transition cursor-pointer"
        >
          <span className="inline-flex items-center gap-2 text-xs font-semibold text-zinc-700 dark:text-zinc-300">
            {showAdvanced ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
            <SlidersHorizontal size={13} className="text-zinc-400" />
            <span>Advanced options</span>
          </span>
          <span className="text-xs text-zinc-500 dark:text-zinc-400 truncate">
            {advancedSummary}
          </span>
        </button>

        {showAdvanced && (
          <div className="px-4 pb-4 pt-3 border-t border-zinc-200/70 dark:border-zinc-700/70 flex flex-col gap-4">
            {/* Tags */}
            <div className="flex flex-col gap-1.5">
              <label className="text-xs font-semibold text-zinc-700 dark:text-zinc-300">
                {t('modals.project.tagsLabel')}
              </label>
              <input
                type="text"
                value={tagsInput}
                onChange={(e) => setTagsInput(e.target.value)}
                placeholder={t('modals.project.tagsPlaceholder')}
                className="w-full h-9 px-3 text-sm rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:ring-2 focus:ring-teal-500/30 focus:border-teal-500"
              />
            </div>

            {/* Visibility & Monthly Budget */}
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 items-start">
              <div className="flex flex-col gap-1.5">
                <div className="h-5 flex items-center">
                  <label className="text-xs font-semibold text-zinc-700 dark:text-zinc-300">
                    {t('modals.project.visibilityLabel')}
                  </label>
                </div>
                <SegmentedControl<ProjectVisibility>
                  ariaLabel={t('modals.project.visibilityLabel')}
                  selectedId={visibility}
                  onSelect={setVisibility}
                  className="w-full h-10"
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

              <div className="flex flex-col gap-1.5">
                <div className="h-5 flex items-center justify-between">
                  <label className="text-xs font-semibold text-zinc-700 dark:text-zinc-300">
                    {t('modals.project.budgetLabel')}
                  </label>
                  {monthlyBudget.trim() !== '' ? (
                    <button
                      type="button"
                      onClick={() => setMonthlyBudget('')}
                      className="inline-flex items-center gap-1 text-xs font-semibold text-teal-600 dark:text-teal-400 hover:underline cursor-pointer"
                    >
                      <RotateCcw size={11} />
                      <span>{t('modals.project.budgetReset')}</span>
                    </button>
                  ) : (
                    <span className="text-xs text-zinc-400">
                      ${orgDefaultBudget} {t('modals.project.budgetOrgDefault')}
                    </span>
                  )}
                </div>
                <div className="relative flex items-center">
                  <span className="absolute left-3.5 text-xs font-semibold text-zinc-400 pointer-events-none">
                    $
                  </span>
                  <input
                    type="number"
                    min="0"
                    step="1"
                    value={monthlyBudget}
                    onChange={(e) => setMonthlyBudget(e.target.value)}
                    placeholder={`${orgDefaultBudget} (${t('modals.project.budgetOrgDefault')})`}
                    className="w-full h-10 pl-7 pr-12 text-sm rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:ring-2 focus:ring-teal-500/30 focus:border-teal-500"
                  />
                  <span className="absolute right-3 text-xs text-zinc-400 pointer-events-none">
                    / mo
                  </span>
                </div>
              </div>
            </div>

            {/* Stage Agents (Create mode only — preset to org defaults) */}
            {!isEditing && (
              <div className="flex flex-col gap-2.5 pt-2 border-t border-zinc-200/70 dark:border-zinc-700/70">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2 flex-wrap">
                    <label className="text-xs font-semibold text-zinc-700 dark:text-zinc-300">
                      Stage Agents
                    </label>
                    {customizedStages.length > 0 ? (
                      <span className="px-2 py-0.5 rounded-md text-xs font-semibold bg-teal-500/15 text-teal-700 dark:text-teal-300 border border-teal-500/25">
                        {customizedStages.length === 1
                          ? '1 stage customized'
                          : `${customizedStages.length} stages customized`}
                      </span>
                    ) : (
                      <span className="px-2 py-0.5 rounded-md text-xs font-medium bg-zinc-200/70 dark:bg-zinc-800 text-zinc-600 dark:text-zinc-400">
                        Org default policy
                      </span>
                    )}
                  </div>

                  {customizedStages.length > 0 && (
                    <button
                      type="button"
                      onClick={handleResetStageAgents}
                      className="inline-flex items-center gap-1 text-xs font-semibold text-teal-600 dark:text-teal-400 hover:underline cursor-pointer"
                    >
                      <RotateCcw size={11} />
                      <span>Reset to org defaults</span>
                    </button>
                  )}
                </div>

                <div className="flex flex-col gap-1.5">
                  {ORDERED_STAGES.map((stage) => {
                    const meta = STAGE_METADATA[stage]
                    const selectedVal = stageSelections[stage] ?? ''
                    const orgDefaultVal = orgDefaultByStage[stage] ?? ''
                    const isCustomized = selectedVal !== orgDefaultVal
                    const isSkipped = selectedVal === '__skip__'
                    const stageSpecificAgents = filterStageAgentsForStage(
                      stageAgents,
                      stage,
                      [selectedVal, orgDefaultVal]
                    )

                    return (
                      <div
                        key={stage}
                        className={`flex items-center justify-between gap-3 px-2.5 py-1.5 rounded-lg bg-white dark:bg-zinc-900 border transition ${
                          isCustomized
                            ? 'border-teal-500/45 dark:border-teal-500/45'
                            : 'border-zinc-200/80 dark:border-zinc-700/70'
                        } ${isSkipped ? 'opacity-65' : ''}`}
                      >
                        <div className="flex items-center gap-2 min-w-[125px] sm:min-w-[145px] shrink-0">
                          <span className="w-5 h-5 rounded-md bg-zinc-100 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700/80 font-mono text-xs font-bold text-zinc-500 dark:text-zinc-400 flex items-center justify-center shrink-0">
                            {meta.stepNumber}
                          </span>
                          <StageBadge stage={stage} />
                          {meta.isRequired && (
                            <span
                              title="Required stage"
                              className="text-zinc-400 dark:text-zinc-500"
                            >
                              <Lock size={10} />
                            </span>
                          )}
                        </div>

                        <div className="flex-1 min-w-0 flex items-center gap-1.5">
                          <div className="relative flex-1 min-w-0 flex items-center">
                            <span className="absolute left-2.5 text-zinc-400 pointer-events-none">
                              {isSkipped ? <Ban size={13} /> : <Bot size={13} />}
                            </span>
                            <select
                              aria-label={`${meta.label} stage agent`}
                              value={selectedVal}
                              onChange={(e) =>
                                handleStageSelectionChange(stage, e.target.value)
                              }
                              className="w-full h-8 pl-7 pr-6 text-xs font-medium rounded-lg bg-zinc-50 dark:bg-zinc-800/70 border border-zinc-200 dark:border-zinc-700/80 text-zinc-800 dark:text-zinc-200 focus:outline-none focus:border-teal-500 cursor-pointer truncate"
                            >
                              {(orgDefaultVal === '' || selectedVal === '') && (
                                <option value="">
                                  No agent assigned
                                  {orgDefaultVal === '' ? ' (Org default)' : ''}
                                </option>
                              )}
                              {stageSpecificAgents.map((agent) => (
                                <option key={agent.id} value={agent.id}>
                                  {agent.name} (@{agent.handle})
                                  {agent.model ? ` · ${agent.model}` : ''}
                                  {!agent.enabled ? ' [Paused]' : ''}
                                  {orgDefaultVal === agent.id ? ' (Org default)' : ''}
                                </option>
                              ))}
                              {!meta.isRequired && (
                                <option value="__skip__">
                                  Skip stage (disabled)
                                  {orgDefaultVal === '__skip__' ? ' (Org default)' : ''}
                                </option>
                              )}
                            </select>
                          </div>

                          {isCustomized && (
                            <button
                              type="button"
                              onClick={() =>
                                handleStageSelectionChange(stage, orgDefaultVal)
                              }
                              title="Reset stage to organization default"
                              className="p-1.5 rounded-md text-teal-600 dark:text-teal-400 hover:bg-teal-500/10 transition cursor-pointer shrink-0"
                            >
                              <RotateCcw size={12} />
                            </button>
                          )}
                        </div>
                      </div>
                    )
                  })}
                </div>
              </div>
            )}
          </div>
        )}
      </div>

      {/* Footer */}
      <div className="flex items-center justify-end gap-2.5 pt-4 border-t border-zinc-200 dark:border-zinc-700/80">
        <Button
          type="button"
          variant="secondary"
          size="md"
          onClick={onClose}
          isDisabled={isSubmitting}
          className="rounded-xl font-semibold cursor-pointer"
        >
          {t('common.cancel')}
        </Button>
        <Button
          type="submit"
          variant="primary"
          size="md"
          isDisabled={isSubmitting || !name.trim()}
          className="rounded-xl font-semibold shadow-md shadow-teal-600/20 cursor-pointer"
        >
          {isSubmitting
            ? repoMode === 'create'
              ? 'Creating repo & project...'
              : repoMode === 'local'
                ? 'Initializing local Git & project...'
                : 'Saving...'
            : isEditing
              ? t('modals.project.saveButton')
              : t('modals.project.createButton')}
        </Button>
      </div>
    </form>
  )
}

export const ProjectModal: React.FC<ProjectModalProps> = ({
  isOpen,
  onClose,
  project = null,
  initialRepoMode,
  onSaved,
}) => {
  const { t } = useTranslation()

  return (
    <Modal
      isOpen={isOpen}
      onClose={onClose}
      title={
        project ? t('modals.project.editTitle') : t('modals.project.createTitle')
      }
      size="4xl"
    >
      <ProjectModalForm
        key={`${project?.id || 'create'}:${initialRepoMode || 'default'}`}
        onClose={onClose}
        project={project}
        initialRepoMode={initialRepoMode}
        onSaved={onSaved}
      />
    </Modal>
  )
}
