import { api } from '../api/client'
import {
  SEED_NEEDS_ATTENTION_STATUSES,
  SEED_OPEN_STATUSES,
} from '../constants'
import { canUserContributeToProject, canUserManageProject } from './projects'
import type {
  Agent,
  Backend,
  PolicyDefinition,
  Project,
  ProjectMember,
  ProjectRepository,
  Seed,
  SeedAutonomy,
  SeedStage,
  SeedStatus,
  StagePolicy,
  TaskStatus,
  User,
  WorkflowTrack,
} from '../types'

export const SEED_STAGE_ORDER: SeedStage[] = [
  'ideate',
  'plan',
  'execute',
  'review',
  'merge',
]

export const STAGE_LABELS: Record<SeedStage, string> = {
  ideate: 'Ideate',
  plan: 'Plan',
  execute: 'Execute',
  review: 'Review',
  merge: 'Merge',
}

export const STATUS_LABELS: Record<SeedStatus, string> = {
  staged: 'Staged',
  queued: 'Queued',
  running: 'Running',
  awaiting_approval: 'Awaiting Approval',
  blocked: 'Blocked',
  failed: 'Failed',
  stopped: 'Stopped',
  merged: 'Merged',
  closed: 'Closed',
}

export const AUTONOMY_LABELS: Record<SeedAutonomy, string> = {
  manual: 'Manual',
  supervised: 'Supervised',
  autonomous: 'Autonomous',
}

export const WORKFLOW_TRACK_LABELS: Record<WorkflowTrack, string> = {
  streamlined: 'Streamlined',
  full: 'Full SDLC',
  fast_track: 'Fast-Track',
}

export const WORKFLOW_TRACK_DESCRIPTIONS: Record<WorkflowTrack, string> = {
  streamlined:
    'Runs all 5 stages cleanly: fuses Ideate → Plan into one combined Spec & Plan gate and auto-advances Review → Merge when @reviewer approves (2 human stops).',
  full:
    'Ideate → Plan → Execute → Review → Merge with dedicated human gates at every configured stage.',
  fast_track:
    'Skips Ideate and Plan; @coder starts coding directly in /workspace.',
}

export const AUTONOMY_DESCRIPTIONS: Record<SeedAutonomy, string> = {
  manual:
    'Every stage waits for a person, even ones the policy would approve automatically.',
  supervised:
    'Follows your stage policies: pauses at every gate they require.',
  autonomous:
    'Skips gates the policy marks as auto-approvable. Gates that always require a person, like Merge by default, still stop.',
}

export const TASK_STATUS_LABELS: Record<TaskStatus, string> = {
  pending: 'Pending',
  running: 'Running',
  done: 'Done',
  failed: 'Failed',
  skipped: 'Skipped',
}

export function getSeedStatusClasses(status: SeedStatus): string {
  switch (status) {
    case 'staged':
      return 'bg-indigo-500/10 text-indigo-700 dark:text-indigo-300 border-indigo-500/25'
    case 'running':
      return 'bg-sky-500/10 text-sky-700 dark:text-sky-300 border-sky-500/25'
    case 'queued':
      return 'bg-zinc-500/10 text-zinc-700 dark:text-zinc-300 border-zinc-400/25'
    case 'awaiting_approval':
      return 'bg-amber-500/10 text-amber-700 dark:text-amber-300 border-amber-500/25'
    case 'blocked':
    case 'failed':
      return 'bg-rose-500/10 text-rose-700 dark:text-rose-300 border-rose-500/25'
    case 'merged':
      return 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 border-emerald-500/25'
    case 'stopped':
    case 'closed':
      return 'bg-zinc-200/70 dark:bg-zinc-800/70 text-zinc-500 dark:text-zinc-400 border-zinc-300/70 dark:border-zinc-700/70'
    default:
      return 'bg-zinc-500/10 text-zinc-700 dark:text-zinc-300 border-zinc-400/25'
  }
}

