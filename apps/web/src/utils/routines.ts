import type {
  CreateRoutinePayload,
  Routine,
  RoutineOutcome,
  RoutineRecentRunSummary,
  RoutineRunStatus,
} from '../types'

export const ROUTINE_WORKSPACE_LABELS: Record<Routine['workspace_mode'], string> = {
  no_repo: 'No Repo Clone',
  read_only: 'Read-Only Clone',
  branch_pr: 'Branch & PR',
}

export const ROUTINE_MCP_MODE_LABELS: Record<Routine['gitseed_mcp_mode'], string> = {
  inherit: 'Agent Default',
  off: 'Off',
  read_only: 'Read-Only',
  triage_write: 'Triage & Seed Write',
}

export const ROUTINE_SEED_START_LABELS: Record<Routine['seed_start_mode'], string> = {
  staged: 'Staged',
  auto_start: 'Auto-Start',
  inherit_project: 'Project Default',
}

export function buildDuplicateRoutinePayload(routine: Routine): CreateRoutinePayload {
  return {
    project_id: routine.project_id,
    name: `${routine.name} (Copy)`,
    description: routine.description,
    enabled: false,
    agent_id: routine.agent_id,
    additional_skills: [...(routine.additional_skills || [])],
    additional_tools: [...(routine.additional_tools || [])],
    gitseed_mcp_mode: routine.gitseed_mcp_mode,
    seed_start_mode: routine.seed_start_mode,
    max_seeds_per_run: routine.max_seeds_per_run,
    workspace_mode: routine.workspace_mode,
    ref: routine.ref,
    skip_if_repo_unchanged: routine.skip_if_repo_unchanged,
    include_previous_artifacts: routine.include_previous_artifacts ?? true,
    prompt: routine.prompt,
    input_schema: (routine.input_schema || []).map((param) => ({
      ...param,
      ...(param.options ? { options: [...param.options] } : {}),
    })),
    schedule_cron: routine.schedule_cron,
    timezone: routine.timezone,
    overlap_policy: routine.overlap_policy,
    timeout_minutes: routine.timeout_minutes,
    max_attempts: routine.max_attempts,
    max_cost_per_run: routine.max_cost_per_run,
    auto_pause_after_failures: routine.auto_pause_after_failures,
  }
}

export const ROUTINE_ACTIVE_RUN_STATUSES: ReadonlySet<RoutineRunStatus> = new Set([
  'queued',
  'starting',
  'running',
])

export function isRoutineRunActive(status: RoutineRunStatus | null | undefined): boolean {
  return Boolean(status && ROUTINE_ACTIVE_RUN_STATUSES.has(status))
}

export function parseRoutineBooleanInput(val: unknown): boolean {
  if (typeof val === 'boolean') return val
  if (typeof val === 'number') return val !== 0
  if (typeof val === 'string') {
    return ['1', 'true', 'yes', 'on'].includes(val.trim().toLowerCase())
  }
  return false
}

export function isRoutineFindingsAcknowledged(routine: Routine): boolean {
  if (routine.findings_acknowledged) return true
  const wm = routine.state_watermark
  return Boolean(wm && typeof wm === 'object' && wm.findings_acknowledged)
}

export function routineNeedsAttention(routine: Routine): boolean {
  if (routine.archived_at) return false
  if (
    routine.last_run_status === 'failed' ||
    routine.last_run_status === 'timed_out'
  ) {
    return true
  }
  if (
    routine.last_outcome === 'findings' &&
    !isRoutineFindingsAcknowledged(routine)
  ) {
    return true
  }
  if (!routine.enabled && routine.consecutive_failures > 0) {
    return true
  }
  return false
}

export function routineHasCriticalFailure(routine: Routine): boolean {
  if (routine.archived_at) return false
  return (
    routine.last_run_status === 'failed' ||
    routine.last_run_status === 'timed_out' ||
    (!routine.enabled && routine.consecutive_failures > 0)
  )
}

export function formatCountdownTo(
  iso: string | null | undefined,
  nowMs: number = Date.now()
): string {
  if (!iso) return 'Manual only'
  const targetMs = new Date(iso).getTime()
  if (!Number.isFinite(targetMs)) return 'Manual only'
  const diffSec = Math.floor((targetMs - nowMs) / 1000)
  if (diffSec <= 0) return 'Due now'
  if (diffSec < 60) return `in ${diffSec}s`
  const mins = Math.floor(diffSec / 60)
  if (mins < 60) {
    const remSec = diffSec % 60
    return mins < 5 && remSec > 0 ? `in ${mins}m ${remSec}s` : `in ${mins}m`
  }
  const hrs = Math.floor(mins / 60)
  const remMins = mins % 60
  if (hrs < 24) {
    return remMins > 0 ? `in ${hrs}h ${remMins}m` : `in ${hrs}h`
  }
  const days = Math.floor(hrs / 24)
  const remHrs = hrs % 24
  return remHrs > 0 ? `in ${days}d ${remHrs}h` : `in ${days}d`
}

