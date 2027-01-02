import React, { useEffect, useMemo, useRef, useState } from 'react'
import { CalendarClock, Check, ChevronDown, Loader2, Plus } from 'lucide-react'
import { Button } from '@heroui/react'
import { useQueryClient } from '@tanstack/react-query'
import { api, ApiError } from '../../api/client'
import { queryKeys } from '../../api/queryClient'
import { VIEWS } from '../../constants'
import { useAuth } from '../../context/AuthContext'
import { useData } from '../../context/DataContext'
import { useModalSessionInit } from '../../hooks/useModalSessionInit'
import { canUserContributeToProject } from '../../utils/projects'
import { parseRoutineBooleanInput } from '../../utils/routines'
import { Modal } from '../common/Modal'
import { RoutineAdvancedSection } from './routine/RoutineAdvancedSection'
import {
  RoutineAgentPicker,
  RoutineCapabilitiesSection,
} from './routine/RoutineCapabilitiesSection'
import {
  buildPresetCron,
  COMMON_TIMEZONES,
  detectBrowserTimezone,
  ROUTINE_PRESETS,
  type EditableRoutineInputParam,
  type PresetCadence,
  type RoutineTemplatePreset,
  type ScheduleTabMode,
} from './routine/routinePresets'
import { RoutineScheduleSection } from './routine/RoutineScheduleSection'
import { RoutineTemplateGrid } from './routine/RoutineTemplateGrid'
import type {
  CreateRoutinePayload,
  Routine,
  RoutineGitSeedMCPMode,
  RoutineInputParameter,
  RoutineOverlapPolicy,
  RoutineRun,
  RoutineSchedulePreview,
  RoutineSeedStartMode,
  RoutineWorkspaceMode,
} from '../../types'

const ARTIFACTS_PROMPT_SNIPPET =
  'Save any generated reports, dashboards, or data files to `/workspace/.gitseed/artifacts/` so they are attached to this run.'

export interface RoutineDrawerProps {
  isOpen: boolean
  onClose: () => void
  routineToEdit?: Routine | null
  defaultProjectId?: string | null
  initialOpenAdvanced?: boolean
  focusCostCap?: boolean
  onSaved?: (routine: Routine, triggeredRun?: RoutineRun | null) => void
}