export function getTaskStatusClasses(status: TaskStatus): string {
  switch (status) {
    case 'done':
      return 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 border-emerald-500/25'
    case 'running':
      return 'bg-sky-500/10 text-sky-700 dark:text-sky-300 border-sky-500/25'
    case 'failed':
      return 'bg-rose-500/10 text-rose-700 dark:text-rose-300 border-rose-500/25'
    case 'skipped':
      return 'bg-zinc-200/60 dark:bg-zinc-800/60 text-zinc-500 dark:text-zinc-400 border-zinc-300/60 dark:border-zinc-700/60'
    case 'pending':
    default:
      return 'bg-zinc-500/10 text-zinc-600 dark:text-zinc-400 border-zinc-400/25'
  }
}

export function isSeedOpen(seed: Seed): boolean {
  return SEED_OPEN_STATUSES.has(seed.status)
}

export interface EffectiveSeedPolicyOptions {
  seedPolicyId?: string | null
  policyDefinitions?: PolicyDefinition[]
  seedProjectPolicies?: StagePolicy[] | null
}

export function getEffectiveSeedPolicies(
  projectId: string,
  projectPoliciesByProject: Record<string, StagePolicy[]>,
  orgPolicies: StagePolicy[],
  options?: EffectiveSeedPolicyOptions
): StagePolicy[] {
  if (options?.seedProjectPolicies && options.seedProjectPolicies.length > 0) {
    return options.seedProjectPolicies
  }
  const targetPolicyId = options?.seedPolicyId?.trim() || null
  const projPols = projectPoliciesByProject[projectId]
  if (targetPolicyId) {
    if (
      projPols &&
      projPols.length > 0 &&
      projPols[0]?.policy_id === targetPolicyId
    ) {
      return projPols
    }
    const matchedDef = options?.policyDefinitions?.find(
      (d) => d.id === targetPolicyId || d.slug === targetPolicyId
    )
    if (matchedDef && matchedDef.stages.length > 0) {
      return matchedDef.stages
    }
  }
  if (projPols && projPols.length > 0) return projPols
  return orgPolicies
}

export function doesSeedStageRequireGate(
  seed: Pick<Seed, 'autonomy' | 'workflow_track'>,
  stage: SeedStage,
  policy?: StagePolicy | null,
  allPolicies?: StagePolicy[]
): boolean {
  if (policy && !policy.enabled) return false
  if (seed.autonomy === 'manual') return true

  const track = seed.workflow_track || 'full'
  if (track === 'streamlined') {
    if (stage === 'ideate') {
      const planPol = allPolicies?.find((p) => p.stage === 'plan')
      if (!planPol || planPol.enabled) {
        return false
      }
    }
    if (stage === 'review') {
      return false
    }
  }

  const baseRequires = Boolean(policy?.requires_approval)
  if (!baseRequires) return false
  if (seed.autonomy === 'autonomous' && policy?.allow_auto_approve) {
    return false
  }
  return true
}

/**
 * The approvals a new seed will wait for, in order, such as "Spec & plan → Merge".
 * Null while the policies are still loading.
 */
export function describeSeedApprovals(
  seed: Pick<Seed, 'autonomy' | 'workflow_track'>,
  policies: StagePolicy[]
): string | null {
  if (policies.length === 0) return null
  const stages: Array<[SeedStage, string]> = [
    ['ideate', 'Spec'],
    ['plan', 'Plan'],
    ['execute', 'Code'],
    ['review', 'Review'],
    ['merge', 'Merge'],
  ]
  const skipped = seed.workflow_track === 'fast_track' ? 2 : 0
  const gates = stages.slice(skipped).filter(([stage]) =>
    doesSeedStageRequireGate(
      seed,
      stage,
      policies.find((p) => p.stage === stage),
      policies
    )
  )
  const labels = gates.map(([, label]) => label)
  if (
    seed.workflow_track === 'streamlined' &&
    labels.includes('Plan') &&
    !labels.includes('Spec')
  ) {
    labels[labels.indexOf('Plan')] = 'Spec & plan'
  }
  return labels.join(' → ') || 'None'
}

