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
  SlidersHorizontal,
  Sparkles,
  Trash2,
} from 'lucide-react'
import { Button } from '@heroui/react'
import { useQueryClient } from '@tanstack/react-query'
import { api, ApiError } from '../../api/client'
import { queryKeys } from '../../api/queryClient'
import { VIEWS } from '../../constants'
import { Modal } from '../common/Modal'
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

      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['routines'] }),
        queryClient.invalidateQueries({ queryKey: queryKeys.agents }),
      ])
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

  const advancedBadges = useMemo(() => {
    const pills: string[] = []
    if (gitseedMcpMode !== 'inherit') {
      pills.push(
        gitseedMcpMode === 'triage_write'
          ? 'MCP: Triage'
          : gitseedMcpMode === 'read_only'
            ? 'MCP: Read'
            : 'MCP: Off'
      )
    }
    if (inputSchema.length > 0) {
      pills.push(
        `${inputSchema.length} param${inputSchema.length === 1 ? '' : 's'}`
      )
    }
    if (additionalSkills.length > 0) {
      pills.push(
        `${additionalSkills.length} skill${additionalSkills.length === 1 ? '' : 's'}`
      )
    }
    if (skipUnchanged && projectId !== '__org__' && workspaceMode !== 'no_repo') {
      pills.push('Skip unchanged')
    }
    if (maxCostPerRun.trim()) {
      pills.push(`Cap $${maxCostPerRun.trim()}`)
    }
    return pills
  }, [
    gitseedMcpMode,
    inputSchema.length,
    additionalSkills.length,
    skipUnchanged,
    projectId,
    workspaceMode,
    maxCostPerRun,
  ])

  const presetTimeValue = `${String(presetHour || '09').padStart(2, '0')}:${String(
    presetMinute || '00'
  ).padStart(2, '0')}`

  const fieldLabelClass =
    'block text-xs font-semibold text-zinc-700 dark:text-zinc-300 mb-1.5'
  const inputClass =
    'w-full h-10 px-3 text-sm rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:ring-2 focus:ring-teal-500/25 focus:border-teal-500'
  const compactSelectClass =
    'w-full h-9 px-2.5 text-sm rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 cursor-pointer'

  return (
    <Modal
      isOpen={isOpen}
      onClose={onClose}
      size="3xl"
      title={
        <div className="flex items-center gap-2.5 min-w-0">
          <CalendarClock size={18} className="text-teal-500 shrink-0" />
          <span className="truncate">
            {isEditing ? `Edit Routine · ${routineToEdit?.name}` : 'New Routine'}
          </span>
        </div>
      }
    >
      <form onSubmit={handleSubmit} className="flex flex-col gap-4">
        {errorMessage && (
          <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-xs text-rose-600 dark:text-rose-400 font-medium">
            {errorMessage}
          </div>
        )}

        {/* Compact Starter Templates */}
        {!isEditing && (
          <div className="flex items-center gap-1.5 flex-wrap">
            <span className="inline-flex items-center gap-1 text-xs font-medium text-zinc-500 dark:text-zinc-400 mr-1">
              <Sparkles size={12} className="text-teal-500" />
              <span>Templates:</span>
            </span>
            {ROUTINE_PRESETS.map((tpl) => {
              const active = selectedPreset === tpl.id
              return (
                <button
                  key={tpl.id}
                  type="button"
                  onClick={() => applyPreset(tpl)}
                  className={`px-2.5 py-1 rounded-lg text-xs font-medium border transition cursor-pointer ${
                    active
                      ? 'border-teal-500 bg-teal-500/10 text-teal-700 dark:text-teal-300 font-semibold'
                      : 'border-zinc-200 dark:border-zinc-700/80 bg-zinc-50 dark:bg-zinc-800/50 text-zinc-600 dark:text-zinc-300 hover:border-zinc-300 dark:hover:border-zinc-600'
                  }`}
                >
                  {tpl.label}
                </button>
              )
            })}
          </div>
        )}

        {/* Name & Project */}
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
          <div>
            <label className={fieldLabelClass}>
              Name <span className="text-rose-500">*</span>
            </label>
            <input
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g. Nightly Security Sweep"
              className={inputClass}
            />
          </div>

          <div>
            <label className={fieldLabelClass}>Project</label>
            <select
              disabled={isEditing}
              value={projectId}
              onChange={(e) => {
                const next = e.target.value
                setProjectId(next)
                if (next === '__org__') setWorkspaceMode('no_repo')
              }}
              className={`${inputClass} disabled:opacity-60 cursor-pointer`}
            >
              {writableProjects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
              {isAdmin && (
                <option value="__org__">
                  Organization-wide (no repository)
                </option>
              )}
            </select>
          </div>
        </div>

        {/* Instructions */}
        <div>
          <label className={fieldLabelClass}>
            Instructions <span className="text-rose-500">*</span>
          </label>
          <textarea
            rows={4}
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            placeholder="Describe what the agent should inspect, verify, or generate on each run..."
            className="w-full px-3.5 py-2.5 text-sm leading-relaxed rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:ring-2 focus:ring-teal-500/25 focus:border-teal-500 resize-y"
          />
          <p className="mt-1 text-xs text-zinc-500 dark:text-zinc-400">
            Write files to{' '}
            <code className="font-mono text-zinc-700 dark:text-zinc-300">
              /workspace/.gitseed/artifacts/
            </code>{' '}
            to attach HTML dashboards, CSVs, or charts to each run.
          </p>
        </div>

        {/* Agent & Workspace Access */}
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
          <div>
            <label className={fieldLabelClass}>
              Agent <span className="text-rose-500">*</span>
            </label>
            <select
              value={agentId}
              onChange={(e) => setAgentId(e.target.value)}
              className={`${inputClass} cursor-pointer`}
            >
              {enabledAgents.map((a) => (
                <option key={a.id} value={a.id}>
                  @{a.handle} · {a.name} ({a.runtime})
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className={fieldLabelClass}>Repository Access</label>
            {projectId === '__org__' ? (
              <div className="h-10 px-3 rounded-xl bg-zinc-100/70 dark:bg-zinc-800/40 border border-zinc-200 dark:border-zinc-700/70 flex items-center text-sm text-zinc-500 dark:text-zinc-400">
                No repository (org-wide)
              </div>
            ) : (
              <select
                value={workspaceMode}
                onChange={(e) =>
                  setWorkspaceMode(e.target.value as RoutineWorkspaceMode)
                }
                className={`${inputClass} cursor-pointer`}
              >
                <option value="read_only">Read-only clone (recommended)</option>
                <option value="branch_pr">Branch & PR (push changes)</option>
                <option value="no_repo">No repository clone</option>
              </select>
            )}
          </div>
        </div>

        {/* Compact Schedule Card */}
        <div className="p-3.5 rounded-xl bg-zinc-50/70 dark:bg-zinc-800/30 border border-zinc-200 dark:border-zinc-700/80 flex flex-col gap-3">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
            <span className="text-xs font-semibold text-zinc-800 dark:text-zinc-200 inline-flex items-center gap-1.5">
              <Clock size={14} className="text-teal-500" />
              <span>Schedule</span>
            </span>
            <SegmentedControl<ScheduleTabMode>
              selectedId={scheduleTab}
              onSelect={setScheduleTab}
              items={[
                { id: 'preset', label: 'Preset' },
                { id: 'cron', label: 'Custom Cron' },
                { id: 'manual', label: 'On-Demand' },
              ]}
            />
          </div>

          {scheduleTab === 'preset' && (
            <div className="grid grid-cols-1 sm:grid-cols-12 gap-2.5">
              <div
                className={
                  presetCadence === 'weekly' || presetCadence === 'monthly'
                    ? 'sm:col-span-4'
                    : 'sm:col-span-5'
                }
              >
                <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1">
                  Frequency
                </label>
                <select
                  value={presetCadence}
                  onChange={(e) =>
                    setPresetCadence(e.target.value as PresetCadence)
                  }
                  className={compactSelectClass}
                >
                  <option value="hourly">Hourly</option>
                  <option value="daily">Daily</option>
                  <option value="weekdays">Weekdays (Mon–Fri)</option>
                  <option value="weekly">Weekly</option>
                  <option value="monthly">Monthly</option>
                </select>
              </div>

              {presetCadence === 'weekly' && (
                <div className="sm:col-span-3">
                  <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1">
                    Day
                  </label>
                  <select
                    value={presetWeekday}
                    onChange={(e) => setPresetWeekday(e.target.value)}
                    className={compactSelectClass}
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
                <div className="sm:col-span-2">
                  <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1">
                    Day (1–28)
                  </label>
                  <input
                    type="number"
                    min={1}
                    max={28}
                    value={presetMonthDay}
                    onChange={(e) => setPresetMonthDay(e.target.value)}
                    className="w-full h-9 px-2.5 rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700 text-sm tabular-nums text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500"
                  />
                </div>
              )}

              {presetCadence === 'hourly' ? (
                <div className="sm:col-span-3">
                  <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1">
                    Minute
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
              ) : (
                <div
                  className={
                    presetCadence === 'weekly'
                      ? 'sm:col-span-2'
                      : presetCadence === 'monthly'
                        ? 'sm:col-span-3'
                        : 'sm:col-span-3'
                  }
                >
                  <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1">
                    Time
                  </label>
                  <input
                    type="time"
                    value={presetTimeValue}
                    onChange={(e) => {
                      const [hh, mm] = (e.target.value || '09:00').split(':')
                      setPresetHour(hh || '09')
                      setPresetMinute(mm || '00')
                    }}
                    className="w-full h-9 px-2.5 rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700 text-sm tabular-nums text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500"
                  />
                </div>
              )}

              <div
                className={
                  presetCadence === 'weekly' || presetCadence === 'monthly'
                    ? 'sm:col-span-3'
                    : 'sm:col-span-4'
                }
              >
                <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1">
                  Timezone
                </label>
                <select
                  value={timezone}
                  onChange={(e) => setTimezone(e.target.value)}
                  className={compactSelectClass}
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
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              <div>
                <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1">
                  Cron Expression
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
                <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1">
                  Timezone
                </label>
                <select
                  value={timezone}
                  onChange={(e) => setTimezone(e.target.value)}
                  className={compactSelectClass}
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

          {schedulePreview &&
            (schedulePreview.valid ? (
              <div className="text-xs text-zinc-500 dark:text-zinc-400 flex items-center gap-1.5 flex-wrap">
                <span className="font-medium text-teal-700 dark:text-teal-300">
                  {schedulePreview.summary}
                </span>
                {schedulePreview.next_runs_local[0] && (
                  <>
                    <span className="text-zinc-300 dark:text-zinc-600">·</span>
                    <span className="tabular-nums">
                      Next: {schedulePreview.next_runs_local[0]}
                    </span>
                  </>
                )}
              </div>
            ) : (
              <div className="px-3 py-2 rounded-lg bg-rose-500/10 border border-rose-500/30 text-xs text-rose-600 dark:text-rose-300">
                {schedulePreview.error || 'Invalid cron schedule'}
              </div>
            ))}
        </div>

        {/* Single Unified Advanced Options Disclosure */}
        <div className="rounded-xl border border-zinc-200 dark:border-zinc-700/80 overflow-hidden">
          <button
            type="button"
            onClick={() => setAdvancedOpen((prev) => !prev)}
            className="w-full px-3.5 py-2.5 bg-zinc-50/60 dark:bg-zinc-800/30 hover:bg-zinc-100/70 dark:hover:bg-zinc-800/50 flex items-center justify-between gap-2 text-xs font-semibold text-zinc-700 dark:text-zinc-300 transition cursor-pointer"
          >
            <span className="inline-flex items-center gap-2 flex-wrap">
              <SlidersHorizontal size={13} className="text-zinc-400" />
              <span>Advanced options</span>
              {advancedBadges.length > 0 ? (
                advancedBadges.map((b) => (
                  <span
                    key={b}
                    className="px-1.5 py-0.5 rounded bg-teal-500/10 text-teal-700 dark:text-teal-300 font-medium"
                  >
                    {b}
                  </span>
                ))
              ) : (
                <span className="font-normal text-zinc-400 dark:text-zinc-500">
                  MCP access, parameters, guardrails & skills
                </span>
              )}
            </span>
            <ChevronDown
              size={15}
              className={`text-zinc-400 shrink-0 transition-transform ${
                advancedOpen ? 'rotate-180' : ''
              }`}
            />
          </button>

          {advancedOpen && (
            <div className="p-4 flex flex-col gap-4 border-t border-zinc-200 dark:border-zinc-700/80 bg-white dark:bg-zinc-900/50">
              {/* Description & Optional Ref Override */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div
                  className={
                    projectId !== '__org__' && workspaceMode !== 'no_repo'
                      ? ''
                      : 'sm:col-span-2'
                  }
                >
                  <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1.5">
                    Description
                  </label>
                  <input
                    type="text"
                    value={description}
                    onChange={(e) => setDescription(e.target.value)}
                    placeholder="Optional subtitle shown in the Routines list..."
                    className="w-full h-9 px-3 rounded-xl bg-zinc-50 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700 text-sm text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:border-teal-500"
                  />
                </div>

                {projectId !== '__org__' && workspaceMode !== 'no_repo' && (
                  <div>
                    <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1.5">
                      Branch / Ref Override
                    </label>
                    <input
                      type="text"
                      value={refBranch}
                      onChange={(e) => setRefBranch(e.target.value)}
                      placeholder="Default repository branch"
                      className="w-full h-9 px-3 rounded-xl bg-zinc-50 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700 text-sm font-mono text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:border-teal-500"
                    />
                  </div>
                )}
              </div>

              {/* GitSeed MCP & Seed Creation */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1.5">
                    GitSeed Control Plane MCP
                  </label>
                  <select
                    value={gitseedMcpMode}
                    onChange={(e) =>
                      setGitseedMcpMode(e.target.value as RoutineGitSeedMCPMode)
                    }
                    className="w-full h-9 px-3 rounded-xl bg-zinc-50 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700 text-sm text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 cursor-pointer"
                  >
                    <option value="inherit">
                      Inherit from Agent ({agentHasGitSeedMcp ? 'Enabled' : 'Off'})
                    </option>
                    <option value="off">Off (Repo / External MCP only)</option>
                    <option value="read_only">
                      Read-Only (Inspect Seeds, Runs & Activity)
                    </option>
                    <option value="triage_write">
                      Triage & Seed Actions (Comment, Close & Plant Seeds)
                    </option>
                  </select>
                </div>

                {showSeedStartControl && (
                  <div className="grid grid-cols-3 gap-2">
                    <div className="col-span-2">
                      <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1.5">
                        Planted Seed Mode
                      </label>
                      <select
                        value={seedStartMode}
                        onChange={(e) =>
                          setSeedStartMode(e.target.value as RoutineSeedStartMode)
                        }
                        className="w-full h-9 px-2.5 rounded-xl bg-zinc-50 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700 text-sm text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 cursor-pointer"
                      >
                        <option value="staged">Stage for review</option>
                        <option value="auto_start">Auto-start</option>
                        <option value="inherit_project">Project default</option>
                      </select>
                    </div>
                    <div>
                      <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1.5">
                        Max Seeds
                      </label>
                      <input
                        type="number"
                        min={0}
                        max={20}
                        value={maxSeedsPerRun}
                        onChange={(e) =>
                          setMaxSeedsPerRun(
                            Math.max(0, Math.min(20, Number(e.target.value) || 0))
                          )
                        }
                        className="w-full h-9 px-2.5 rounded-xl bg-zinc-50 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700 text-sm tabular-nums text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500"
                      />
                    </div>
                  </div>
                )}
              </div>

              {/* Idle-Repo Skip Toggle */}
              {projectId !== '__org__' && workspaceMode !== 'no_repo' && (
                <div className="flex items-center justify-between gap-3 py-1">
                  <div>
                    <div className="text-xs font-medium text-zinc-800 dark:text-zinc-200">
                      Skip scheduled run when repository is unchanged
                    </div>
                    <p className="text-xs text-zinc-500 dark:text-zinc-400">
                      Skips at $0.00 when branch HEAD matches the last green run.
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

              {/* Guardrails */}
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
                <div>
                  <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1">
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
                  <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1">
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
                  <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1">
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
                  <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1">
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

              {/* Input Parameters & Prompt Variables */}
              <div className="pt-2 border-t border-zinc-200/70 dark:border-zinc-800 flex flex-col gap-2">
                <div className="flex items-center justify-between gap-2 flex-wrap">
                  <div className="flex items-center gap-1.5 flex-wrap">
                    <span className="text-xs font-medium text-zinc-600 dark:text-zinc-300">
                      Input Parameters & Variables
                    </span>
                    {[
                      '{{date}}',
                      '{{last_successful_run_at}}',
                      '{{project.slug}}',
                    ].map((tok) => (
                      <button
                        key={tok}
                        type="button"
                        onClick={() => insertPromptToken(tok)}
                        className="px-1.5 py-0.5 rounded bg-zinc-100 dark:bg-zinc-800 hover:bg-teal-500/10 text-xs font-mono text-zinc-500 dark:text-zinc-400 border border-zinc-200 dark:border-zinc-700 cursor-pointer transition"
                      >
                        +{tok}
                      </button>
                    ))}
                  </div>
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
                    className="grid grid-cols-1 sm:grid-cols-12 gap-2 p-2 rounded-xl bg-zinc-50 dark:bg-zinc-800/50 border border-zinc-200 dark:border-zinc-700/80 items-center"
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
                      className="sm:col-span-3 h-8 px-2.5 rounded-lg bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700 text-xs font-mono text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500"
                    />
                    <input
                      type="text"
                      value={param.label}
                      onChange={(e) =>
                        updateInputParam(idx, { label: e.target.value })
                      }
                      placeholder="Display label"
                      className="sm:col-span-3 h-8 px-2.5 rounded-lg bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700 text-xs text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500"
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
                      className="sm:col-span-2 h-8 px-2 rounded-lg bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700 text-xs text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 cursor-pointer"
                    >
                      <option value="text">Text</option>
                      <option value="number">Number</option>
                      <option value="boolean">Boolean</option>
                    </select>
                    {param.type === 'boolean' ? (
                      <select
                        value={
                          parseRoutineBooleanInput(param.default) ? 'true' : 'false'
                        }
                        onChange={(e) =>
                          updateInputParam(idx, {
                            default: e.target.value === 'true',
                          })
                        }
                        className="sm:col-span-3 h-8 px-2.5 rounded-lg bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700 text-xs text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 cursor-pointer"
                      >
                        <option value="false">Default: false</option>
                        <option value="true">Default: true</option>
                      </select>
                    ) : (
                      <input
                        type={param.type === 'number' ? 'number' : 'text'}
                        step={param.type === 'number' ? 'any' : undefined}
                        value={String(param.default ?? '')}
                        onChange={(e) =>
                          updateInputParam(idx, { default: e.target.value })
                        }
                        placeholder="Default value"
                        className="sm:col-span-3 h-8 px-2.5 rounded-lg bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700 text-xs text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500"
                      />
                    )}
                    <button
                      type="button"
                      onClick={() => removeInputParam(idx)}
                      aria-label="Remove parameter"
                      className="sm:col-span-1 h-8 flex items-center justify-center rounded-lg text-zinc-400 hover:text-rose-500 cursor-pointer"
                    >
                      <Trash2 size={14} />
                    </button>
                  </div>
                ))}
              </div>

              {/* Additional Routine Skills */}
              <div className="pt-2 border-t border-zinc-200/70 dark:border-zinc-800">
                <div className="flex items-center justify-between gap-2 mb-2">
                  <label className="text-xs font-medium text-zinc-600 dark:text-zinc-300 inline-flex items-center gap-1.5">
                    <BookOpen size={12} className="text-zinc-400" />
                    <span>Additional Skills</span>
                  </label>
                  <button
                    type="button"
                    onClick={() => {
                      onClose()
                      setActiveView(VIEWS.AGENTS, { tab: 'skills' })
                    }}
                    className="inline-flex items-center gap-1 text-xs font-semibold text-teal-600 dark:text-teal-400 hover:underline shrink-0 cursor-pointer"
                  >
                    <span>
                      {availableSkills.length > 0 ? 'Manage Skills' : 'Create Skill'}
                    </span>
                    <ArrowRight size={12} />
                  </button>
                </div>

                {availableSkills.length > 0 ? (
                  <div className="flex flex-wrap gap-1.5">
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
                          title={
                            inheritedViaAgent && selectedAgentObj
                              ? `Already included via @${selectedAgentObj.handle}`
                              : sk.description || sk.slug
                          }
                          onClick={() =>
                            setAdditionalSkills((prev) =>
                              prev.includes(sk.id)
                                ? prev.filter((id) => id !== sk.id)
                                : [...prev, sk.id]
                            )
                          }
                          className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border text-xs font-medium transition ${
                            checked
                              ? 'border-teal-500/50 bg-teal-500/10 text-teal-700 dark:text-teal-300'
                              : 'border-zinc-200 dark:border-zinc-700/80 bg-zinc-50 dark:bg-zinc-800/40 text-zinc-600 dark:text-zinc-300 hover:border-zinc-300 dark:hover:border-zinc-600'
                          } ${inheritedViaAgent ? 'opacity-70 cursor-default' : 'cursor-pointer'}`}
                        >
                          {checked && <Check size={12} className="shrink-0" />}
                          <span>{sk.name}</span>
                        </button>
                      )
                    })}
                  </div>
                ) : (
                  <p className="text-xs text-zinc-500 dark:text-zinc-400">
                    No reusable skills defined yet.
                  </p>
                )}
              </div>
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="flex items-center justify-between gap-3 pt-2.5 border-t border-zinc-200 dark:border-zinc-800">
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
