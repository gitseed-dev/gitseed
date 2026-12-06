import type {
  RoutineGitSeedMCPMode,
  RoutineInputParameter,
  RoutineWorkspaceMode,
} from '../../../types'

export type ScheduleTabMode = 'preset' | 'cron' | 'manual'
export type PresetCadence = 'hourly' | 'daily' | 'weekdays' | 'weekly' | 'monthly'

export interface EditableRoutineInputParam extends RoutineInputParameter {
  _uid: string
  optionsText: string
}

export interface RoutineTemplatePreset {
  id: string
  label: string
  name: string
  description: string
  defaultsSummary: string
  featured: boolean
  workspaceMode: RoutineWorkspaceMode
  gitseedMcpMode: RoutineGitSeedMCPMode
  maxSeedsPerRun?: number
  skipUnchanged: boolean
  cadence: PresetCadence
  weekday?: string
  hour: string
  minute: string
  prompt: string
}

export const ROUTINE_PRESETS: RoutineTemplatePreset[] = [
  {
    id: 'security-audit',
    label: 'Security & CVE Sweep',
    name: 'Nightly Security & Dependency Sweep',
    description:
      'Audit lockfiles and new commits for CVEs, secrets, and risky patterns.',
    defaultsSummary: 'Weekdays 02:00 · read-only',
    featured: true,
    workspaceMode: 'read_only',
    gitseedMcpMode: 'read_only',
    maxSeedsPerRun: 0,
    skipUnchanged: true,
    cadence: 'weekdays',
    hour: '02',
    minute: '00',
    prompt:
      'Inspect changes since {{last_successful_run_at}} and audit dependency manifests / lockfiles for high-severity CVEs, hardcoded secrets, or unsafe patterns.\n\nCross-check open Seeds so you do not re-report already tracked issues. Report concrete findings with file paths and draft `proposed_seeds` only when code changes are warranted.',
  },
  {
    id: 'docs-drift',
    label: 'Docs & Spec Drift Check',
    name: 'Documentation & Spec Drift Check',
    description:
      'Compare merged code changes against README, specs, and docs.',
    defaultsSummary: 'Weekdays 18:00 · read-only',
    featured: true,
    workspaceMode: 'read_only',
    gitseedMcpMode: 'read_only',
    maxSeedsPerRun: 0,
    skipUnchanged: true,
    cadence: 'weekdays',
    hour: '18',
    minute: '00',
    prompt:
      'Compare repository commits since {{last_successful_run_at}} against `README.md`, `AGENTS.md`, `docs/`, and locked Seed specifications.\n\nFlag any outdated CLI flags, changed API schemas, or undocumented configuration variables under `findings`.',
  },
  {
    id: 'seed-triage',
    label: 'Failed Run Triage',
    name: 'Morning Failed Run Triage',
    description:
      'Inspect failed or blocked seeds and post concise root-cause comments.',
    defaultsSummary: 'Weekdays 08:30 · seed comments',
    featured: true,
    workspaceMode: 'no_repo',
    gitseedMcpMode: 'triage_write',
    maxSeedsPerRun: 0,
    skipUnchanged: false,
    cadence: 'weekdays',
    hour: '08',
    minute: '30',
    prompt:
      'Use the GitSeed Control Plane MCP tools (`list_seeds`, `list_runs`, `get_run_logs`) to inspect any Seeds currently in `failed` or `blocked` status.\n\nFor newly failed runs since {{last_successful_run_at}}, analyze the failure logs, summarize root causes in your report, and post a concise diagnostic comment on the Seed if helpful.',
  },
  {
    id: 'receipt-audit',
    label: 'Receipt Audit',
    name: 'Weekly Governance Receipt Audit',
    description:
      'Verify signed Ed25519 receipts on merged PRs and flag unsigned merges.',
    defaultsSummary: 'Fridays 16:00 · read-only + MCP',
    featured: true,
    workspaceMode: 'read_only',
    gitseedMcpMode: 'read_only',
    maxSeedsPerRun: 0,
    skipUnchanged: false,
    cadence: 'weekly',
    weekday: '5',
    hour: '16',
    minute: '00',
    prompt:
      'Verify governance provenance for all changes merged to the default branch since {{last_successful_run_at}}:\n1. Inspect merged commits in `/workspace` and cross-reference merged Seeds via GitSeed MCP (`list_seeds`, `get_seed_receipt`).\n2. Confirm each merged Seed/PR has an Ed25519-signed governance receipt (`gitseed.receipt.v1`) with matching commit SHA and required approvals.\n3. Flag any direct pushes, missing receipts, or unverified merges under `findings`.',
  },
  {
    id: 'weekly-digest',
    label: 'Weekly Engineering Digest',
    name: 'Weekly Delivery & Spend Digest',
    description:
      'Summarize merged seeds, active work, and project spend over the past 7 days.',
    defaultsSummary: 'Fridays 16:00 · read-only',
    featured: false,
    workspaceMode: 'no_repo',
    gitseedMcpMode: 'read_only',
    maxSeedsPerRun: 0,
    skipUnchanged: false,
    cadence: 'weekly',
    weekday: '5',
    hour: '16',
    minute: '00',
    prompt:
      'Generate a concise weekly engineering digest as of {{date}}:\n1. Summarize Seeds merged and closed over the past 7 days.\n2. Highlight any Seeds awaiting human approval or blocked.\n3. Note overall run reliability and key accomplishments.',
  },
]

export const COMMON_TIMEZONES = [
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

export function detectBrowserTimezone(): string {
  try {
    const tz = Intl.DateTimeFormat().resolvedOptions().timeZone
    return tz || 'UTC'
  } catch {
    return 'UTC'
  }
}

export function buildPresetCron(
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