export function canUserDecideSeedStage(
  user: User | null,
  project: Project | null | undefined,
  policy?: StagePolicy | null,
  members: ProjectMember[] = [],
  stageOverride?: SeedStage | null
): boolean {
  if (!user || !project || project.archived_at) return false
  if (user.org_role === 'admin' || canUserManageProject(user, project, members)) {
    return true
  }
  if (!canUserContributeToProject(user, project, members)) return false

  const member = members.find((m) => m.user_id === user.id)
  const allowedStages =
    member?.allowed_stages !== undefined
      ? member.allowed_stages
      : project.my_allowed_stages !== undefined
        ? project.my_allowed_stages
        : null
  const targetStage = stageOverride ?? policy?.stage ?? null
  if (Array.isArray(allowedStages)) {
    return targetStage ? allowedStages.includes(targetStage) : allowedStages.length > 0
  }

  if (policy?.min_approver_role === 'maintainer') {
    return false
  }
  return true
}

export function canUserApproveSeedStage(
  user: User | null,
  project: Project | null | undefined,
  seed: Seed,
  policy?: StagePolicy | null,
  codeEditorUserIds?: ReadonlySet<string> | string[],
  members: ProjectMember[] = []
): boolean {
  if (!canUserDecideSeedStage(user, project, policy, members, seed.stage)) return false
  if (!user) return false
  if (policy && policy.allow_self_approval === false) {
    if (seed.created_by === user.id) {
      return false
    }
    if (
      (seed.stage === 'review' || seed.stage === 'merge') &&
      codeEditorUserIds
    ) {
      const editedByUser = Array.isArray(codeEditorUserIds)
        ? codeEditorUserIds.includes(user.id)
        : codeEditorUserIds.has(user.id)
      if (editedByUser) {
        return false
      }
    }
  }
  return true
}

export interface SeedUserAttentionContext {
  user: User | null
  projectsById?: ReadonlyMap<string, Project>
  projects?: Project[]
  projectMembersByProject?: Record<string, ProjectMember[]>
  projectPoliciesByProject?: Record<string, StagePolicy[]>
  orgPolicies?: StagePolicy[]
  policyDefinitions?: PolicyDefinition[]
}

/**
 * Determines whether a seed requires *this specific user's* action in "Needs You" queues and badges.
 * - `awaiting_approval`: true only when the user is authorized to approve the seed's current stage gate
 *   (accounting for Org Admin, Project Maintainer, Viewer, `allowed_stages` role presets such as Idea Contributor
 *   / Product Strategist / Delivery Architect, `min_approver_role`, and `allow_self_approval`).
 * - `blocked` / `failed`: true for Org Admins, Project Maintainers, unrestricted Developers, and scoped contributors
 *   whose `allowed_stages` includes the seed's current stage; false for Viewers and Idea Contributors (`allowed_stages: []`).
 */
