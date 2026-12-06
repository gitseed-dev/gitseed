import React, { useEffect, useMemo, useRef, useState } from 'react'
import {
  ArrowRight,
  BookOpen,
  CalendarClock,
  Check,
  ChevronDown,
  Clock,
  Loader2,
  Plus,
  ShieldCheck,
  Sparkles,
  Trash2,
} from 'lucide-react'
import { Button } from '@heroui/react'
import { useQueryClient } from '@tanstack/react-query'
import { api, ApiError } from '../../api/client'
import { VIEWS } from '../../constants'
import { Modal } from '../common/Modal'
import { RuntimeIcon } from '../common/ProviderIcon'
import { SegmentedControl } from '../common/SegmentedControl'
import { ToggleSwitch } from '../common/ToggleSwitch'
import { useAuth } from '../../context/AuthContext'
import { useData } from '../../context/DataContext'
import { canUserContributeToProject } from '../../utils/projects'
import { parseRoutineBooleanInput } from '../../utils/routines'
import type {
  CreateRoutinePayload,
  Routine,
  RoutineGitSeedMCPMode,
  RoutineInputParameter,
  RoutineInputType,
  RoutineOverlapPolicy,
  RoutineSchedulePreview,
  RoutineSeedStartMode,
  RoutineWorkspaceMode,
} from '../../types'

export interface RoutineDrawerProps {
  isOpen: boolean
  onClose: () => void
  routineToEdit?: Routine | null
  defaultProjectId?: string | null
  onSaved?: (routine: Routine) => void
}

type ScheduleTabMode = 'preset' | 'cron' | 'manual'
type PresetCadence = 'hourly' | 'daily' | 'weekdays' | 'weekly' | 'monthly'

interface RoutineTemplatePreset {
  id: string
  label: string
  name: string
  description: string
  workspaceMode: RoutineWorkspaceMode
  gitseedMcpMode: RoutineGitSeedMCPMode
  skipUnchanged: boolean
  cadence: PresetCadence
  hour: string
  minute: string
  prompt: string
}

const ROUTINE_PRESETS: RoutineTemplatePreset[] = [
  {
    id: 'security-audit',
    label: 'Security & CVE Sweep',
    name: 'Nightly Security & Dependency Sweep',
    description: 'Audits lockfiles and recent commits since last green run for vulnerabilities or risky patterns.',
    workspaceMode: 'read_only',
    gitseedMcpMode: 'read_only',
    skipUnchanged: true,
    cadence: 'weekdays',
    hour: '02',
    minute: '00',
    prompt:
      'Inspect changes since `{{last_successful_run_at}}` and audit dependency manifests / lockfiles for high-severity CVEs, hardcoded secrets, or unsafe patterns.\n\nCross-check open Seeds so you do not re-report already tracked issues. Report concrete findings with file paths and draft `proposed_seeds` only when code changes are warranted.',
  },
  {
    id: 'seed-triage',
    label: 'Seed & Failed Run Triager',
    name: 'Morning Failed Seed & Triage Check',
    description: 'Uses GitSeed MCP to inspect blocked/failed Seeds and post root-cause diagnostics.',
    workspaceMode: 'no_repo',
    gitseedMcpMode: 'triage_write',
    skipUnchanged: false,
    cadence: 'weekdays',
    hour: '08',
    minute: '30',
    prompt:
      'Use the GitSeed Control Plane MCP tools (`list_seeds`, `list_runs`, `get_run_logs`) to inspect any Seeds currently in `failed` or `blocked` status.\n\nFor newly failed runs since `{{last_successful_run_at}}`, analyze the failure logs, summarize root causes in your report, and post a concise diagnostic comment on the Seed if helpful.',
  },
  {
    id: 'docs-drift',
    label: 'Docs & Spec Drift Check',
    name: 'Documentation & API Drift Check',
    description: 'Compares recent merged code changes against README, docs/, and OpenAPI contracts.',
    workspaceMode: 'read_only',
    gitseedMcpMode: 'off',
    skipUnchanged: true,
    cadence: 'weekdays',
    hour: '18',
    minute: '00',
    prompt:
      'Compare repository commits since `{{last_successful_run_at}}` against `README.md`, `AGENTS.md`, and `docs/`.\n\nFlag any outdated CLI flags, changed API schemas, or undocumented configuration variables under `findings`.',
  },
  {
    id: 'weekly-digest',
    label: 'Weekly Engineering Digest',
    name: 'Weekly Delivery & Spend Digest',
    description: 'Synthesizes merged Seeds, active work, and project spend over the past 7 days.',
    workspaceMode: 'no_repo',
    gitseedMcpMode: 'read_only',
    skipUnchanged: false,
    cadence: 'weekly',
    hour: '16',
    minute: '00',
    prompt:
      'Generate a concise weekly engineering digest as of `{{date}}`:\n1. Summarize Seeds merged and closed over the past 7 days.\n2. Highlight any Seeds awaiting human approval or blocked.\n3. Note overall run reliability and key accomplishments.',
  },
]

const COMMON_TIMEZONES = [
  'UTC',
  'America/Los_Angeles',
  'America/Denver',
  'America/Chicago',
  'America/New_York',
  'Europe/London',
  'Europe/Berlin',
  'Asia/Tokyo',
  'Asia/Singapore',
  'Australia/Sydney',
]

function detectBrowserTimezone(): string {
  try {
    const tz = Intl.DateTimeFormat().resolvedOptions().timeZone
    return tz || 'UTC'
  } catch {
    return 'UTC'
  }
}

function buildPresetCron(
  cadence: PresetCadence,
  hour: string,
  minute: string,
  weekday: string,
  monthDay: string
): string {
  const m = Math.max(0, Math.min(59, Number(minute) || 0))
  const h = Math.max(0, Math.min(23, Number(hour) || 0))
  switch (cadence) {
    case 'hourly':
      return `${m} * * * *`
    case 'daily':
      return `${m} ${h} * * *`
    case 'weekdays':
      return `${m} ${h} * * 1-5`
    case 'weekly':
      return `${m} ${h} * * ${weekday || '5'}`
    case 'monthly':
      return `${m} ${h} ${Math.max(1, Math.min(28, Number(monthDay) || 1))} * *`
  }
}

