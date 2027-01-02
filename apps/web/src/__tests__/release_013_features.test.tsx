import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import React from 'react'
import { ProjectMembersTab } from '../components/details/project/ProjectMembersTab'
import {
  getLaunchSessionInDock,
  LAUNCH_IN_DOCK_STORAGE_KEY,
  setLaunchSessionInDock,
} from '../components/details/project/NewSessionMenu'
import { ProjectPoliciesTab } from '../components/details/project/ProjectPoliciesTab'
import { RoutineConfigCard } from '../components/details/routine/RoutineConfigCard'
import { SeedDetail } from '../components/details/SeedDetail'
import { SeedGovernanceBanner } from '../components/details/seed/SeedGovernanceBanner'
import { SeedMetadataSidebar } from '../components/details/seed/SeedMetadataSidebar'
import { SessionDock } from '../components/sessions/SessionDock'
import { AutonomyDefaultsCard } from '../components/settings/AutonomyDefaultsCard'
import { GuideView } from '../views/GuideView'
import { PoliciesView } from '../views/PoliciesView'
import {
  formatCleanEndpoint,
  formatProviderName,
  getProviderDefinition,
} from '../utils/backends'
import { buildDuplicateRoutinePayload } from '../utils/routines'
import { computeNamedPolicyUsage } from '../utils/policies'
import {
  canUserApproveSeedStage,
  canUserDecideSeedStage,
  describeSeedApprovals,
  doesSeedNeedUserAttention,
  doesSeedStageRequireGate,
  getEffectiveSeedPolicies,
  type SeedUserAttentionContext,
  WORKFLOW_TRACK_LABELS,
} from '../utils/seeds'
import {
  deriveProjectStageApprovals,
  ROLE_PRESET_LABELS,
  ROLE_PRESET_STAGES,
} from '../utils/users'
import {
  mockAgents,
  mockApprovals,
  mockMembers,
  mockPolicies,
  mockPolicyDefinitions,
  mockProjects,
  mockRepos,
  mockRuns,
  mockSeeds,
  mockUser,
  renderWithProviders,
  setupTestDom,
  sharedQueryClient,
} from './setup'
import { queryKeys } from '../api/queryClient'
import type {
  Agent,
  Backend,
  PolicyDefinition,
  Project,
  ProjectMember,
  Routine,
  Seed,
  SeedAutonomy,
  SessionListItem,
  SessionWorkspaceFilesResponse,
  StagePolicy,
  User,
  WorkflowTrack,
} from '../types'

setupTestDom()