export function doesSeedNeedUserAttention(
  seed: Seed,
  context?: SeedUserAttentionContext
): boolean {
  if (!SEED_NEEDS_ATTENTION_STATUSES.has(seed.status)) return false
  if (!context) return true

  const { user } = context
  if (!user) return false

  const project = context.projectsById
    ? context.projectsById.get(seed.project_id)
    : context.projects?.find((p) => p.id === seed.project_id)
  if (project?.archived_at) return false
  if (!project) return user.org_role === 'admin'

  const members = context.projectMembersByProject?.[seed.project_id] || []
  const effectivePolicies = getEffectiveSeedPolicies(
    seed.project_id,
    context.projectPoliciesByProject || {},
    context.orgPolicies || [],
    {
      seedPolicyId: seed.policy_id,
      policyDefinitions: context.policyDefinitions,
    }
  )
  const stagePolicy =
    effectivePolicies.find((p) => p.stage === seed.stage) || null

  if (seed.status === 'awaiting_approval') {
    return canUserApproveSeedStage(
      user,
      project,
      seed,
      stagePolicy,
      undefined,
      members
    )
  }

  // Operational failures / budget blocks (`blocked` | `failed`)
  if (
    user.org_role === 'admin' ||
    canUserManageProject(user, project, members)
  ) {
    return true
  }
  if (!canUserContributeToProject(user, project, members)) {
    return false
  }
  const member = members.find((m) => m.user_id === user.id)
  const allowedStages =
    member?.allowed_stages !== undefined
      ? member.allowed_stages
      : project.my_allowed_stages !== undefined
        ? project.my_allowed_stages
        : null
  if (Array.isArray(allowedStages)) {
    return allowedStages.includes(seed.stage)
  }
  return true
}

const STAGE_ROLE_SLUGS: Record<SeedStage, string> = {
  ideate: 'ideator',
  plan: 'planner',
  execute: 'coder',
  review: 'reviewer',
  merge: 'merger',
}

export function resolveStageRunAgent(
  stage: SeedStage,
  policy: StagePolicy | null | undefined,
  agents: Agent[]
): Agent | undefined {
  if (policy?.agent_id) {
    const configured = agents.find(
      (a) => a.id === policy.agent_id && a.kind === 'stage' && !a.archived_at && a.enabled
    )
    if (configured) return configured
  }
  const stageAgents = agents.filter(
    (a) => a.kind === 'stage' && !a.archived_at && a.enabled
  )
  const roleSlug = STAGE_ROLE_SLUGS[stage]
  const matchingStageAgent = stageAgents.find((a) => {
    const h = a.handle.toLowerCase()
    return (
      h === roleSlug ||
      h.endsWith(`-${roleSlug}`) ||
      Boolean(a.template && a.template.toLowerCase() === roleSlug)
    )
  })
  return matchingStageAgent || stageAgents[0]
}

export function resolveProjectCloneUrl(
  project?: Project | null,
  repos?: ProjectRepository[],
  backends?: Backend[]
): string | null {
  if (!project || !repos || repos.length === 0) return null
  const primary = repos.find((r) => r.is_primary) || repos[0]
  if (!primary?.full_name) return null
  const backend = backends?.find((b) => b.id === primary.backend_id)
  if (backend?.endpoint) {
    try {
      const u = new URL(backend.endpoint)
      if (u.hostname === 'api.github.com') {
        return `https://github.com/${primary.full_name}.git`
      }
      return `${u.origin}/${primary.full_name}.git`
    } catch {
      // Fallback below
    }
  }
  if (backend?.provider === 'gitlab') {
    return `https://gitlab.com/${primary.full_name}.git`
  }
  return `https://github.com/${primary.full_name}.git`
}

export async function unblockSeedBudget(
  seed: Pick<
    Seed,
    'id' | 'spent' | 'budget_cap' | 'blocked_reason' | 'checkpoint_approved_through'
  >,
  actions: Pick<typeof api.seeds, 'approveCheckpoint' | 'update'> = api.seeds
): Promise<Seed> {
  const currentSpent = parseFloat(seed.spent || '0')
  const currentCap = seed.budget_cap ? parseFloat(seed.budget_cap) : null
  const isCheckpointBlock =
    seed.blocked_reason?.toLowerCase().includes('checkpoint') ?? false

  if (isCheckpointBlock) {
    const prevApproved = parseFloat(seed.checkpoint_approved_through || '0')
    const nextThreshold = Math.max(currentSpent, prevApproved) + 25
    return actions.approveCheckpoint(seed.id, nextThreshold)
  }
  const nextCap = Math.max(currentSpent, currentCap || 0) + 25
  return actions.update(seed.id, { budget_cap: nextCap })
}