export const RoutineDrawer: React.FC<RoutineDrawerProps> = ({
  isOpen,
  onClose,
  routineToEdit,
  defaultProjectId,
  onSaved,
}) => {
  const { user } = useAuth()
  const {
    projects,
    agents,
    skills: availableSkills,
    backends,
    projectMembersByProject,
    setActiveView,
  } = useData()
  const queryClient = useQueryClient()
  const isAdmin = user?.org_role === 'admin'
  const isEditing = Boolean(routineToEdit)

  const writableProjects = useMemo(
    () =>
      projects.filter(
        (p) =>
          !p.archived_at &&
          canUserContributeToProject(user, p, projectMembersByProject[p.id] || [])
      ),
    [projects, user, projectMembersByProject]
  )

  const enabledAgents = useMemo(
    () => agents.filter((a) => !a.archived_at && a.enabled),
    [agents]
  )

  const [selectedPreset, setSelectedPreset] = useState<string | null>(null)
  const [projectId, setProjectId] = useState<string>('')
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [agentId, setAgentId] = useState('')
  const [workspaceMode, setWorkspaceMode] =
    useState<RoutineWorkspaceMode>('read_only')
  const [refBranch, setRefBranch] = useState('')
  const [skipUnchanged, setSkipUnchanged] = useState(false)
  const [gitseedMcpMode, setGitseedMcpMode] =
    useState<RoutineGitSeedMCPMode>('inherit')
  const [seedStartMode, setSeedStartMode] =
    useState<RoutineSeedStartMode>('staged')
  const [maxSeedsPerRun, setMaxSeedsPerRun] = useState(3)
  const [additionalSkills, setAdditionalSkills] = useState<string[]>([])
  const [prompt, setPrompt] = useState('')
  const [inputSchema, setInputSchema] = useState<RoutineInputParameter[]>([])

  // Schedule builder state
  const [scheduleTab, setScheduleTab] = useState<ScheduleTabMode>('preset')
  const [presetCadence, setPresetCadence] = useState<PresetCadence>('weekdays')
  const [presetHour, setPresetHour] = useState('09')
  const [presetMinute, setPresetMinute] = useState('00')
  const [presetWeekday, setPresetWeekday] = useState('1')
  const [presetMonthDay, setPresetMonthDay] = useState('1')
  const [customCron, setCustomCron] = useState('0 9 * * 1-5')
  const [timezone, setTimezone] = useState<string>(() => detectBrowserTimezone())
  const [schedulePreview, setSchedulePreview] =
    useState<RoutineSchedulePreview | null>(null)

  // Guardrails
  const [enabled, setEnabled] = useState(true)
  const [advancedOpen, setAdvancedOpen] = useState(false)
  const [overlapPolicy, setOverlapPolicy] =
    useState<RoutineOverlapPolicy>('skip')
  const [timeoutMinutes, setTimeoutMinutes] = useState(30)
  const [maxCostPerRun, setMaxCostPerRun] = useState('')
  const [autoPauseFailures, setAutoPauseFailures] = useState(5)

  const [isSaving, setIsSaving] = useState(false)
  const [errorMessage, setErrorMessage] = useState<string | null>(null)

  const timezoneOptions = useMemo(() => {
    const detected = detectBrowserTimezone()
    const set = new Set<string>([detected, ...COMMON_TIMEZONES])
    if (timezone) set.add(timezone)
    return Array.from(set)
  }, [timezone])

  const prevOpenKeyRef = useRef<string | null>(null)

  useEffect(() => {
    if (!isOpen) {
      prevOpenKeyRef.current = null
      return
    }
    const openKey = routineToEdit ? `edit:${routineToEdit.id}` : 'create'
    if (prevOpenKeyRef.current === openKey) return
    prevOpenKeyRef.current = openKey

    setErrorMessage(null)
    setAdvancedOpen(false)

    if (routineToEdit) {
      setSelectedPreset(null)
      setProjectId(routineToEdit.project_id || '__org__')
      setName(routineToEdit.name)
      setDescription(routineToEdit.description || '')
      setAgentId(routineToEdit.agent_id)
      setWorkspaceMode(routineToEdit.workspace_mode)
      setRefBranch(routineToEdit.ref || '')
      setSkipUnchanged(routineToEdit.skip_if_repo_unchanged)
      setGitseedMcpMode(routineToEdit.gitseed_mcp_mode)
      setSeedStartMode(routineToEdit.seed_start_mode)
      setMaxSeedsPerRun(routineToEdit.max_seeds_per_run)
      setAdditionalSkills(routineToEdit.additional_skills || [])
      setPrompt(routineToEdit.prompt)
      setInputSchema(routineToEdit.input_schema || [])
      setTimezone(routineToEdit.timezone || 'UTC')
      setEnabled(routineToEdit.enabled)
      setOverlapPolicy(routineToEdit.overlap_policy)
      setTimeoutMinutes(routineToEdit.timeout_minutes)
      setMaxCostPerRun(
        routineToEdit.max_cost_per_run ? String(routineToEdit.max_cost_per_run) : ''
      )
      setAutoPauseFailures(routineToEdit.auto_pause_after_failures)

      if (!routineToEdit.schedule_cron) {
        setScheduleTab('manual')
      } else {
        setScheduleTab('cron')
        setCustomCron(routineToEdit.schedule_cron)
      }
    } else {
      const initialProj =
        defaultProjectId && writableProjects.some((p) => p.id === defaultProjectId)
          ? defaultProjectId
          : writableProjects[0]?.id || (isAdmin ? '__org__' : '')
      setSelectedPreset(null)
      setProjectId(initialProj)
      setName('')
      setDescription('')
      setAgentId(enabledAgents[0]?.id || '')
      setWorkspaceMode(initialProj === '__org__' ? 'no_repo' : 'read_only')
      setRefBranch('')
      setSkipUnchanged(false)
      setGitseedMcpMode('inherit')
      setSeedStartMode('staged')
      setMaxSeedsPerRun(3)
      setAdditionalSkills([])
      setPrompt('')
      setInputSchema([])
      setScheduleTab('preset')
      setPresetCadence('weekdays')
      setPresetHour('09')
      setPresetMinute('00')
      setPresetWeekday('1')
      setPresetMonthDay('1')
      setCustomCron('0 9 * * 1-5')
      setTimezone(detectBrowserTimezone())
      setEnabled(true)
      setOverlapPolicy('skip')
      setTimeoutMinutes(30)
      setMaxCostPerRun('')
      setAutoPauseFailures(5)
    }
  }, [isOpen, routineToEdit, defaultProjectId, writableProjects, enabledAgents, isAdmin])

  useEffect(() => {
    if (!isOpen || isEditing || projectId) return
    const initialProj =
      defaultProjectId && writableProjects.some((p) => p.id === defaultProjectId)
        ? defaultProjectId
        : writableProjects[0]?.id || (isAdmin ? '__org__' : '')
    if (initialProj) {
      setProjectId(initialProj)
      if (initialProj === '__org__') setWorkspaceMode('no_repo')
    }
  }, [isOpen, isEditing, projectId, defaultProjectId, writableProjects, isAdmin])

  useEffect(() => {
    if (!isOpen || isEditing || agentId) return
    if (enabledAgents[0]?.id) {
      setAgentId(enabledAgents[0].id)
    }
  }, [isOpen, isEditing, agentId, enabledAgents])

  const effectiveCron = useMemo(() => {
    if (scheduleTab === 'manual') return null
    if (scheduleTab === 'cron') return customCron.trim() || null
    return buildPresetCron(
      presetCadence,
      presetHour,
      presetMinute,
      presetWeekday,
      presetMonthDay
    )
  }, [
    scheduleTab,
    customCron,
    presetCadence,
    presetHour,
    presetMinute,
    presetWeekday,
    presetMonthDay,
  ])

  useEffect(() => {
    if (!isOpen) return
    let cancelled = false
    const timer = window.setTimeout(async () => {
      try {
        const res = await api.routines.previewSchedule({
          schedule_cron: effectiveCron,
          timezone,
          count: 3,
        })
        if (!cancelled) setSchedulePreview(res)
      } catch {
        if (!cancelled) setSchedulePreview(null)
      }
    }, 200)
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [isOpen, effectiveCron, timezone])

  const selectedAgentObj = useMemo(
    () => agents.find((a) => a.id === agentId) || null,
    [agents, agentId]
  )

  const agentHasGitSeedMcp = useMemo(() => {
    if (!selectedAgentObj) return false
    const gsBackend = backends.find(
      (b) => b.type === 'tools' && b.provider === 'gitseed-mcp'
    )
    const rawTools = selectedAgentObj.tools || []
    return Boolean(
      rawTools.includes('gitseed-mcp') ||
        (gsBackend &&
          (rawTools.includes(gsBackend.id) || rawTools.includes(gsBackend.name)))
    )
  }, [selectedAgentObj, backends])

  const showSeedStartControl =
    gitseedMcpMode === 'triage_write' ||
    (gitseedMcpMode === 'inherit' && agentHasGitSeedMcp)

  const applyPreset = (tpl: RoutineTemplatePreset) => {
    if (selectedPreset === tpl.id) {
      setSelectedPreset(null)
      return
    }
    setSelectedPreset(tpl.id)
    setName(tpl.name)
    setDescription(tpl.description)
    if (projectId !== '__org__') {
      setWorkspaceMode(tpl.workspaceMode)
    }
    setGitseedMcpMode(tpl.gitseedMcpMode)
    setSkipUnchanged(tpl.skipUnchanged)
    setScheduleTab('preset')
    setPresetCadence(tpl.cadence)
    setPresetHour(tpl.hour)
    setPresetMinute(tpl.minute)
    setPrompt(tpl.prompt)
  }

  const addInputParam = () => {
    const idx = inputSchema.length + 1
    setInputSchema((prev) => [
      ...prev,
      {
        key: `param_${idx}`,
        label: `Parameter ${idx}`,
        type: 'text',
        default: '',
        required: false,
      },
    ])
  }

  const updateInputParam = (
    index: number,
    patch: Partial<RoutineInputParameter>
  ) => {
    setInputSchema((prev) =>
      prev.map((item, i) => (i === index ? { ...item, ...patch } : item))
    )
  }

  const removeInputParam = (index: number) => {
    setInputSchema((prev) => prev.filter((_, i) => i !== index))
  }

  const insertPromptToken = (token: string) => {
    setPrompt((prev) => (prev ? `${prev} ${token}` : token))
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!name.trim()) {
      setErrorMessage('Routine name is required.')
      return
    }
    if (!agentId) {
      setErrorMessage('Select an Agent to execute this routine.')
      return
    }
    if (!prompt.trim()) {
      setErrorMessage('Routine objective / prompt instructions are required.')
      return
    }
    const normalizedInputs: RoutineInputParameter[] = []
    const seenKeys = new Set<string>()
    for (const param of inputSchema) {
      const k = param.key.trim()
      const lbl = param.label.trim()
      if (!/^[a-zA-Z][a-zA-Z0-9_]{0,63}$/.test(k)) {
        setErrorMessage(
          `Input parameter key "${k || '(empty)'}" must start with a letter and contain only letters, numbers, or underscores.`
        )
        return
      }
      if (seenKeys.has(k)) {
        setErrorMessage(`Duplicate input parameter key "${k}".`)
        return
      }
      seenKeys.add(k)
      if (!lbl) {
        setErrorMessage(`Display label is required for input parameter "${k}".`)
        return
      }
      let normDefault: RoutineInputParameter['default'] = param.default
      if (param.type === 'boolean') {
        normDefault = parseRoutineBooleanInput(param.default)
      } else if (param.type === 'number') {
        const rawStr = String(param.default ?? '').trim()
        if (!rawStr) {
          normDefault = null
        } else {
          const num = Number(rawStr)
          if (!Number.isFinite(num)) {
            setErrorMessage(`Default value for "${k}" must be a valid number.`)
            return
          }
          normDefault = num
        }
      } else if (typeof param.default === 'string') {
        normDefault = param.default
      }
      normalizedInputs.push({
        ...param,
        key: k,
        label: lbl,
        default: normDefault,
      })
    }

    setIsSaving(true)
    setErrorMessage(null)
    try {
      const resolvedProjId = projectId === '__org__' ? null : projectId || null
      const effWsMode: RoutineWorkspaceMode =
        resolvedProjId === null ? 'no_repo' : workspaceMode
      const payload: CreateRoutinePayload = {
        project_id: resolvedProjId,
        name: name.trim(),
        description: description.trim(),
        enabled,
        agent_id: agentId,
        additional_skills: additionalSkills,
        gitseed_mcp_mode: gitseedMcpMode,
        seed_start_mode: seedStartMode,
        max_seeds_per_run: maxSeedsPerRun,
        workspace_mode: effWsMode,
        ref: effWsMode !== 'no_repo' && refBranch.trim() ? refBranch.trim() : null,
        skip_if_repo_unchanged: effWsMode !== 'no_repo' ? skipUnchanged : false,
        prompt: prompt.trim(),
        input_schema: normalizedInputs,
        schedule_cron: effectiveCron,
        timezone,
        overlap_policy: overlapPolicy,
        timeout_minutes: timeoutMinutes,
        max_cost_per_run: maxCostPerRun.trim() ? Number(maxCostPerRun) : null,
        auto_pause_after_failures: autoPauseFailures,
      }

      const saved = routineToEdit
        ? await api.routines.update(routineToEdit.id, payload)
        : await api.routines.create(payload)

      await queryClient.invalidateQueries({ queryKey: ['routines'] })
      onSaved?.(saved)
      onClose()
    } catch (err) {
      setErrorMessage(
        err instanceof ApiError ? err.detail : 'Failed to save routine'
      )
    } finally {
      setIsSaving(false)
    }
  }

  return (
    <Modal
      isOpen={isOpen}
      onClose={onClose}
      size="4xl"
      title={
        <div className="flex items-center gap-2.5 min-w-0">
          <CalendarClock size={18} className="text-teal-500 shrink-0" />
          <span className="truncate">
            {isEditing ? `Edit Routine · ${routineToEdit?.name}` : 'New Routine'}
          </span>
        </div>
      }
    >
      <form onSubmit={handleSubmit} className="flex flex-col gap-5">
        {errorMessage && (
          <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-xs text-rose-600 dark:text-rose-400 font-medium">
            {errorMessage}
          </div>
        )}

        {/* Quick-Start Presets */}
        {!isEditing && (
          <div>
            <div className="flex items-center justify-between mb-2">
              <span className="text-xs font-bold uppercase tracking-wider text-zinc-500 dark:text-zinc-400 inline-flex items-center gap-1.5">
                <Sparkles size={12} className="text-teal-500" />
                <span>Starter Templates</span>
                <span className="font-normal lowercase text-zinc-400">
                  (optional)
                </span>
              </span>
            </div>
            <div className="flex items-center gap-2 flex-wrap">
              {ROUTINE_PRESETS.map((tpl) => {
                const active = selectedPreset === tpl.id
                return (
                  <button
                    key={tpl.id}
                    type="button"
                    onClick={() => applyPreset(tpl)}
                    className={`px-3 py-1.5 rounded-xl text-xs font-semibold border transition cursor-pointer ${
                      active
                        ? 'border-teal-500 bg-teal-500/10 text-teal-700 dark:text-teal-300 shadow-2xs'
                        : 'border-zinc-200 dark:border-zinc-700/80 bg-zinc-50 dark:bg-zinc-800/60 text-zinc-600 dark:text-zinc-300 hover:border-zinc-300 dark:hover:border-zinc-600'
                    }`}
                  >
                    {tpl.label}
                  </button>
                )
              })}
            </div>
          </div>
        )}

        {/* Scope & Name */}
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div className="flex flex-col gap-1.5">
            <label className="text-xs font-bold uppercase tracking-wider text-zinc-500 dark:text-zinc-400">
              Name <span className="text-rose-500">*</span>
            </label>
            <input
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g. Nightly Security Sweep"
              className="w-full px-3.5 py-2.5 text-sm rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:ring-2 focus:ring-teal-500/30 focus:border-teal-500"
            />
          </div>

          <div className="flex flex-col gap-1.5">
            <label className="text-xs font-bold uppercase tracking-wider text-zinc-500 dark:text-zinc-400">
              Scope / Project
            </label>
            <select
              disabled={isEditing}
              value={projectId}
              onChange={(e) => {
                const next = e.target.value
                setProjectId(next)
                if (next === '__org__') setWorkspaceMode('no_repo')
              }}
              className="w-full h-[42px] px-3.5 text-sm font-medium rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 focus:outline-none focus:ring-2 focus:ring-teal-500/30 focus:border-teal-500 disabled:opacity-60 cursor-pointer"
            >
              {writableProjects.map((p) => (
                <option key={p.id} value={p.id}>
                  Project · {p.name}
                </option>
              ))}
              {isAdmin && (
                <option value="__org__">
                  Organization-Wide (No Repository)
                </option>
              )}
            </select>
          </div>
        </div>

        <div className="flex flex-col gap-1.5">
          <label className="text-xs font-bold uppercase tracking-wider text-zinc-500 dark:text-zinc-400">
            Description
          </label>
          <input
            type="text"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Concise summary shown in the Routines table..."
            className="w-full px-3.5 py-2.5 text-sm rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:ring-2 focus:ring-teal-500/30 focus:border-teal-500"
          />
        </div>

        {/* Workspace Access & Agent / MCP Capabilities */}
        <div className="p-4 rounded-xl bg-zinc-50/70 dark:bg-zinc-800/30 border border-zinc-200 dark:border-zinc-700/80 flex flex-col gap-4">
          {projectId !== '__org__' && (
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div>
                <div className="text-xs font-semibold text-zinc-800 dark:text-zinc-200">
                  Repository Access Mode
                </div>
                <p className="text-xs text-zinc-500 dark:text-zinc-400">
                  Read-only clones your repo safely without Git push credentials.
                </p>
              </div>
              <SegmentedControl<RoutineWorkspaceMode>
                selectedId={workspaceMode}
                onSelect={setWorkspaceMode}
                items={[
                  { id: 'read_only', label: 'Read-Only Repo' },
                  { id: 'no_repo', label: 'No Repo' },
                  { id: 'branch_pr', label: 'Branch & PR' },
                ]}
              />
            </div>
          )}

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
            <div>
              <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1.5">
                Assigned Agent <span className="text-rose-500">*</span>
              </label>
              <select
                value={agentId}
                onChange={(e) => setAgentId(e.target.value)}
                className="w-full h-9 px-3 text-sm rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 cursor-pointer"
              >
                {enabledAgents.map((a) => (
                  <option key={a.id} value={a.id}>
                    @{a.handle} · {a.name} ({a.runtime})
                  </option>
                ))}
              </select>
              {selectedAgentObj && (
                <div className="mt-1.5 flex items-center gap-2 text-xs text-zinc-500 dark:text-zinc-400">
                  <RuntimeIcon runtime={selectedAgentObj.runtime} size={12} />
                  <span>Model: {selectedAgentObj.model}</span>
                  <span>·</span>
                  <span>{selectedAgentObj.skills.length} skills</span>
                  <span>·</span>
                  <span>{selectedAgentObj.tools.length} MCP tools</span>
                </div>
              )}
            </div>

            <div>
              <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1.5">
                GitSeed Control Plane MCP
              </label>
              <select
                value={gitseedMcpMode}
                onChange={(e) =>
                  setGitseedMcpMode(e.target.value as RoutineGitSeedMCPMode)
                }
                className="w-full h-9 px-3 text-sm rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 cursor-pointer"
              >
                <option value="inherit">
                  Inherit from Agent ({agentHasGitSeedMcp ? 'Enabled' : 'Off'})
                </option>
                <option value="off">Off (Code / External MCP only)</option>
                <option value="read_only">
                  Read-Only (Inspect Seeds, Runs & Activity)
                </option>
                <option value="triage_write">
                  Triage & Seed Actions (Comment, Close & Plant Seeds)
                </option>
              </select>
              <p className="mt-1.5 text-xs text-zinc-500 dark:text-zinc-400 inline-flex items-center gap-1">
                <ShieldCheck size={12} className="text-teal-500 shrink-0" />
                <span>Ephemeral project-scoped token; stage gates stay human-only.</span>
              </p>
            </div>
          </div>

          {showSeedStartControl && (
            <div className="pt-2 border-t border-zinc-200/70 dark:border-zinc-700/60 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div>
                <div className="text-xs font-semibold text-zinc-800 dark:text-zinc-200">
                  When Routine Plants a Seed
                </div>
                <p className="text-xs text-zinc-500 dark:text-zinc-400">
                  Enforced server-side on any Seed created by this routine.
                </p>
              </div>
              <SegmentedControl<RoutineSeedStartMode>
                selectedId={seedStartMode}
                onSelect={setSeedStartMode}
                items={[
                  { id: 'staged', label: 'Stage for Review' },
                  { id: 'auto_start', label: 'Auto-Start' },
                  { id: 'inherit_project', label: 'Project Default' },
                ]}
              />
            </div>
          )}
        </div>

        {/* Prompt & Parameterized Inputs */}
        <div className="flex flex-col gap-1.5">
          <div className="flex items-center justify-between gap-2 flex-wrap">
            <label className="text-xs font-bold uppercase tracking-wider text-zinc-500 dark:text-zinc-400">
              Routine Instructions / Objective <span className="text-rose-500">*</span>
            </label>
            <div className="flex items-center gap-1.5 flex-wrap">
              {[
                '{{date}}',
                '{{last_successful_run_at}}',
                '{{project.slug}}',
              ].map((tok) => (
                <button
                  key={tok}
                  type="button"
                  onClick={() => insertPromptToken(tok)}
                  className="px-2 py-0.5 rounded-md bg-zinc-100 dark:bg-zinc-800 hover:bg-teal-500/10 text-xs font-mono text-zinc-600 dark:text-zinc-300 border border-zinc-200 dark:border-zinc-700 cursor-pointer transition"
                >
                  +{tok}
                </button>
              ))}
            </div>
          </div>
          <textarea
            rows={5}
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            placeholder="Describe what the agent should inspect, verify, or synthesize on each run..."
            className="w-full px-3.5 py-2.5 text-sm leading-relaxed rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:ring-2 focus:ring-teal-500/30 focus:border-teal-500 resize-y"
          />
          <p className="text-xs text-zinc-500 dark:text-zinc-400">
            Files written to <code className="font-mono text-zinc-700 dark:text-zinc-300">/workspace/.gitseed/artifacts/</code> (e.g. HTML dashboards, CSV/JSON exports, charts) are attached to each run for preview and download.
          </p>
        </div>

        {/* Optional Input Schema Builder */}
        <div className="flex flex-col gap-2">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold uppercase tracking-wider text-zinc-500 dark:text-zinc-400">
              Input Parameters{' '}
              <span className="font-normal lowercase text-zinc-400">
                (optional defaults, editable on "Run Now")
              </span>
            </span>
            <button
              type="button"
              onClick={addInputParam}
              className="inline-flex items-center gap-1 text-xs font-semibold text-teal-600 dark:text-teal-400 hover:underline cursor-pointer"
            >
              <Plus size={12} />
              <span>Add Parameter</span>
            </button>
          </div>
          {inputSchema.map((param, idx) => (
            <div
              key={idx}
              className="grid grid-cols-1 sm:grid-cols-12 gap-2 p-2.5 rounded-xl bg-zinc-50 dark:bg-zinc-800/50 border border-zinc-200 dark:border-zinc-700/80 items-center"
            >
              <input
                type="text"
                value={param.key}
                onChange={(e) =>
                  updateInputParam(idx, {
                    key: e.target.value.replace(/[^a-zA-Z0-9_]/g, ''),
                  })
                }
                placeholder="key"
                className="sm:col-span-3 h-9 px-2.5 rounded-lg bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700 text-xs font-mono text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500"
              />
              <input
                type="text"
                value={param.label}
                onChange={(e) => updateInputParam(idx, { label: e.target.value })}
                placeholder="Display label"
                className="sm:col-span-3 h-9 px-2.5 rounded-lg bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700 text-sm text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500"
              />
              <select
                value={param.type}
                onChange={(e) => {
                  const nextType = e.target.value as RoutineInputType
                  updateInputParam(idx, {
                    type: nextType,
                    default:
                      nextType === 'boolean'
                        ? parseRoutineBooleanInput(param.default)
                        : nextType === 'number'
                          ? ''
                          : String(param.default ?? ''),
                  })
                }}
                className="sm:col-span-2 h-9 px-2 rounded-lg bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700 text-sm text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 cursor-pointer"
              >
                <option value="text">Text</option>
                <option value="number">Number</option>
                <option value="boolean">Boolean</option>
              </select>
              {param.type === 'boolean' ? (
                <select
                  value={parseRoutineBooleanInput(param.default) ? 'true' : 'false'}
                  onChange={(e) =>
                    updateInputParam(idx, { default: e.target.value === 'true' })
                  }
                  className="sm:col-span-3 h-9 px-2.5 rounded-lg bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700 text-sm text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 cursor-pointer"
                >
                  <option value="false">Default: false</option>
                  <option value="true">Default: true</option>
                </select>
              ) : (
                <input
                  type={param.type === 'number' ? 'number' : 'text'}
                  step={param.type === 'number' ? 'any' : undefined}
                  value={String(param.default ?? '')}
                  onChange={(e) => updateInputParam(idx, { default: e.target.value })}
                  placeholder="Default value"
                  className="sm:col-span-3 h-9 px-2.5 rounded-lg bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700 text-sm text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500"
                />
              )}
              <button
                type="button"
                onClick={() => removeInputParam(idx)}
                aria-label="Remove parameter"
                className="sm:col-span-1 h-9 flex items-center justify-center rounded-lg text-zinc-400 hover:text-rose-500 cursor-pointer"
              >
                <Trash2 size={14} />
              </button>
            </div>
          ))}
        </div>

        {/* Schedule Builder + Live Preview */}
        <div className="p-4 rounded-xl bg-zinc-50/70 dark:bg-zinc-800/30 border border-zinc-200 dark:border-zinc-700/80 flex flex-col gap-3.5">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
            <span className="text-xs font-semibold text-zinc-800 dark:text-zinc-200 inline-flex items-center gap-1.5">
              <Clock size={14} className="text-teal-500" />
              <span>Schedule & Cadence</span>
            </span>
            <SegmentedControl<ScheduleTabMode>
              selectedId={scheduleTab}
              onSelect={setScheduleTab}
              items={[
                { id: 'preset', label: 'Visual Preset' },
                { id: 'cron', label: 'Custom Cron' },
                { id: 'manual', label: 'On-Demand Only' },
              ]}
            />
          </div>

          {scheduleTab === 'preset' && (
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              <div>
                <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1.5">
                  Frequency
                </label>
                <select
                  value={presetCadence}
                  onChange={(e) =>
                    setPresetCadence(e.target.value as PresetCadence)
                  }
                  className="w-full h-9 px-2.5 rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700 text-sm text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 cursor-pointer"
                >
                  <option value="hourly">Hourly</option>
                  <option value="daily">Daily</option>
                  <option value="weekdays">Weekdays (Mon–Fri)</option>
                  <option value="weekly">Weekly</option>
                  <option value="monthly">Monthly</option>
                </select>
              </div>

              {presetCadence === 'weekly' && (
                <div>
                  <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1.5">
                    Day of Week
                  </label>
                  <select
                    value={presetWeekday}
                    onChange={(e) => setPresetWeekday(e.target.value)}
                    className="w-full h-9 px-2.5 rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700 text-sm text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 cursor-pointer"
                  >
                    <option value="1">Monday</option>
                    <option value="2">Tuesday</option>
                    <option value="3">Wednesday</option>
                    <option value="4">Thursday</option>
                    <option value="5">Friday</option>
                    <option value="6">Saturday</option>
                    <option value="0">Sunday</option>
                  </select>
                </div>
              )}

              {presetCadence === 'monthly' && (
                <div>
                  <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1.5">
                    Day of Month
                  </label>
                  <input
                    type="number"
                    min={1}
                    max={28}
                    value={presetMonthDay}
                    onChange={(e) => setPresetMonthDay(e.target.value)}
                    className="w-full h-9 px-2.5 rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700 text-sm text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500"
                  />
                </div>
              )}

              {presetCadence !== 'hourly' && (
                <div>
                  <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1.5">
                    Hour (00–23)
                  </label>
                  <input
                    type="number"
                    min={0}
                    max={23}
                    value={presetHour}
                    onChange={(e) => setPresetHour(e.target.value)}
                    className="w-full h-9 px-2.5 rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700 text-sm tabular-nums text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500"
                  />
                </div>
              )}

              <div>
                <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1.5">
                  Minute (00–59)
                </label>
                <input
                  type="number"
                  min={0}
                  max={59}
                  value={presetMinute}
                  onChange={(e) => setPresetMinute(e.target.value)}
                  className="w-full h-9 px-2.5 rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700 text-sm tabular-nums text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500"
                />
              </div>

              <div>
                <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1.5">
                  Timezone
                </label>
                <select
                  value={timezone}
                  onChange={(e) => setTimezone(e.target.value)}
                  className="w-full h-9 px-2.5 rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700 text-sm text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 cursor-pointer"
                >
                  {timezoneOptions.map((tz) => (
                    <option key={tz} value={tz}>
                      {tz}
                    </option>
                  ))}
                </select>
              </div>
            </div>
          )}

          {scheduleTab === 'cron' && (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1.5">
                  5-Field Cron Expression
                </label>
                <input
                  type="text"
                  value={customCron}
                  onChange={(e) => setCustomCron(e.target.value)}
                  placeholder="0 9 * * 1-5"
                  className="w-full h-9 px-3 rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700 text-sm font-mono text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1.5">
                  Timezone
                </label>
                <select
                  value={timezone}
                  onChange={(e) => setTimezone(e.target.value)}
                  className="w-full h-9 px-2.5 rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700 text-sm text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 cursor-pointer"
                >
                  {timezoneOptions.map((tz) => (
                    <option key={tz} value={tz}>
                      {tz}
                    </option>
                  ))}
                </select>
              </div>
            </div>
          )}

          {schedulePreview && (
            <div
              className={`px-3.5 py-2.5 rounded-xl border text-xs ${
                schedulePreview.valid
                  ? 'bg-teal-500/5 border-teal-500/25 text-zinc-700 dark:text-zinc-200'
                  : 'bg-rose-500/10 border-rose-500/30 text-rose-600 dark:text-rose-300'
              }`}
            >
              {schedulePreview.valid ? (
                <div className="flex flex-col gap-1">
                  <div className="font-semibold text-teal-700 dark:text-teal-300">
                    {schedulePreview.summary}
                  </div>
                  {schedulePreview.next_runs_local.length > 0 && (
                    <div className="text-xs text-zinc-500 dark:text-zinc-400">
                      Next runs: {schedulePreview.next_runs_local.join('  ·  ')}
                    </div>
                  )}
                </div>
              ) : (
                <span>{schedulePreview.error || 'Invalid cron schedule'}</span>
              )}
            </div>
          )}
        </div>

        {/* Collapsible Advanced Guardrails */}
        <div className="rounded-xl border border-zinc-200 dark:border-zinc-700/80 overflow-hidden">
          <button
            type="button"
            onClick={() => setAdvancedOpen((prev) => !prev)}
            className="w-full px-4 py-2.5 bg-zinc-50/70 dark:bg-zinc-800/30 flex items-center justify-between text-xs font-semibold text-zinc-700 dark:text-zinc-300 cursor-pointer"
          >
            <span className="inline-flex items-center gap-2">
              <span>Guardrails, Idle-Repo Optimization & Extra Skills</span>
              {additionalSkills.length > 0 && (
                <span className="px-1.5 py-0.5 rounded bg-teal-500/10 text-teal-700 dark:text-teal-300 font-semibold">
                  {additionalSkills.length} extra skill{additionalSkills.length === 1 ? '' : 's'}
                </span>
              )}
            </span>
            <ChevronDown
              size={15}
              className={`text-zinc-400 transition-transform ${
                advancedOpen ? 'rotate-180' : ''
              }`}
            />
          </button>

          {advancedOpen && (
            <div className="p-4 flex flex-col gap-4 border-t border-zinc-200 dark:border-zinc-700/80 bg-white dark:bg-zinc-900/50">
              {projectId !== '__org__' && workspaceMode !== 'no_repo' && (
                <div className="flex items-center justify-between gap-3">
                  <div>
                    <div className="text-xs font-semibold text-zinc-800 dark:text-zinc-200">
                      Skip Scheduled Run if Repository Unchanged
                    </div>
                    <p className="text-xs text-zinc-500 dark:text-zinc-400">
                      Short-circuits at $0.00 cost when branch HEAD commits match the last green run.
                    </p>
                  </div>
                  <ToggleSwitch
                    size="sm"
                    checked={skipUnchanged}
                    onChange={setSkipUnchanged}
                    ariaLabel="Skip if repository unchanged"
                  />
                </div>
              )}

              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                <div>
                  <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1.5">
                    Overlap Policy
                  </label>
                  <select
                    value={overlapPolicy}
                    onChange={(e) =>
                      setOverlapPolicy(e.target.value as RoutineOverlapPolicy)
                    }
                    className="w-full h-9 px-2.5 rounded-xl bg-zinc-50 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700 text-sm text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 cursor-pointer"
                  >
                    <option value="skip">Skip if running</option>
                    <option value="queue_one">Queue at most 1</option>
                    <option value="cancel_previous">Cancel previous</option>
                  </select>
                </div>

                <div>
                  <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1.5">
                    Timeout (min)
                  </label>
                  <input
                    type="number"
                    min={1}
                    max={720}
                    value={timeoutMinutes}
                    onChange={(e) => setTimeoutMinutes(Number(e.target.value) || 30)}
                    className="w-full h-9 px-2.5 rounded-xl bg-zinc-50 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700 text-sm tabular-nums text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500"
                  />
                </div>

                <div>
                  <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1.5">
                    Max Cost / Run ($)
                  </label>
                  <input
                    type="number"
                    step="0.01"
                    min="0.01"
                    value={maxCostPerRun}
                    onChange={(e) => setMaxCostPerRun(e.target.value)}
                    placeholder="No cap"
                    className="w-full h-9 px-2.5 rounded-xl bg-zinc-50 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700 text-sm tabular-nums text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500"
                  />
                </div>

                <div>
                  <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1.5">
                    Auto-Pause Failures
                  </label>
                  <input
                    type="number"
                    min={0}
                    max={50}
                    value={autoPauseFailures}
                    onChange={(e) =>
                      setAutoPauseFailures(Math.max(0, Number(e.target.value) || 0))
                    }
                    className="w-full h-9 px-2.5 rounded-xl bg-zinc-50 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700 text-sm tabular-nums text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500"
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                {projectId !== '__org__' && workspaceMode !== 'no_repo' && (
                  <div>
                    <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1.5">
                      Default Branch / Ref Override
                    </label>
                    <input
                      type="text"
                      value={refBranch}
                      onChange={(e) => setRefBranch(e.target.value)}
                      placeholder="Primary repo default branch"
                      className="w-full h-9 px-3 rounded-xl bg-zinc-50 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700 text-sm font-mono text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500"
                    />
                  </div>
                )}
                <div>
                  <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1.5">
                    Max Seeds Created / Run
                  </label>
                  <input
                    type="number"
                    min={0}
                    max={20}
                    value={maxSeedsPerRun}
                    onChange={(e) =>
                      setMaxSeedsPerRun(Math.max(0, Math.min(20, Number(e.target.value) || 0)))
                    }
                    className="w-full h-9 px-3 rounded-xl bg-zinc-50 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700 text-sm tabular-nums text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500"
                  />
                </div>
              </div>

              <div>
                <div className="flex items-center justify-between gap-2 mb-1.5">
                  <label className="text-xs font-medium text-zinc-500 dark:text-zinc-400 inline-flex items-center gap-1.5">
                    <BookOpen size={12} className="text-zinc-400" />
                    <span>Additional Routine Skills</span>
                  </label>
                  {availableSkills.length > 0 && (
                    <button
                      type="button"
                      onClick={() => {
                        onClose()
                        setActiveView(VIEWS.AGENTS, { tab: 'skills' })
                      }}
                      className="inline-flex items-center gap-1 text-xs font-semibold text-teal-600 dark:text-teal-400 hover:underline shrink-0 cursor-pointer"
                    >
                      <span>Manage in Skills tab</span>
                      <ArrowRight size={12} />
                    </button>
                  )}
                </div>

                {availableSkills.length > 0 ? (
                  <div className="flex flex-col gap-1.5">
                    {availableSkills.map((sk) => {
                      const inheritedViaAgent = Boolean(
                        selectedAgentObj &&
                          (selectedAgentObj.skills.includes(sk.id) ||
                            selectedAgentObj.skills.includes(sk.slug))
                      )
                      const checked =
                        inheritedViaAgent || additionalSkills.includes(sk.id)
                      return (
                        <button
                          key={sk.id}
                          type="button"
                          disabled={inheritedViaAgent}
                          onClick={() =>
                            setAdditionalSkills((prev) =>
                              prev.includes(sk.id)
                                ? prev.filter((id) => id !== sk.id)
                                : [...prev, sk.id]
                            )
                          }
                          className={`p-2.5 rounded-xl border text-left transition flex items-center justify-between gap-3 ${
                            checked
                              ? 'border-teal-500/50 bg-teal-500/10'
                              : 'border-zinc-200 dark:border-zinc-700/80 bg-zinc-50/60 dark:bg-zinc-800/40 hover:border-zinc-300 dark:hover:border-zinc-600'
                          } ${inheritedViaAgent ? 'opacity-75 cursor-default' : 'cursor-pointer'}`}
                        >
                          <div className="min-w-0">
                            <div className="flex items-center gap-2 flex-wrap">
                              <span className="text-xs font-medium text-zinc-900 dark:text-zinc-100 truncate">
                                {sk.name}
                              </span>
                              <span className="font-mono text-xs text-zinc-400">
                                {sk.slug}
                              </span>
                              {inheritedViaAgent && selectedAgentObj && (
                                <span className="px-1.5 py-0.5 rounded bg-zinc-200/70 dark:bg-zinc-800 text-xs text-zinc-600 dark:text-zinc-300">
                                  Included via @{selectedAgentObj.handle}
                                </span>
                              )}
                            </div>
                            {sk.description && (
                              <p className="text-xs text-zinc-500 dark:text-zinc-400 truncate mt-0.5">
                                {sk.description}
                              </p>
                            )}
                          </div>
                          <div
                            className={`w-4 h-4 rounded-md border flex items-center justify-center shrink-0 ${
                              checked
                                ? 'bg-teal-600 border-teal-600 text-white'
                                : 'bg-white dark:bg-zinc-900 border-zinc-200 dark:border-zinc-700/80'
                            }`}
                          >
                            {checked && <Check size={11} />}
                          </div>
                        </button>
                      )
                    })}
                  </div>
                ) : (
                  <div className="p-2.5 rounded-xl border border-zinc-200 dark:border-zinc-700/80 bg-zinc-50/60 dark:bg-zinc-800/30 flex items-center justify-between gap-3">
                    <span className="text-xs text-zinc-500 dark:text-zinc-400">
                      No skills defined yet.
                    </span>
                    <button
                      type="button"
                      onClick={() => {
                        onClose()
                        setActiveView(VIEWS.AGENTS, { tab: 'skills' })
                      }}
                      className="inline-flex items-center gap-1 text-xs font-semibold text-teal-600 dark:text-teal-400 hover:underline shrink-0 cursor-pointer"
                    >
                      <span>Create in Skills tab</span>
                      <ArrowRight size={12} />
                    </button>
                  </div>
                )}
              </div>
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="flex items-center justify-between gap-3 pt-3 border-t border-zinc-200 dark:border-zinc-800">
          <div className="flex items-center gap-2.5">
            <ToggleSwitch
              size="sm"
              checked={enabled}
              onChange={setEnabled}
              ariaLabel="Enable routine"
            />
            <span className="text-xs font-semibold text-zinc-700 dark:text-zinc-300">
              {enabled ? 'Schedule Active' : 'Paused'}
            </span>
          </div>

          <div className="flex items-center gap-2.5">
            <Button
              type="button"
              variant="secondary"
              size="sm"
              onClick={onClose}
              isDisabled={isSaving}
              className="rounded-xl text-xs font-semibold cursor-pointer"
            >
              Cancel
            </Button>
            <Button
              type="submit"
              variant="primary"
              size="sm"
              isDisabled={isSaving || (schedulePreview !== null && !schedulePreview.valid)}
              className="rounded-xl text-xs font-semibold px-4 inline-flex items-center gap-1.5 shadow-sm shadow-teal-600/20 cursor-pointer"
            >
              {isSaving && <Loader2 size={13} className="animate-spin" />}
              <span>{isEditing ? 'Save Changes' : 'Create Routine'}</span>
            </Button>
          </div>
        </div>
      </form>
    </Modal>
  )
}