describe('GitSeed 0.1.3 Web UI Features', () => {
  it('enforces per-gate role presets (product_designer, product_architect, product_engineer, feeder) and legacy null compatibility', () => {
    const devUser: User = {
      ...mockUser,
      id: 'u_designer',
      org_role: 'member',
    }
    const project: Project = {
      ...mockProjects[0],
      my_role: 'developer',
    }

    // Legacy null allowed_stages preserves exact 0.1.2 min_approver_role behavior
    const legacyDevMember: ProjectMember = {
      id: 99,
      project_id: project.id,
      user_id: devUser.id,
      email: 'designer@gitseed.dev',
      name: 'Grace Designer',
      preferred_name: 'Grace',
      role: 'developer',
      role_preset: null,
      allowed_stages: null,
      created_at: new Date().toISOString(),
      created_by: 'u1',
      updated_at: new Date().toISOString(),
    }
    const mergePolicyMaintainerOnly = {
      ...mockPolicies[0],
      stage: 'merge' as const,
      enabled: true,
      requires_approval: true,
      min_approver_role: 'maintainer' as const,
    }
    const ideatePolicyDeveloperOk = {
      ...mockPolicies[0],
      stage: 'ideate' as const,
      enabled: true,
      requires_approval: true,
      min_approver_role: 'developer' as const,
    }
    assert.equal(
      canUserDecideSeedStage(devUser, project, ideatePolicyDeveloperOk, [legacyDevMember]),
      true
    )
    assert.equal(
      canUserDecideSeedStage(devUser, project, mergePolicyMaintainerOnly, [legacyDevMember]),
      false
    )

    // Product Designer preset: ideate only
    const designerMember: ProjectMember = {
      ...legacyDevMember,
      role_preset: 'product_designer',
      allowed_stages: ROLE_PRESET_STAGES.product_designer,
    }
    const derivedDesigner = deriveProjectStageApprovals(
      'active',
      'developer',
      mockPolicies,
      designerMember.allowed_stages
    )
    assert.deepEqual(derivedDesigner.stages, ['ideate'])
    assert.equal(
      canUserDecideSeedStage(devUser, project, ideatePolicyDeveloperOk, [designerMember], 'ideate'),
      true
    )
    assert.equal(
      canUserDecideSeedStage(devUser, project, ideatePolicyDeveloperOk, [designerMember], 'plan'),
      false
    )

    // Product Architect preset: ideate, plan (matches backend ROLE_PRESET_STAGE_MAP)
    assert.deepEqual(ROLE_PRESET_STAGES.product_architect, ['ideate', 'plan'])
    assert.deepEqual(ROLE_PRESET_STAGES.product_engineer, ['execute', 'review', 'merge'])

    const architectMember: ProjectMember = {
      ...legacyDevMember,
      role_preset: 'product_architect',
      allowed_stages: ROLE_PRESET_STAGES.product_architect,
    }
    const planSeed: Seed = {
      ...mockSeeds[0],
      created_by: 'u_other',
      stage: 'plan',
    }
    assert.equal(
      canUserApproveSeedStage(
        devUser,
        project,
        planSeed,
        { ...mergePolicyMaintainerOnly, stage: 'plan', allow_self_approval: false },
        [],
        [architectMember]
      ),
      true
    )

    // Product Engineer preset: execute, review, merge (can approve review/merge without maintainer role)
    const engineerMember: ProjectMember = {
      ...legacyDevMember,
      role_preset: 'product_engineer',
      allowed_stages: ROLE_PRESET_STAGES.product_engineer,
    }
    const reviewSeed: Seed = {
      ...mockSeeds[0],
      created_by: 'u_other',
      stage: 'review',
    }
    assert.equal(
      canUserApproveSeedStage(
        devUser,
        project,
        reviewSeed,
        { ...mergePolicyMaintainerOnly, stage: 'review', allow_self_approval: false },
        [],
        [engineerMember]
      ),
      true
    )
    assert.equal(
      canUserDecideSeedStage(devUser, project, ideatePolicyDeveloperOk, [engineerMember], 'ideate'),
      false
    )

    // Pipeline Feeder preset: [] (can contribute seeds, cannot approve any stage gate)
    const feederMember: ProjectMember = {
      ...legacyDevMember,
      role_preset: 'feeder',
      allowed_stages: ROLE_PRESET_STAGES.feeder,
    }
    assert.equal(
      canUserDecideSeedStage(devUser, project, ideatePolicyDeveloperOk, [feederMember], 'ideate'),
      false
    )

    // Render ProjectMembersTab with preset badges
    const membersHtml = renderWithProviders(
      <ProjectMembersTab
        project={project}
        members={[...mockMembers, designerMember]}
        effectivePolicies={mockPolicies}
        canManage
      />
    )
    assert.ok(
      membersHtml.includes(ROLE_PRESET_LABELS.product_designer),
      'Expected Product Designer preset option/label in ProjectMembersTab'
    )
  })

  it('renders Named Policies in PoliciesView and attached Policies in ProjectPoliciesTab', () => {
    const frontierPolicy: PolicyDefinition = {
      ...mockPolicyDefinitions[0],
      id: 'plc_frontier0000',
      slug: 'frontier',
      name: 'Frontier',
      description: 'Frontier reasoning models across all stages',
      is_org_default: false,
      project_count: 1,
    }
    sharedQueryClient.setQueryData(queryKeys.policyDefinitions, [
      mockPolicyDefinitions[0],
      frontierPolicy,
    ])

    try {
      const policiesHtml = renderWithProviders(<PoliciesView />)
      assert.ok(policiesHtml.includes('Default'), 'Expected Default policy card in PoliciesView')
      assert.ok(policiesHtml.includes('Frontier'), 'Expected Frontier policy card in PoliciesView')
      assert.ok(
        policiesHtml.includes('1 project'),
        'Expected active project reference count badge on in-use Named Policy card'
      )

      const projectWithPolicies: Project = {
        ...mockProjects[0],
        attached_policies: [
          {
            policy_id: mockPolicyDefinitions[0].id,
            policy_slug: 'default',
            policy_name: 'Default',
            is_default: true,
            position: 0,
          },
          {
            policy_id: frontierPolicy.id,
            policy_slug: 'frontier',
            policy_name: 'Frontier',
            is_default: false,
            position: 1,
          },
        ],
      }
      const projPoliciesHtml = renderWithProviders(
        <ProjectPoliciesTab
          project={projectWithPolicies}
          effectivePolicies={mockPolicies}
          canManage
        />
      )
      assert.ok(projPoliciesHtml.includes('Default'))
      assert.ok(projPoliciesHtml.includes('Frontier'))

      // Verify Named Policy delete reference guard (`computeNamedPolicyUsage`)
      const projUsage = computeNamedPolicyUsage(
        { ...frontierPolicy, project_count: 0 },
        [projectWithPolicies],
        []
      )
      assert.equal(projUsage.isInUse, true)
      assert.equal(projUsage.effectiveProjectCount, 1)
      assert.equal(projUsage.attachedProjects[0].id, projectWithPolicies.id)

      const openSeedUsage = computeNamedPolicyUsage(
        { ...frontierPolicy, project_count: 0 },
        [],
        [
          {
            ...mockSeeds[0],
            status: 'running',
            policy_id: frontierPolicy.id,
          },
        ]
      )
      assert.equal(openSeedUsage.isInUse, true)
      assert.equal(openSeedUsage.openSeeds.length, 1)

      const closedSeedOnlyUsage = computeNamedPolicyUsage(
        { ...frontierPolicy, project_count: 0 },
        [],
        [
          {
            ...mockSeeds[0],
            status: 'merged',
            policy_id: frontierPolicy.id,
          },
        ]
      )
      assert.equal(closedSeedOnlyUsage.isInUse, false)
    } finally {
      sharedQueryClient.setQueryData(queryKeys.policyDefinitions, mockPolicyDefinitions)
    }
  })

  it('renders Streamlined workflow track, Seed Policy metadata, and Spec & Plan gate banner', () => {
    assert.equal(WORKFLOW_TRACK_LABELS.streamlined, 'Streamlined')

    const defaultsHtml = renderWithProviders(
      <AutonomyDefaultsCard
        defaultAutonomy="supervised"
        onChangeAutonomy={() => {}}
        defaultWorkflowTrack="streamlined"
        onChangeWorkflowTrack={() => {}}
        defaultStageSeeds={false}
        onChangeDefaultStageSeeds={() => {}}
        onConfigurePolicies={() => {}}
      />
    )
    assert.ok(
      defaultsHtml.includes('Streamlined'),
      'Expected Streamlined workflow track option in AutonomyDefaultsCard'
    )

    const streamlinedPlanSeed: Seed = {
      ...mockSeeds[0],
      stage: 'plan',
      status: 'awaiting_approval',
      workflow_track: 'streamlined',
      policy_id: 'plc_frontier0000',
      policy_name: 'Frontier',
    }

    const sidebarHtml = renderWithProviders(
      <SeedMetadataSidebar
        seed={streamlinedPlanSeed}
        project={mockProjects[0]}
        primaryRepo={mockRepos[0]}
        runs={mockRuns}
        canContribute
        autonomyNotice={null}
        onAutonomyChange={() => {}}
        resolveActorName={(_type, id) => id || 'system'}
      />
    )
    assert.ok(
      sidebarHtml.includes('Streamlined'),
      'Expected Streamlined track badge in SeedMetadataSidebar'
    )
    assert.ok(
      sidebarHtml.includes('Frontier'),
      'Expected selected Policy name in SeedMetadataSidebar'
    )

    const planPolicy =
      mockPolicies.find((p) => p.stage === 'plan') || {
        ...mockPolicies[0],
        stage: 'plan' as const,
        enabled: true,
        requires_approval: true,
      }
    const bannerHtml = renderWithProviders(
      <SeedGovernanceBanner
        seed={streamlinedPlanSeed}
        currentPolicy={planPolicy}
        approvals={mockApprovals}
        canApprove
        canContribute
        onRefresh={async () => {}}
      />
    )
    assert.ok(
      bannerHtml.includes('Spec &amp; Plan Stage Gate'),
      'Expected combined Spec & Plan Stage Gate title for Streamlined track at Plan gate'
    )

    const waitingMergeSeed: Seed = {
      ...streamlinedPlanSeed,
      stage: 'merge',
      status: 'awaiting_approval',
      blocked_reason: 'GitHub PR #7 cannot be merged yet: Base branch policy prohibits the merge',
    }
    const waitingHtml = renderWithProviders(
      <SeedGovernanceBanner
        seed={waitingMergeSeed}
        currentPolicy={{ ...planPolicy, stage: 'merge' }}
        approvals={mockApprovals}
        canApprove
        canContribute
        onRefresh={async () => {}}
      />
    )
    assert.ok(
      waitingHtml.includes('Merge waiting'),
      'Expected Merge waiting badge when awaiting_approval seed has blocked_reason'
    )
    assert.ok(
      waitingHtml.includes('Base branch policy prohibits the merge'),
      'Expected blocked_reason to be shown in SeedGovernanceBanner while awaiting approval'
    )
    assert.ok(
      !waitingHtml.includes('Ready to Merge'),
      'Should not show Ready to Merge badge alongside Merge waiting when blocked_reason is set'
    )
    assert.ok(
      waitingHtml.includes('Approve &amp; Merge') &&
        !waitingHtml.includes('Merge Locked (PR Not Ready)'),
      'Approve & Merge button must remain unlocked when awaiting_approval seed has blocked_reason so operator can re-approve'
    )

    const prBlockedHtml = renderWithProviders(
      <SeedGovernanceBanner
        seed={waitingMergeSeed}
        currentPolicy={{ ...planPolicy, stage: 'merge' }}
        approvals={mockApprovals}
        pullRequestStatus={{
          pull_request_url: 'https://github.com/acme/api/pull/7',
          number: 7,
          repository_full_name: 'acme/api',
          provider: 'github',
          state: 'open',
          merged: false,
          merge_commit_sha: null,
          merged_by: null,
          has_conflicts: false,
          approved_by: [],
          ci_status: 'failing',
          ci_summary: '1/2 checks failing',
          review_status: 'approved',
          mergeable_state: 'blocked',
          ready_to_merge: false,
          block_reason: 'Required CI check failing',
        }}
        canApprove
        canContribute
        onRefresh={async () => {}}
      />
    )
    assert.ok(
      prBlockedHtml.includes('Merge Locked (PR Not Ready)'),
      'Approve & Merge button must lock when live pullRequestStatus reports open PR with ready_to_merge=false'
    )

    const localMergeHtml = renderWithProviders(
      <SeedGovernanceBanner
        seed={{ ...waitingMergeSeed, blocked_reason: null }}
        currentPolicy={{ ...planPolicy, stage: 'merge' }}
        approvals={mockApprovals}
        pullRequestStatus={null}
        canApprove
        canContribute
        onRefresh={async () => {}}
      />
    )
    assert.ok(
      localMergeHtml.includes('Ready to merge into the default branch'),
      'Expected local-repo merge copy when pullRequestStatus is null'
    )
  })

  it('formats Amazon Bedrock inference backend definitions and regional endpoints', () => {
    assert.equal(formatProviderName('bedrock'), 'Amazon Bedrock')
    const def = getProviderDefinition('inference', 'bedrock')
    assert.equal(def.value, 'bedrock')
    assert.ok(def.label.startsWith('Amazon Bedrock'))

    const bedrockBackend: Backend = {
      id: 'bnd_bedrock_1',
      name: 'AWS Bedrock Prod',
      type: 'inference',
      provider: 'bedrock',
      endpoint: null,
      config: {
        aws_region: 'us-west-2',
        bedrock_auth_mode: 'iam_ambient',
      },
      secret_keys: [],
      capacity: null,
      access_restricted: false,
      allowed_agent_ids: [],
      enabled: true,
      health: 'healthy',
      health_checked_at: new Date().toISOString(),
      health_latency_ms: 42,
      health_error: null,
      created_at: new Date().toISOString(),
      created_by: 'u1',
      updated_at: new Date().toISOString(),
      updated_by: 'u1',
    }
    const cleanEndpoint = formatCleanEndpoint(bedrockBackend)
    assert.equal(cleanEndpoint, 'bedrock-runtime.us-west-2.amazonaws.com')
  })

  it('preserves and renders include_previous_artifacts on Routines', () => {
    const routine: Routine = {
      id: 'rtn_continuity_1',
      project_id: 'p1',
      slug: 'weekly-audit',
      name: 'Weekly Security Audit',
      description: 'Compare findings against prior run artifacts',
      enabled: true,
      agent_id: 'agt_1',
      additional_skills: [],
      additional_tools: [],
      gitseed_mcp_mode: 'read_only',
      seed_start_mode: 'staged',
      max_seeds_per_run: 3,
      workspace_mode: 'read_only',
      ref: 'main',
      skip_if_repo_unchanged: false,
      include_previous_artifacts: true,
      prompt: 'Inspect /workspace/.gitseed/previous_artifacts/',
      input_schema: [],
      schedule_cron: '0 9 * * 1',
      schedule_summary: 'Every Monday at 09:00',
      timezone: 'UTC',
      next_run_at: null,
      overlap_policy: 'skip',
      timeout_minutes: 30,
      max_attempts: 1,
      max_cost_per_run: '5.00',
      auto_pause_after_failures: 3,
      consecutive_failures: 0,
      last_run_at: null,
      last_run_status: null,
      last_outcome: null,
      findings_acknowledged: false,
      state_watermark: {},
      active_run_id: null,
      recent_runs: [],
      total_runs: 0,
      total_cost: '0.00',
      created_by: 'u1',
      archived_at: null,
      archived_by: null,
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
    }

    const duplicated = buildDuplicateRoutinePayload(routine)
    assert.equal(duplicated.include_previous_artifacts, true)

    const cardHtml = renderWithProviders(
      <RoutineConfigCard
        routine={routine}
        expanded
        onToggleExpanded={() => {}}
      />
    )
    assert.ok(
      cardHtml.includes('Previous Artifacts') || cardHtml.includes('previous_artifacts'),
      'Expected Previous Artifacts continuity row in RoutineConfigCard'
    )
  })

  it('renders 0.1.3 Workflow Tracks, Named Policies, Bedrock, and Role Presets in GuideView', () => {
    const guideHtml = renderWithProviders(<GuideView />)
    assert.ok(
      guideHtml.includes('Workflow Tracks'),
      'Expected Workflow Tracks section in GuideView'
    )
    assert.ok(
      guideHtml.includes('Streamlined') &&
        guideHtml.includes('Full SDLC') &&
        guideHtml.includes('Fast-Track'),
      'Expected all 3 workflow tracks in GuideView'
    )
    assert.ok(
      guideHtml.includes('Named Policies &amp; Stage Gates'),
      'Expected Named Policies & Stage Gates building block card in GuideView'
    )
    assert.ok(
      guideHtml.includes('Amazon Bedrock'),
      'Expected Amazon Bedrock mentioned in GuideView'
    )
    assert.ok(
      guideHtml.includes('Product Architect') &&
        guideHtml.includes('previous_artifacts'),
      'Expected role presets and routine artifact continuity in GuideView'
    )
  })

  it('resolves non-default Named Policy agents and Streamlined/Autonomous gates across SeedDetail', () => {
    const localIdeator: Agent = {
      ...mockAgents[0],
      id: 'agt_open_ideator',
      name: 'Open Ideator',
      handle: 'open-ideator',
    }
    const localPlanner: Agent = {
      ...mockAgents[0],
      id: 'agt_open_planner',
      name: 'Open Planner',
      handle: 'open-planner',
    }
    const localCoder: Agent = {
      ...mockAgents[1],
      id: 'agt_open_coder',
      name: 'Open Coder',
      handle: 'open-coder',
    }
    const localReviewer: Agent = {
      ...mockAgents[1],
      id: 'agt_open_reviewer',
      name: 'Open Reviewer',
      handle: 'open-reviewer',
    }
    const localMerger: Agent = {
      ...mockAgents[1],
      id: 'agt_open_merger',
      name: 'Open Merger',
      handle: 'open-merger',
    }

    const localStages: StagePolicy[] = [
      {
        ...mockPolicies[0],
        policy_id: 'plc_local0000000',
        policy_slug: 'local',
        policy_name: 'Local',
        stage: 'ideate',
        agent_id: localIdeator.id,
        requires_approval: true,
        allow_auto_approve: true,
      },
      {
        ...mockPolicies[1],
        policy_id: 'plc_local0000000',
        policy_slug: 'local',
        policy_name: 'Local',
        stage: 'plan',
        agent_id: localPlanner.id,
        requires_approval: true,
        allow_auto_approve: true,
      },
      {
        ...mockPolicies[2],
        policy_id: 'plc_local0000000',
        policy_slug: 'local',
        policy_name: 'Local',
        stage: 'execute',
        agent_id: localCoder.id,
        requires_approval: false,
        allow_auto_approve: true,
      },
      {
        ...mockPolicies[3],
        policy_id: 'plc_local0000000',
        policy_slug: 'local',
        policy_name: 'Local',
        stage: 'review',
        agent_id: localReviewer.id,
        requires_approval: true,
        allow_auto_approve: true,
      },
      {
        ...mockPolicies[4],
        policy_id: 'plc_local0000000',
        policy_slug: 'local',
        policy_name: 'Local',
        stage: 'merge',
        agent_id: localMerger.id,
        requires_approval: true,
        allow_auto_approve: false,
      },
    ]

    const localDef: PolicyDefinition = {
      ...mockPolicyDefinitions[0],
      id: 'plc_local0000000',
      slug: 'local',
      name: 'Local',
      is_org_default: false,
      stages: localStages,
    }

    const localSeed: Seed = {
      ...mockSeeds[0],
      id: 'sed_local_11',
      number: 11,
      stage: 'ideate',
      status: 'running',
      specification: '',
      autonomy: 'autonomous',
      workflow_track: 'streamlined',
      policy_id: localDef.id,
      policy_slug: 'local',
      policy_name: 'Local',
    }

    const resolvedPols = getEffectiveSeedPolicies(
      localSeed.project_id,
      { [localSeed.project_id]: mockPolicies },
      mockPolicies,
      {
        seedPolicyId: localSeed.policy_id,
        policyDefinitions: [mockPolicyDefinitions[0], localDef],
      }
    )
    assert.equal(resolvedPols[0].agent_id, localIdeator.id)
    assert.equal(resolvedPols[1].agent_id, localPlanner.id)
    assert.equal(resolvedPols[3].agent_id, localReviewer.id)

    assert.equal(
      doesSeedStageRequireGate(localSeed, 'ideate', localStages[0], localStages),
      false
    )
    assert.equal(
      doesSeedStageRequireGate(localSeed, 'plan', localStages[1], localStages),
      false
    )
    assert.equal(
      doesSeedStageRequireGate(localSeed, 'merge', localStages[4], localStages),
      true
    )

    sharedQueryClient.setQueryData(queryKeys.agents, [
      ...mockAgents,
      localIdeator,
      localPlanner,
      localCoder,
      localReviewer,
      localMerger,
    ])
    sharedQueryClient.setQueryData(queryKeys.policyDefinitions, [
      mockPolicyDefinitions[0],
      localDef,
    ])
    sharedQueryClient.setQueryData(queryKeys.seeds, [...mockSeeds, localSeed])
    sharedQueryClient.setQueryData(queryKeys.seedDetail(localSeed.id), localSeed)

    try {
      const detailHtml = renderWithProviders(
        <SeedDetail seedId={localSeed.id} onBack={() => {}} />
      )
      assert.ok(detailHtml.includes('@open-ideator'))
      assert.ok(detailHtml.includes('@open-planner'))
      assert.ok(detailHtml.includes('@open-coder'))
      assert.ok(detailHtml.includes('@open-reviewer'))
      assert.ok(detailHtml.includes('@open-merger'))
      assert.ok(
        detailHtml.includes('@open-ideator will draft one during Ideate'),
        'Expected empty specification placeholder to reference @open-ideator from Local policy'
      )
      assert.ok(
        detailHtml.includes('Advances automatically when'),
        'Expected running banner on Streamlined/Autonomous Ideate to say Advances automatically'
      )
    } finally {
      sharedQueryClient.setQueryData(queryKeys.agents, mockAgents)
      sharedQueryClient.setQueryData(
        queryKeys.policyDefinitions,
        mockPolicyDefinitions
      )
      sharedQueryClient.setQueryData(queryKeys.seeds, mockSeeds)
      sharedQueryClient.removeQueries({
        queryKey: queryKeys.seedDetail(localSeed.id),
      })
    }
  })

  it('scopes Needs You attention to each user role preset and stage gate permissions', () => {
    const baseProject: Project = {
      ...mockProjects[0],
      id: 'proj_rbac',
      my_role: 'developer',
      my_allowed_stages: null,
    }
    const planApprovalSeed: Seed = {
      ...mockSeeds[0],
      id: 'seed_plan_gate',
      project_id: 'proj_rbac',
      stage: 'plan',
      status: 'awaiting_approval',
      created_by: 'u_creator',
    }
    const mergeApprovalSeed: Seed = {
      ...mockSeeds[0],
      id: 'seed_merge_gate',
      project_id: 'proj_rbac',
      stage: 'merge',
      status: 'awaiting_approval',
      created_by: 'u_creator',
    }
    const executeFailedSeed: Seed = {
      ...mockSeeds[0],
      id: 'seed_exec_fail',
      project_id: 'proj_rbac',
      stage: 'execute',
      status: 'failed',
      created_by: 'u_creator',
    }

    const makeMemberUser = (
      id: string,
      orgRole: User['org_role'] = 'member'
    ): User => ({
      ...mockUser,
      id,
      org_role: orgRole,
    })

    const makeCtx = (
      user: User,
      projOverrides: Partial<Project>,
      orgPolicies = mockPolicies
    ): SeedUserAttentionContext => ({
      user,
      projects: [{ ...baseProject, ...projOverrides }],
      orgPolicies,
      policyDefinitions: mockPolicyDefinitions,
    })

    // 1. Idea Contributor (feed pipeline only: allowed_stages = []) -> sees 0 items in Needs You
    const ideaCtx = makeCtx(makeMemberUser('u_feeder'), {
      my_allowed_stages: [],
    })
    assert.equal(doesSeedNeedUserAttention(planApprovalSeed, ideaCtx), false)
    assert.equal(doesSeedNeedUserAttention(mergeApprovalSeed, ideaCtx), false)
    assert.equal(doesSeedNeedUserAttention(executeFailedSeed, ideaCtx), false)

    // 2. Product Strategist (allowed_stages = ['ideate', 'plan']) -> sees Plan gate, not Merge gate or Execute failure
    const strategistCtx = makeCtx(makeMemberUser('u_strategist'), {
      my_allowed_stages: ['ideate', 'plan'],
    })
    assert.equal(
      doesSeedNeedUserAttention(planApprovalSeed, strategistCtx),
      true
    )
    assert.equal(
      doesSeedNeedUserAttention(mergeApprovalSeed, strategistCtx),
      false
    )
    assert.equal(
      doesSeedNeedUserAttention(executeFailedSeed, strategistCtx),
      false
    )

    // 3. Delivery Architect (allowed_stages = ['review', 'merge']) -> sees Merge gate, not Plan gate
    const deliveryCtx = makeCtx(makeMemberUser('u_delivery'), {
      my_allowed_stages: ['review', 'merge'],
    })
    assert.equal(doesSeedNeedUserAttention(planApprovalSeed, deliveryCtx), false)
    assert.equal(doesSeedNeedUserAttention(mergeApprovalSeed, deliveryCtx), true)
    assert.equal(
      doesSeedNeedUserAttention(executeFailedSeed, deliveryCtx),
      false
    )

    // 4. Viewer -> sees 0 items in Needs You
    const viewerCtx = makeCtx(makeMemberUser('u_viewer'), {
      my_role: 'viewer',
      my_allowed_stages: null,
    })
    assert.equal(doesSeedNeedUserAttention(planApprovalSeed, viewerCtx), false)
    assert.equal(doesSeedNeedUserAttention(mergeApprovalSeed, viewerCtx), false)
    assert.equal(doesSeedNeedUserAttention(executeFailedSeed, viewerCtx), false)

    // 5. Maintainer / Org Admin -> sees all gates and operational failures
    const maintainerCtx = makeCtx(makeMemberUser('u_maint'), {
      my_role: 'maintainer',
      my_allowed_stages: null,
    })
    assert.equal(
      doesSeedNeedUserAttention(planApprovalSeed, maintainerCtx),
      true
    )
    assert.equal(
      doesSeedNeedUserAttention(mergeApprovalSeed, maintainerCtx),
      true
    )
    assert.equal(
      doesSeedNeedUserAttention(executeFailedSeed, maintainerCtx),
      true
    )

    // 6. Self-approval disabled -> creator does not see awaiting_approval as Needs You, peer approver does
    const noSelfPolicies = mockPolicies.map((p) =>
      p.stage === 'plan' ? { ...p, allow_self_approval: false } : p
    )
    assert.equal(
      doesSeedNeedUserAttention(
        planApprovalSeed,
        makeCtx(
          makeMemberUser('u_creator'),
          { my_allowed_stages: ['ideate', 'plan'] },
          noSelfPolicies
        )
      ),
      false
    )
    assert.equal(
      doesSeedNeedUserAttention(
        planApprovalSeed,
        makeCtx(
          makeMemberUser('u_strategist'),
          { my_allowed_stages: ['ideate', 'plan'] },
          noSelfPolicies
        )
      ),
      true
    )
  })

  it('defaults Open in bottom dock to true and enables SessionDock Push to seed only when real diffs exist', () => {
    window.localStorage.removeItem(LAUNCH_IN_DOCK_STORAGE_KEY)
    assert.equal(getLaunchSessionInDock(), true)
    setLaunchSessionInDock(false)
    assert.equal(getLaunchSessionInDock(), false)
    setLaunchSessionInDock(true)
    assert.equal(getLaunchSessionInDock(), true)
    window.localStorage.removeItem(LAUNCH_IN_DOCK_STORAGE_KEY)

    const dockStorageKey = 'gitseed.sessionDock.anon'
    const sessionId = 'sess_dock_push_1'
    const projectId = mockProjects[0].id
    const runningItem: SessionListItem = {
      kind: 'chat',
      id: sessionId,
      project_id: projectId,
      project_slug: mockProjects[0].slug,
      project_name: mockProjects[0].name,
      name: 'Agent · @coder · 12:00',
      ref: 'main',
      head_sha: 'abc1234',
      status: 'running',
      is_running: true,
      started_by: mockUser.id,
      started_at: '2026-12-12T12:00:00Z',
      last_activity_at: '2026-12-12T12:01:00Z',
      expires_at: null,
      agent_handle: 'coder',
      image: null,
      pushed_seed_id: null,
    }
    const cleanWorkspace: SessionWorkspaceFilesResponse = {
      files: [{ path: 'README.md', size: 120, status: null }],
      changed_files: [],
    }
    const dirtyWorkspace: SessionWorkspaceFilesResponse = {
      files: [
        { path: 'README.md', size: 140, status: 'modified' },
        { path: 'numbers/4.html', size: 320, status: 'added' },
      ],
      changed_files: [
        { path: 'README.md', status: 'modified' },
        { path: 'numbers/4.html', status: 'added' },
      ],
    }

    window.localStorage.setItem(
      dockStorageKey,
      JSON.stringify({
        items: [
          {
            kind: 'chat',
            id: sessionId,
            projectId,
            title: runningItem.name,
            agentHandle: 'coder',
            pane: 'code',
          },
        ],
        expandedKeys: [`chat:${sessionId}`],
      })
    )
    sharedQueryClient.setQueryData(
      ['sessions', 'item', 'chat', sessionId],
      runningItem
    )

    try {
      // 1. Clean workspace -> Push to pipeline button rendered disabled
      sharedQueryClient.setQueryData(
        ['sessionWorkspaceFiles', 'chat', projectId, sessionId],
        cleanWorkspace
      )
      const cleanDockHtml = renderWithProviders(<SessionDock />)
      assert.ok(cleanDockHtml.includes('aria-label="Push to pipeline"'))
      assert.ok(
        /disabled=""[^>]*aria-label="Push to pipeline"|aria-label="Push to pipeline"[^>]*disabled=""/.test(
          cleanDockHtml
        ),
        'Expected Push to pipeline button to be disabled when changed_files is empty'
      )

      // 2. Real workspace diffs -> Push to pipeline button enabled with changed file count badge (2)
      sharedQueryClient.setQueryData(
        ['sessionWorkspaceFiles', 'chat', projectId, sessionId],
        dirtyWorkspace
      )
      const dirtyDockHtml = renderWithProviders(<SessionDock />)
      assert.ok(dirtyDockHtml.includes('aria-label="Push to pipeline"'))
      assert.ok(
        !/disabled=""[^>]*aria-label="Push to pipeline"|aria-label="Push to pipeline"[^>]*disabled=""/.test(
          dirtyDockHtml
        ),
        'Expected Push to pipeline button to be enabled when changed_files is non-empty'
      )
      assert.ok(dirtyDockHtml.includes('>2<'))
    } finally {
      window.localStorage.removeItem(dockStorageKey)
      sharedQueryClient.removeQueries({
        queryKey: ['sessions', 'item', 'chat', sessionId],
      })
      sharedQueryClient.removeQueries({
        queryKey: ['sessionWorkspaceFiles', 'chat', projectId, sessionId],
      })
    }
  })
})