export function formatRunDuration(
  startedAt: string | null | undefined,
  finishedAt: string | null | undefined,
  nowMs: number = Date.now()
): string {
  if (!startedAt) return '—'
  const startMs = new Date(startedAt).getTime()
  const endMs = finishedAt ? new Date(finishedAt).getTime() : nowMs
  if (!Number.isFinite(startMs) || !Number.isFinite(endMs)) return '—'
  const sec = Math.max(0, Math.floor((endMs - startMs) / 1000))
  if (sec < 60) return `${sec}s`
  const mins = Math.floor(sec / 60)
  const remSec = sec % 60
  if (mins < 60) return remSec > 0 ? `${mins}m ${remSec}s` : `${mins}m`
  const hrs = Math.floor(mins / 60)
  const remMins = mins % 60
  return remMins > 0 ? `${hrs}h ${remMins}m` : `${hrs}h`
}

export function getRoutineRunBadgeMeta(
  status: RoutineRunStatus | null | undefined,
  outcome: RoutineOutcome | null | undefined,
  acknowledged: boolean = false
): {
  label: string
  classes: string
  dotClass: string
} {
  if (!status) {
    return {
      label: 'Never run',
      classes:
        'bg-zinc-100 dark:bg-zinc-800/80 text-zinc-500 dark:text-zinc-400 border-zinc-200 dark:border-zinc-700/80',
      dotClass: 'bg-zinc-300 dark:bg-zinc-700',
    }
  }

  switch (status) {
    case 'queued':
      return {
        label: 'Queued',
        classes:
          'bg-sky-500/10 text-sky-700 dark:text-sky-300 border-sky-500/25',
        dotClass: 'bg-sky-400 animate-pulse',
      }
    case 'starting':
      return {
        label: 'Starting',
        classes:
          'bg-sky-500/10 text-sky-700 dark:text-sky-300 border-sky-500/25',
        dotClass: 'bg-sky-500 animate-pulse',
      }
    case 'running':
      return {
        label: 'Running',
        classes:
          'bg-sky-500/15 text-sky-700 dark:text-sky-300 border-sky-500/30',
        dotClass: 'bg-sky-500 animate-pulse',
      }
    case 'skipped':
      return {
        label: 'Skipped · Unchanged',
        classes:
          'bg-zinc-100 dark:bg-zinc-800 text-zinc-600 dark:text-zinc-300 border-zinc-200 dark:border-zinc-700',
        dotClass: 'bg-zinc-400 dark:bg-zinc-500',
      }
    case 'cancelled':
      return {
        label: 'Cancelled',
        classes:
          'bg-zinc-100 dark:bg-zinc-800 text-zinc-600 dark:text-zinc-300 border-zinc-200 dark:border-zinc-700',
        dotClass: 'bg-zinc-400 dark:bg-zinc-500',
      }
    case 'timed_out':
      return {
        label: 'Timed out',
        classes:
          'bg-rose-500/10 text-rose-700 dark:text-rose-300 border-rose-500/30',
        dotClass: 'bg-rose-500',
      }
    case 'failed':
      return {
        label: 'Failed',
        classes:
          'bg-rose-500/10 text-rose-700 dark:text-rose-300 border-rose-500/30',
        dotClass: 'bg-rose-500',
      }
    case 'succeeded':
      if (outcome === 'findings') {
        if (acknowledged) {
          return {
            label: 'Reviewed',
            classes:
              'bg-zinc-100 dark:bg-zinc-800 text-zinc-600 dark:text-zinc-300 border-zinc-200 dark:border-zinc-700',
            dotClass: 'bg-teal-500',
          }
        }
        return {
          label: 'Warning',
          classes:
            'bg-amber-500/12 text-amber-700 dark:text-amber-300 border-amber-500/30',
          dotClass: 'bg-amber-500',
        }
      }
      if (outcome === 'action_taken') {
        return {
          label: 'Passed · Action taken',
          classes:
            'bg-teal-500/12 text-teal-700 dark:text-teal-300 border-teal-500/30',
          dotClass: 'bg-teal-500',
        }
      }
      return {
        label: 'Passed',
        classes:
          'bg-emerald-500/12 text-emerald-700 dark:text-emerald-300 border-emerald-500/30',
        dotClass: 'bg-emerald-500',
      }
  }
}

export function getSparkCellMeta(run: RoutineRecentRunSummary): {
  title: string
  bgClass: string
} {
  const badge = getRoutineRunBadgeMeta(run.status, run.outcome)
  const when = run.started_at || run.created_at
  const dateLabel = when ? new Date(when).toLocaleString() : ''
  return {
    title: `${badge.label}${dateLabel ? ` · ${dateLabel}` : ''}`,
    bgClass: badge.dotClass,
  }
}

export function getSeverityClasses(
  severity: 'info' | 'low' | 'medium' | 'high' | 'critical'
): string {
  switch (severity) {
    case 'critical':
      return 'bg-rose-500/15 text-rose-700 dark:text-rose-300 border-rose-500/35'
    case 'high':
      return 'bg-orange-500/15 text-orange-700 dark:text-orange-300 border-orange-500/35'
    case 'medium':
      return 'bg-amber-500/15 text-amber-700 dark:text-amber-300 border-amber-500/35'
    case 'low':
      return 'bg-sky-500/12 text-sky-700 dark:text-sky-300 border-sky-500/25'
    case 'info':
    default:
      return 'bg-zinc-100 dark:bg-zinc-800 text-zinc-600 dark:text-zinc-300 border-zinc-200 dark:border-zinc-700'
  }
}