export const RoutineDrawer: React.FC<RoutineDrawerProps> = ({
  isOpen,
  onClose,
  routineToEdit,
  defaultProjectId,
  initialOpenAdvanced = false,
  focusCostCap = false,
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

  const paramCounterRef = useRef(0)
  const costCapInputRef = useRef<HTMLInputElement | null>(null)
  const submitMenuRef = useRef<HTMLDivElement | null>(null)

  const writableProjects = useMemo(
    () =>
      projects
        .filter(
          (p) =>
            !p.archived_at &&
            canUserContributeToProject(
              user,
              p,
              projectMembersByProject[p.id] || []
            )
        )
        .sort((a, b) =>
          a.name.localeCompare(b.name, undefined, { sensitivity: 'base' })
        ),
    [projects, user, projectMembersByProject]
  )

  const enabledAgents = useMemo(
    () => agents.filter((a) => !a.archived_at && a.enabled),
    [agents]
  )

  const externalToolBackends = useMemo(
    () =>
      backends.filter(
        (b) => b.type === 'tools' && b.enabled && b.provider !== 'gitseed-mcp'
      ),
    [backends]
  )

  const fallbackAssignedAgent = useMemo(() => {
    const editAgentId = routineToEdit?.agent_id
    if (!editAgentId) return null
    if (enabledAgents.some((a) => a.id === editAgentId)) return null
    return agents.find((a) => a.id === editAgentId) || null
  }, [routineToEdit?.agent_id, enabledAgents, agents])

  const hasUnavailableAgentId = Boolean(
    routineToEdit?.agent_id &&
      !enabledAgents.some((a) => a.id === routineToEdit.agent_id) &&
      !fallbackAssignedAgent
  )

  const [selectedPreset, setSelectedPreset] = useState<string | null>(null)
  const [templatePickerExpanded, setTemplatePickerExpanded] = useState(false)
  const [lastPresetSnapshot, setLastPresetSnapshot] = useState<{
    name: string
    prompt: string
  }>({ name: '', prompt: '' })

  const [projectId, setProjectId] = useState<string>('')
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [agentId, setAgentId] = useState('')
  const [workspaceMode, setWorkspaceMode] =
    useState<RoutineWorkspaceMode>('read_only')
  const [refBranch, setRefBranch] = useState('')
  const [skipUnchanged, setSkipUnchanged] = useState(false)
  const [includePreviousArtifacts, setIncludePreviousArtifacts] = useState(true)
  const [gitseedMcpMode, setGitseedMcpMode] =
    useState<RoutineGitSeedMCPMode>('off')
  const [seedStartMode, setSeedStartMode] =
    useState<RoutineSeedStartMode>('staged')
  const [maxSeedsPerRun, setMaxSeedsPerRun] = useState(0)
  const [additionalSkills, setAdditionalSkills] = useState<string[]>([])
  const [additionalTools, setAdditionalTools] = useState<string[]>([])
  const [prompt, setPrompt] = useState('')
  const [inputSchema, setInputSchema] = useState<EditableRoutineInputParam[]>(
    []
  )

  const [scheduleTab, setScheduleTab] = useState<ScheduleTabMode>('preset')
  const [presetCadence, setPresetCadence] = useState<PresetCadence>('weekdays')
  const [presetHour, setPresetHour] = useState('09')
  const [presetMinute, setPresetMinute] = useState('00')
  const [presetWeekday, setPresetWeekday] = useState('1')
  const [presetMonthDay, setPresetMonthDay] = useState('1')
  const [customCron, setCustomCron] = useState('0 9 * * 1-5')
  const [timezone, setTimezone] = useState<string>(() =>
    detectBrowserTimezone()
  )
  const [schedulePreview, setSchedulePreview] =
    useState<RoutineSchedulePreview | null>(null)

  const [enabled, setEnabled] = useState(true)
  const [advancedOpen, setAdvancedOpen] = useState(false)
  const [overlapPolicy, setOverlapPolicy] =
    useState<RoutineOverlapPolicy>('skip')
  const [timeoutMinutesInput, setTimeoutMinutesInput] = useState('30')
  const [maxCostPerRun, setMaxCostPerRun] = useState('2.00')
  const [autoPauseFailures, setAutoPauseFailures] = useState(5)

  const [runImmediately, setRunImmediately] = useState(true)
  const [submitMenuOpen, setSubmitMenuOpen] = useState(false)
  const [isSaving, setIsSaving] = useState(false)
  const [errorMessage, setErrorMessage] = useState<string | null>(null)

  const timezoneOptions = useMemo(() => {
    const detected = detectBrowserTimezone()
    const set = new Set<string>([detected, ...COMMON_TIMEZONES])
    if (timezone) set.add(timezone)
    return Array.from(set)
  }, [timezone])

  const sessionKey = routineToEdit
    ? `edit:${routineToEdit.id}:${focusCostCap ? 'cap' : 'std'}`
    : 'create'

  useModalSessionInit(isOpen, sessionKey, () => {
    setErrorMessage(null)
    setSubmitMenuOpen(false)
    setAdvancedOpen(Boolean(initialOpenAdvanced || focusCostCap))

    if (routineToEdit) {
      setSelectedPreset(null)
      setTemplatePickerExpanded(false)
      setLastPresetSnapshot({
        name: routineToEdit.name,
        prompt: routineToEdit.prompt,
      })
      setProjectId(routineToEdit.project_id || '__org__')
      setName(routineToEdit.name)
      setDescription(routineToEdit.description || '')
      setAgentId(routineToEdit.agent_id)
      setWorkspaceMode(routineToEdit.workspace_mode)
      setRefBranch(routineToEdit.ref || '')
      setSkipUnchanged(routineToEdit.skip_if_repo_unchanged)
      setIncludePreviousArtifacts(routineToEdit.include_previous_artifacts !== false)
      setGitseedMcpMode(routineToEdit.gitseed_mcp_mode)
      setSeedStartMode(routineToEdit.seed_start_mode)
      setMaxSeedsPerRun(routineToEdit.max_seeds_per_run)
      setAdditionalSkills(routineToEdit.additional_skills || [])
      setAdditionalTools(routineToEdit.additional_tools || [])
      setPrompt(routineToEdit.prompt)

      const mappedInputs: EditableRoutineInputParam[] = (
        routineToEdit.input_schema || []
      ).map((p) => {
        paramCounterRef.current += 1
        const match = /^param_(\d+)$/.exec(p.key)
        if (match) {
          const parsedIdx = Number(match[1])
          if (parsedIdx > paramCounterRef.current) {
            paramCounterRef.current = parsedIdx
          }
        }
        return {
          ...p,
          _uid: `param-uid-${paramCounterRef.current}`,
          optionsText: (p.options || []).join(', '),
        }
      })
      setInputSchema(mappedInputs)

      setTimezone(routineToEdit.timezone || 'UTC')
      setEnabled(routineToEdit.enabled)
      setOverlapPolicy(routineToEdit.overlap_policy)
      setTimeoutMinutesInput(String(routineToEdit.timeout_minutes || 30))
      setMaxCostPerRun(
        routineToEdit.max_cost_per_run
          ? String(routineToEdit.max_cost_per_run)
          : ''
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
        defaultProjectId &&
        writableProjects.some((p) => p.id === defaultProjectId)
          ? defaultProjectId
          : writableProjects[0]?.id || (isAdmin ? '__org__' : '')
      setSelectedPreset(null)
      setTemplatePickerExpanded(false)
      setLastPresetSnapshot({ name: '', prompt: '' })
      setProjectId(initialProj)
      setName('')
      setDescription('')
      setAgentId(enabledAgents[0]?.id || '')
      setWorkspaceMode(initialProj === '__org__' ? 'no_repo' : 'read_only')
      setRefBranch('')
      setSkipUnchanged(false)
      setIncludePreviousArtifacts(true)
      setGitseedMcpMode('off')
      setSeedStartMode('staged')
      setMaxSeedsPerRun(0)
      setAdditionalSkills([])
      setAdditionalTools([])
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
      setTimeoutMinutesInput('30')
      setMaxCostPerRun('2.00')
      setAutoPauseFailures(5)
      setRunImmediately(true)
    }
  })

  useEffect(() => {
    if (!isOpen || !focusCostCap) return
    setAdvancedOpen(true)
    const timer = window.setTimeout(() => {
      costCapInputRef.current?.focus()
      costCapInputRef.current?.select()
    }, 80)
    return () => window.clearTimeout(timer)
  }, [isOpen, focusCostCap])

  useEffect(() => {
    if (!submitMenuOpen) return
    const onPointerDown = (e: MouseEvent) => {
      if (
        submitMenuRef.current &&
        !submitMenuRef.current.contains(e.target as Node)
      ) {
        setSubmitMenuOpen(false)
      }
    }
    document.addEventListener('mousedown', onPointerDown)
    return () => document.removeEventListener('mousedown', onPointerDown)
  }, [submitMenuOpen])

  useEffect(() => {
    if (!isOpen || isEditing || projectId) return
    const initialProj =
      defaultProjectId &&
      writableProjects.some((p) => p.id === defaultProjectId)
        ? defaultProjectId
        : writableProjects[0]?.id || (isAdmin ? '__org__' : '')
    if (initialProj) {
      setProjectId(initialProj)
      if (initialProj === '__org__') setWorkspaceMode('no_repo')
    }
  }, [
    isOpen,
    isEditing,
    projectId,
    defaultProjectId,
    writableProjects,
    isAdmin,
  ])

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

  const { agentHasGitSeedMcp, agentHasGitSeedWriteMcp } = useMemo(() => {
    if (!selectedAgentObj) {
      return { agentHasGitSeedMcp: false, agentHasGitSeedWriteMcp: false }
    }
    const gsBackend = backends.find(
      (b) => b.type === 'tools' && b.provider === 'gitseed-mcp'
    )
    const rawTools = selectedAgentObj.tools || []
    const hasMcp = Boolean(
      rawTools.includes('gitseed-mcp') ||
        (gsBackend &&
          (rawTools.includes(gsBackend.id) ||
            rawTools.includes(gsBackend.name)))
    )
    const defaultMode = String(
      (gsBackend?.config as Record<string, unknown> | undefined)?.default_mode ||
        'read_only'
    ).toLowerCase()
    return {
      agentHasGitSeedMcp: hasMcp,
      agentHasGitSeedWriteMcp: hasMcp && defaultMode === 'triage_write',
    }
  }, [selectedAgentObj, backends])

  const showSeedStartControl =
    gitseedMcpMode === 'triage_write' ||
    (gitseedMcpMode === 'inherit' && agentHasGitSeedWriteMcp)

  const hasCustomEdits = useMemo(() => {
    const trimmedName = name.trim()
    const trimmedPrompt = prompt.trim()
    if (!trimmedName && !trimmedPrompt) return false
    return (
      trimmedName !== lastPresetSnapshot.name.trim() ||
      trimmedPrompt !== lastPresetSnapshot.prompt.trim()
    )
  }, [name, prompt, lastPresetSnapshot])

  const applyPreset = (tpl: RoutineTemplatePreset) => {
    setSelectedPreset(tpl.id)
    setName(tpl.name)
    setDescription(tpl.description)
    setLastPresetSnapshot({ name: tpl.name, prompt: tpl.prompt })
    if (projectId !== '__org__') {
      setWorkspaceMode(tpl.workspaceMode)
    }
    setGitseedMcpMode(tpl.gitseedMcpMode)
    setMaxSeedsPerRun(tpl.maxSeedsPerRun ?? 0)
    setSkipUnchanged(tpl.skipUnchanged)
    setScheduleTab('preset')
    setPresetCadence(tpl.cadence)
    if (tpl.weekday) {
      setPresetWeekday(tpl.weekday)
    }
    setPresetHour(tpl.hour)
    setPresetMinute(tpl.minute)
    setPrompt(tpl.prompt)
  }

  const handleStartBlank = () => {
    if (!hasCustomEdits && selectedPreset) {
      const matched = ROUTINE_PRESETS.find((t) => t.id === selectedPreset)
      if (matched && name === matched.name && prompt === matched.prompt) {
        setName('')
        setDescription('')
        setPrompt('')
        setLastPresetSnapshot({ name: '', prompt: '' })
      }
    }
    setSelectedPreset(null)
  }

  const addInputParam = () => {
    setInputSchema((prev) => {
      const existingKeys = new Set(prev.map((p) => p.key))
      let candidateNum = paramCounterRef.current + 1
      while (existingKeys.has(`param_${candidateNum}`)) {
        candidateNum += 1
      }
      paramCounterRef.current = candidateNum
      return [
        ...prev,
        {
          _uid: `param-uid-${candidateNum}`,
          key: `param_${candidateNum}`,
          label: `Parameter ${candidateNum}`,
          type: 'text',
          default: '',
          required: false,
          optionsText: '',
        },
      ]
    })
  }

  const updateInputParam = (
    uid: string,
    patch: Partial<EditableRoutineInputParam>
  ) => {
    setInputSchema((prev) =>
      prev.map((item) => (item._uid === uid ? { ...item, ...patch } : item))
    )
  }

  const removeInputParam = (uid: string) => {
    setInputSchema((prev) => prev.filter((item) => item._uid !== uid))
  }

  const insertPromptToken = (token: string) => {
    setPrompt((prev) => (prev ? `${prev} ${token}` : token))
  }

  const insertArtifactsSnippet = () => {
    setPrompt((prev) => {
      if (prev.includes('/workspace/.gitseed/artifacts/')) return prev
      const trimmed = prev.trimEnd()
      return trimmed
        ? `${trimmed}\n\n${ARTIFACTS_PROMPT_SNIPPET}`
        : ARTIFACTS_PROMPT_SNIPPET
    })
  }

  const handleBlurTimeoutMinutes = () => {
    const trimmed = timeoutMinutesInput.trim()
    if (!trimmed) {
      setTimeoutMinutesInput('30')
      return
    }
    const parsed = Number(trimmed)
    if (!Number.isFinite(parsed)) {
      setTimeoutMinutesInput('30')
      return
    }
    const clamped = Math.max(1, Math.min(720, Math.round(parsed)))
    setTimeoutMinutesInput(String(clamped))
  }

  const submitRoutine = async (overrideRunNow?: boolean) => {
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

    const rawTimeout = timeoutMinutesInput.trim()
    const parsedTimeout = rawTimeout ? Number(rawTimeout) : NaN
    if (
      !Number.isFinite(parsedTimeout) ||
      parsedTimeout < 1 ||
      parsedTimeout > 720
    ) {
      setErrorMessage('Timeout must be between 1 and 720 minutes.')
      return
    }
    const resolvedTimeoutMinutes = Math.round(parsedTimeout)

    const rawCapStr = maxCostPerRun.trim()
    let resolvedMaxCost: number | null = null
    if (rawCapStr) {
      const parsedCap = Number(rawCapStr)
      if (!Number.isFinite(parsedCap) || parsedCap <= 0) {
        setErrorMessage(
          'Max cost per run must be greater than $0.00 (or leave blank for no cap).'
        )
        return
      }
      resolvedMaxCost = parsedCap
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
      let normOptions: string[] | undefined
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
      } else if (param.type === 'select') {
        const opts = param.optionsText
          .split(',')
          .map((s) => s.trim())
          .filter(Boolean)
        if (opts.length === 0) {
          setErrorMessage(
            `Select parameter "${k}" requires at least one comma-separated option.`
          )
          return
        }
        normOptions = opts
        const defStr = String(param.default ?? '').trim()
        normDefault = defStr && opts.includes(defStr) ? defStr : opts[0]
      } else if (typeof param.default === 'string') {
        normDefault = param.default
      }

      normalizedInputs.push({
        key: k,
        label: lbl,
        type: param.type,
        description: param.description,
        default: normDefault,
        required: Boolean(param.required),
        ...(normOptions ? { options: normOptions } : {}),
      })
    }

    const shouldTriggerRun =
      !routineToEdit && (overrideRunNow ?? runImmediately)

    setIsSaving(true)
    setErrorMessage(null)
    try {
      const resolvedProjId = projectId === '__org__' ? null : projectId || null
      const effWsMode: RoutineWorkspaceMode =
        resolvedProjId === null ? 'no_repo' : workspaceMode
      const effectiveEnabled = scheduleTab === 'manual' ? true : enabled
      const payload: CreateRoutinePayload = {
        project_id: resolvedProjId,
        name: name.trim(),
        description: description.trim(),
        enabled: effectiveEnabled,
        agent_id: agentId,
        additional_skills: additionalSkills,
        additional_tools: additionalTools,
        gitseed_mcp_mode: gitseedMcpMode,
        seed_start_mode: seedStartMode,
        max_seeds_per_run: maxSeedsPerRun,
        workspace_mode: effWsMode,
        ref:
          effWsMode !== 'no_repo' && refBranch.trim() ? refBranch.trim() : null,
        skip_if_repo_unchanged: effWsMode !== 'no_repo' ? skipUnchanged : false,
        include_previous_artifacts: includePreviousArtifacts,
        prompt: prompt.trim(),
        input_schema: normalizedInputs,
        schedule_cron: effectiveCron,
        timezone,
        overlap_policy: overlapPolicy,
        timeout_minutes: resolvedTimeoutMinutes,
        max_cost_per_run: resolvedMaxCost,
        auto_pause_after_failures: autoPauseFailures,
      }

      const saved = routineToEdit
        ? await api.routines.update(routineToEdit.id, payload)
        : await api.routines.create(payload)

      let triggeredRun: RoutineRun | null = null
      if (shouldTriggerRun) {
        try {
          triggeredRun = await api.routines.runNow(saved.id, {})
        } catch {
          triggeredRun = null
        }
      }

      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['routines'] }),
        queryClient.invalidateQueries({ queryKey: queryKeys.agents }),
      ])
      onSaved?.(saved, triggeredRun)
      onClose()
    } catch (err) {
      setErrorMessage(
        err instanceof ApiError ? err.detail : 'Failed to save routine'
      )
    } finally {
      setIsSaving(false)
    }
  }

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    void submitRoutine()
  }

  const limitsSummary = useMemo(() => {
    const tMin = timeoutMinutesInput.trim() || '30'
    const rawCap = maxCostPerRun.trim()
    const capPart = rawCap
      ? `$${Number.isFinite(Number(rawCap)) ? Number(rawCap).toFixed(2).replace(/\.00$/, '') : rawCap} cap`
      : 'no cost cap'
    const mcpPart =
      gitseedMcpMode === 'triage_write'
        ? 'seed triage MCP'
        : gitseedMcpMode === 'read_only'
          ? 'read-only MCP'
          : gitseedMcpMode === 'inherit' && agentHasGitSeedMcp
            ? 'agent MCP'
            : 'no MCP'
    return `${tMin} min timeout · ${capPart} · ${mcpPart}`
  }, [timeoutMinutesInput, maxCostPerRun, gitseedMcpMode, agentHasGitSeedMcp])

  const advancedBadges = useMemo(() => {
    const pills: string[] = []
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
    if (
      skipUnchanged &&
      projectId !== '__org__' &&
      workspaceMode !== 'no_repo'
    ) {
      pills.push('Skip unchanged')
    }
    return pills
  }, [inputSchema.length, additionalSkills.length, skipUnchanged, projectId, workspaceMode])

  const submitDisabled =
    isSaving || (schedulePreview !== null && !schedulePreview.valid)

  const fieldLabelClass =
    'block text-xs font-semibold text-zinc-700 dark:text-zinc-300 mb-1.5'
  const inputClass =
    'w-full h-10 px-3 text-sm rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:ring-2 focus:ring-teal-500/25 focus:border-teal-500'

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
      <form onSubmit={handleSubmit} className="flex flex-col gap-4">
        {errorMessage && (
          <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-xs text-rose-600 dark:text-rose-400 font-medium">
            {errorMessage}
          </div>
        )}

        {!isEditing && (
          <RoutineTemplateGrid
            selectedPresetId={selectedPreset}
            expanded={templatePickerExpanded}
            onExpandChange={setTemplatePickerExpanded}
            hasCustomEdits={hasCustomEdits}
            onApplyPreset={applyPreset}
            onStartBlank={handleStartBlank}
          />
        )}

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
          <div className="mt-1.5 flex items-center justify-between gap-2 flex-wrap text-xs text-zinc-500 dark:text-zinc-400">
            <span>
              Ask the agent to save files to{' '}
              <code className="font-mono text-zinc-700 dark:text-zinc-300">
                /workspace/.gitseed/artifacts/
              </code>{' '}
              and they&apos;ll be attached to each run.
            </span>
            <button
              type="button"
              onClick={insertArtifactsSnippet}
              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg bg-zinc-100 dark:bg-zinc-800 hover:bg-teal-500/10 text-teal-700 dark:text-teal-300 border border-zinc-200 dark:border-zinc-700 font-semibold transition cursor-pointer shrink-0"
            >
              <Plus size={11} />
              <span>Insert</span>
            </button>
          </div>
        </div>

        <RoutineScheduleSection
          scheduleTab={scheduleTab}
          onSelectScheduleTab={setScheduleTab}
          enabled={enabled}
          onChangeEnabled={setEnabled}
          presetCadence={presetCadence}
          onChangePresetCadence={setPresetCadence}
          presetHour={presetHour}
          presetMinute={presetMinute}
          onChangePresetTime={(hh, mm) => {
            setPresetHour(hh)
            setPresetMinute(mm)
          }}
          onChangePresetMinute={setPresetMinute}
          presetWeekday={presetWeekday}
          onChangePresetWeekday={setPresetWeekday}
          presetMonthDay={presetMonthDay}
          onChangePresetMonthDay={setPresetMonthDay}
          customCron={customCron}
          onChangeCustomCron={setCustomCron}
          timezone={timezone}
          timezoneOptions={timezoneOptions}
          onChangeTimezone={setTimezone}
          schedulePreview={schedulePreview}
        />

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
          <div>
            <label className={fieldLabelClass}>
              Agent <span className="text-rose-500">*</span>
            </label>
            <RoutineAgentPicker
              agentId={agentId}
              onSelectAgent={setAgentId}
              enabledAgents={enabledAgents}
              fallbackAssignedAgent={fallbackAssignedAgent}
              hasUnavailableAgentId={hasUnavailableAgentId}
              unavailableAgentId={routineToEdit?.agent_id || null}
              backends={backends}
            />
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
                <option value="branch_pr">Branch &amp; PR (push changes)</option>
                <option value="no_repo">No repository clone</option>
              </select>
            )}
          </div>
        </div>

        <RoutineCapabilitiesSection
          gitseedMcpMode={gitseedMcpMode}
          onChangeGitseedMcpMode={setGitseedMcpMode}
          agentHasGitSeedWriteMcp={agentHasGitSeedWriteMcp}
          seedStartMode={seedStartMode}
          onChangeSeedStartMode={setSeedStartMode}
          maxSeedsPerRun={maxSeedsPerRun}
          onChangeMaxSeedsPerRun={setMaxSeedsPerRun}
          externalToolBackends={externalToolBackends}
          additionalTools={additionalTools}
          onToggleAdditionalTool={(toolId) =>
            setAdditionalTools((prev) =>
              prev.includes(toolId)
                ? prev.filter((id) => id !== toolId)
                : [...prev, toolId]
            )
          }
          onClearAdditionalTools={() => setAdditionalTools([])}
          onNavigateToBackends={() => {
            onClose()
            setActiveView(VIEWS.BACKENDS)
          }}
        />

        <RoutineAdvancedSection
          advancedOpen={advancedOpen}
          onToggleAdvancedOpen={() => setAdvancedOpen((prev) => !prev)}
          limitsSummary={limitsSummary}
          advancedBadges={advancedBadges}
          costCapInputRef={costCapInputRef}
          projectId={projectId}
          workspaceMode={workspaceMode}
          description={description}
          onChangeDescription={setDescription}
          refBranch={refBranch}
          onChangeRefBranch={setRefBranch}
          gitseedMcpMode={gitseedMcpMode}
          onChangeGitseedMcpMode={setGitseedMcpMode}
          agentHasGitSeedMcp={agentHasGitSeedMcp}
          showSeedStartControl={showSeedStartControl}
          seedStartMode={seedStartMode}
          onChangeSeedStartMode={setSeedStartMode}
          maxSeedsPerRun={maxSeedsPerRun}
          onChangeMaxSeedsPerRun={setMaxSeedsPerRun}
          skipUnchanged={skipUnchanged}
          onChangeSkipUnchanged={setSkipUnchanged}
          includePreviousArtifacts={includePreviousArtifacts}
          onChangeIncludePreviousArtifacts={setIncludePreviousArtifacts}
          overlapPolicy={overlapPolicy}
          onChangeOverlapPolicy={setOverlapPolicy}
          timeoutMinutesInput={timeoutMinutesInput}
          onChangeTimeoutMinutesInput={setTimeoutMinutesInput}
          onBlurTimeoutMinutesInput={handleBlurTimeoutMinutes}
          maxCostPerRun={maxCostPerRun}
          onChangeMaxCostPerRun={setMaxCostPerRun}
          autoPauseFailures={autoPauseFailures}
          onChangeAutoPauseFailures={setAutoPauseFailures}
          inputSchema={inputSchema}
          onAddInputParam={addInputParam}
          onUpdateInputParam={updateInputParam}
          onRemoveInputParam={removeInputParam}
          onInsertPromptToken={insertPromptToken}
          availableSkills={availableSkills}
          selectedAgentObj={selectedAgentObj}
          additionalSkills={additionalSkills}
          onToggleAdditionalSkill={(skillId) =>
            setAdditionalSkills((prev) =>
              prev.includes(skillId)
                ? prev.filter((id) => id !== skillId)
                : [...prev, skillId]
            )
          }
          onNavigateToSkills={() => {
            onClose()
            setActiveView(VIEWS.AGENTS, { tab: 'skills' })
          }}
        />

        <div className="flex items-center justify-end gap-2.5 pt-2.5 border-t border-zinc-200 dark:border-zinc-800">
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

          {isEditing ? (
            <Button
              type="submit"
              variant="primary"
              size="sm"
              isDisabled={submitDisabled}
              className="rounded-xl text-xs font-semibold px-4 inline-flex items-center gap-1.5 shadow-sm shadow-teal-600/20 cursor-pointer"
            >
              {isSaving && <Loader2 size={13} className="animate-spin" />}
              <span>Save Changes</span>
            </Button>
          ) : (
            <div ref={submitMenuRef} className="relative inline-flex">
              <button
                type="submit"
                disabled={submitDisabled}
                className="h-9 px-3.5 rounded-l-xl bg-teal-600 hover:bg-teal-500 disabled:opacity-50 disabled:cursor-not-allowed text-white text-xs font-semibold inline-flex items-center gap-1.5 shadow-sm shadow-teal-600/20 transition cursor-pointer"
              >
                {isSaving && <Loader2 size={13} className="animate-spin" />}
                <span>
                  {runImmediately ? 'Create & run now' : 'Create without running'}
                </span>
              </button>
              <button
                type="button"
                disabled={submitDisabled}
                onClick={() => setSubmitMenuOpen((prev) => !prev)}
                aria-label="Choose create action"
                aria-haspopup="menu"
                aria-expanded={submitMenuOpen}
                className="h-9 px-2 rounded-r-xl bg-teal-600 hover:bg-teal-500 disabled:opacity-50 disabled:cursor-not-allowed text-white border-l border-teal-500/60 inline-flex items-center justify-center transition cursor-pointer"
              >
                <ChevronDown size={13} />
              </button>

              {submitMenuOpen && (
                <div
                  role="menu"
                  className="absolute right-0 bottom-full mb-1.5 z-50 w-64 rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700/80 shadow-xl py-1.5"
                >
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setRunImmediately(true)
                      setSubmitMenuOpen(false)
                      if (!submitDisabled) {
                        void submitRoutine(true)
                      }
                    }}
                    className="w-full px-3 py-2 text-left hover:bg-zinc-100 dark:hover:bg-zinc-800 transition flex items-start justify-between gap-2 cursor-pointer"
                  >
                    <div className="flex flex-col gap-0.5">
                      <span
                        className={`text-xs font-semibold ${
                          runImmediately
                            ? 'text-teal-600 dark:text-teal-400'
                            : 'text-zinc-900 dark:text-zinc-100'
                        }`}
                      >
                        Create &amp; run now
                      </span>
                      <span className="text-xs text-zinc-500 dark:text-zinc-400">
                        Create the routine and start its first run immediately
                      </span>
                    </div>
                    {runImmediately && (
                      <Check
                        size={14}
                        className="shrink-0 mt-0.5 text-teal-600 dark:text-teal-400"
                      />
                    )}
                  </button>

                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setRunImmediately(false)
                      setSubmitMenuOpen(false)
                      if (!submitDisabled) {
                        void submitRoutine(false)
                      }
                    }}
                    className="w-full px-3 py-2 text-left hover:bg-zinc-100 dark:hover:bg-zinc-800 transition flex items-start justify-between gap-2 cursor-pointer"
                  >
                    <div className="flex flex-col gap-0.5">
                      <span
                        className={`text-xs font-semibold ${
                          !runImmediately
                            ? 'text-teal-600 dark:text-teal-400'
                            : 'text-zinc-900 dark:text-zinc-100'
                        }`}
                      >
                        Create without running
                      </span>
                      <span className="text-xs text-zinc-500 dark:text-zinc-400">
                        Save the routine and wait for its schedule or manual trigger
                      </span>
                    </div>
                    {!runImmediately && (
                      <Check
                        size={14}
                        className="shrink-0 mt-0.5 text-teal-600 dark:text-teal-400"
                      />
                    )}
                  </button>
                </div>
              )}
            </div>
          )}
        </div>
      </form>
    </Modal>
  )
}