describe('Approvals shown when creating a seed', () => {
  const policies = (['ideate', 'plan', 'execute', 'review', 'merge'] as const).map(
    (stage) =>
      ({
        stage,
        enabled: true,
        requires_approval: stage !== 'execute',
        allow_auto_approve: stage !== 'merge',
      }) as StagePolicy
  )
  const cases: Array<[WorkflowTrack, SeedAutonomy, string]> = [
    ['streamlined', 'supervised', 'Spec & plan → Merge'],
    ['streamlined', 'autonomous', 'Merge'],
    ['full', 'supervised', 'Spec → Plan → Review → Merge'],
    ['fast_track', 'supervised', 'Review → Merge'],
    ['fast_track', 'manual', 'Code → Review → Merge'],
  ]
  for (const [workflow_track, autonomy, expected] of cases) {
    it(`${workflow_track} + ${autonomy}: ${expected}`, () => {
      assert.equal(
        describeSeedApprovals({ workflow_track, autonomy }, policies),
        expected
      )
    })
  }

  it('follows the policy, and says nothing until it has loaded', () => {
    const seed = { workflow_track: 'streamlined', autonomy: 'supervised' } as const
    const noMergeGate = policies.map((p) =>
      p.stage === 'merge' ? { ...p, requires_approval: false } : p
    )
    assert.equal(describeSeedApprovals(seed, noMergeGate), 'Spec & plan')
    assert.equal(describeSeedApprovals(seed, []), null)
  })
})
