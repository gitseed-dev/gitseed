import assert from 'node:assert/strict'
import { afterEach, describe, it } from 'node:test'
import React from 'react'
import { ApiError, api, setOnUnauthorized } from '../api/client'
import { SlideOverDrawer } from '../components/common/SlideOverDrawer'
import {
  ARTIFACT_CSP_META_TAG,
  ARTIFACT_IFRAME_CSP,
  MAX_INLINE_PREVIEW_BYTES,
  RoutineRunArtifactsSection,
  buildSandboxedArtifactSrcDoc,
  parseCsvPreview,
} from '../components/details/routine/RoutineRunArtifactsSection'
import { RoutineRunInspector } from '../components/details/routine/RoutineRunInspector'
import {
  SeedDraftCompareBody,
  SeedDraftCompareModal,
} from '../components/details/seed/overview/SeedDraftCompareModal'
import { AgentDrawer } from '../components/modals/AgentDrawer'
import { RoutineDrawer } from '../components/modals/RoutineDrawer'
import { ROUTINE_PRESETS } from '../components/modals/routine/routinePresets'
import { RoutineTemplateGrid } from '../components/modals/routine/RoutineTemplateGrid'
import { RoutineHeaderStrip } from '../components/details/routine/RoutineHeaderStrip'
import { MarkdownContent } from '../components/common/MarkdownContent'
import { RunNowModal } from '../components/modals/RunNowModal'
import {
  formatDurationSeconds,
  formatElapsedDuration,
  formatElapsedSince,
  formatFileSize,
} from '../utils/format'
import { unblockSeedBudget } from '../utils/seeds'
import type { Routine, RoutineRun, Run, Seed } from '../types'
import {
  mockAgents,
  mockProjects,
  mockRuns,
  mockSeeds,
  renderWithProviders,
  setupTestDom,
} from './setup'

setupTestDom()

const originalFetch = globalThis.fetch

function makeTestRoutine(overrides: Partial<Routine> = {}): Routine {
  return {
    id: 'rtn_012',
    project_id: mockProjects[0].id,
    name: 'Release 0.1.2 Audit',
    slug: 'release-012-audit',
    description: 'Check security invariants',
    enabled: true,
    agent_id: 'agent-paused-fallback',
    additional_skills: [],
    additional_tools: [],
    gitseed_mcp_mode: 'read_only',
    seed_start_mode: 'staged',
    max_seeds_per_run: 3,
    workspace_mode: 'branch_pr',
    ref: 'main',
    skip_if_repo_unchanged: false,
    prompt: 'Audit repo',
    input_schema: [
      {
        key: 'target_env',
        label: 'Target Environment',
        type: 'select',
        required: true,
        default: 'staging',
        options: ['dev', 'staging', 'prod'],
      },
      {
        key: 'max_depth',
        label: 'Max Depth',
        type: 'text',
        required: false,
        default: 42,
      },
    ],
    schedule_cron: '0 3 * * *',
    schedule_summary: 'Daily at 03:00',
    timezone: 'UTC',
    next_run_at: '2026-12-07T03:00:00Z',
    overlap_policy: 'skip',
    timeout_minutes: 30,
    max_attempts: 1,
    max_cost_per_run: '2.00',
    auto_pause_after_failures: 3,
    consecutive_failures: 0,
    last_run_at: null,
    last_run_status: 'succeeded',
    last_outcome: 'nominal',
    state_watermark: {},
    active_run_id: null,
    recent_runs: [],
    total_runs: 1,
    total_cost: '0.12',
    created_by: 'u1',
    archived_at: null,
    archived_by: null,
    created_at: '2026-12-06T00:00:00Z',
    updated_at: '2026-12-06T00:00:00Z',
    ...overrides,
  }
}

function makeTestRoutineRun(overrides: Partial<RoutineRun> = {}): RoutineRun {
  return {
    id: 'rrn_012',
    routine_id: 'rtn_012',
    project_id: mockProjects[0].id,
    trigger: 'manual',
    triggered_by: 'u1',
    attempt: 1,
    agent_id: mockAgents[0].id,
    runtime: 'claude-code',
    model: 'claude-sonnet-4-20250514',
    compute_backend_id: null,
    inputs: {},
    ref: 'main',
    status: 'succeeded',
    outcome: 'action_taken',
    summary_markdown: 'Opened pull request',
    container_id: null,
    input_tokens: 1200,
    output_tokens: 450,
    cost: '0.08',
    cost_enforcement: 'enforced',
    enforcement: 'enforced',
    enforcement_detail: null,
    output: {
      pull_request_url: 'https://github.com/acme/core-platform/pull/99',
      branch_name: 'routine/audit-fix',
      commit_sha: 'deadbeef123456',
    },
    exit_code: 0,
    error: null,
    log_path: null,
    started_at: '2026-12-06T08:00:00Z',
    finished_at: '2026-12-06T08:01:30Z',
    cancelled_by: null,
    created_at: '2026-12-06T08:00:00Z',
    updated_at: '2026-12-06T08:01:30Z',
    ...overrides,
  }
}

describe('Release 0.1.2 Security, Data-Integrity, and Shared Primitives', () => {
  afterEach(() => {
    globalThis.fetch = originalFetch
    setOnUnauthorized(null)
  })

  it('injects strict offline CSP before any script or body content in buildSandboxedArtifactSrcDoc', () => {
    assert.ok(ARTIFACT_IFRAME_CSP.includes("default-src 'none'"))
    assert.ok(ARTIFACT_IFRAME_CSP.includes("connect-src 'none'"))
    assert.ok(ARTIFACT_IFRAME_CSP.includes("form-action 'none'"))
    assert.ok(ARTIFACT_IFRAME_CSP.includes("frame-src 'none'"))

    // 1. Bare HTML fragment
    const frag = buildSandboxedArtifactSrcDoc('<div>Hello</div>')
    assert.ok(frag.startsWith(`<!DOCTYPE html><head>${ARTIFACT_CSP_META_TAG}</head>`))
    assert.ok(frag.endsWith('<div>Hello</div>'))

    // 2. Standard <!DOCTYPE html><html><head> document
    const fullDoc = buildSandboxedArtifactSrcDoc(
      '<!DOCTYPE html>\n<html lang="en"><head><title>Report</title></head><body>Hi</body></html>'
    )
    const cspIdx = fullDoc.indexOf(ARTIFACT_CSP_META_TAG)
    const titleIdx = fullDoc.indexOf('<title>Report</title>')
    assert.ok(cspIdx > 0 && cspIdx < titleIdx)

    // 3. Adversarial <script> placed BEFORE <head>: CSP must still precede the <script>!
    const adversarial = buildSandboxedArtifactSrcDoc(
      '<script>fetch("http://127.0.0.1:8000/api/v1/auth/me")</script><head></head>'
    )
    const advCspIdx = adversarial.indexOf(ARTIFACT_CSP_META_TAG)
    const advScriptIdx = adversarial.indexOf('<script>')
    assert.ok(advCspIdx >= 0 && advCspIdx < advScriptIdx)
  })

  it('parses RFC-4180 CSV/TSV with quoted multiline cells, escaped quotes, and CR/CRLF endings', () => {
    const csv = [
      'id,summary,notes',
      '1,"Line one\nLine two, with comma","Escaped ""quote"" here"',
      '2,Simple cell,Plain',
      '',
    ].join('\r\n')

    const parsed = parseCsvPreview(csv)
    assert.deepEqual(parsed.headers, ['id', 'summary', 'notes'])
    assert.equal(parsed.totalRows, 2)
    assert.equal(parsed.rows.length, 2)
    assert.deepEqual(parsed.rows[0], [
      '1',
      'Line one\nLine two, with comma',
      'Escaped "quote" here',
    ])
    assert.deepEqual(parsed.rows[1], ['2', 'Simple cell', 'Plain'])

    // Bare \r line endings + maxRows cap
    const crOnly = 'colA,colB\rval1,val2\rval3,val4\rval5,val6'
    const capped = parseCsvPreview(crOnly, 2)
    assert.deepEqual(capped.headers, ['colA', 'colB'])
    assert.equal(capped.totalRows, 3)
    assert.equal(capped.rows.length, 2)

    // Tab-separated values auto-detection
    const tsv = 'pkg\tversion\nreact\t19.0.0'
    const parsedTsv = parseCsvPreview(tsv)
    assert.deepEqual(parsedTsv.headers, ['pkg', 'version'])
    assert.deepEqual(parsedTsv.rows, [['react', '19.0.0']])
  })

  it('renders RoutineRunArtifactsSection and sanitizes pull_request_url in RoutineRunInspector', () => {
    assert.equal(MAX_INLINE_PREVIEW_BYTES.html, 2 * 1024 * 1024)
    assert.equal(MAX_INLINE_PREVIEW_BYTES.json, 1 * 1024 * 1024)

    const artifactsHtml = renderWithProviders(
      <RoutineRunArtifactsSection
        runId="rrn_012"
        artifacts={[
          {
            name: 'dashboard.html',
            rel_path: 'reports/dashboard.html',
            mime_type: 'text/html',
            size_bytes: 5 * 1024 * 1024,
            preview_kind: 'html',
            sha256: 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
          },
        ]}
      />
    )
    assert.ok(artifactsHtml.includes('dashboard.html'))

    const routine = makeTestRoutine()
    const validPrHtml = renderWithProviders(
      <RoutineRunInspector
        routine={routine}
        runsCount={1}
        selectedRun={makeTestRoutineRun({
          output: { pull_request_url: 'https://github.com/acme/core-platform/pull/99' },
        })}
        runAgent={mockAgents[0]}
        triggeredByUser={null}
        allSeeds={mockSeeds}
        canModify={true}
        nowMs={Date.parse('2026-12-06T08:05:00Z')}
        logsExpanded={false}
        runLogs={undefined}
        isCancelling={false}
        promotingKey={null}
        plantedSeedsByKey={{}}
        startingSessionKey={null}
        togglingFindingIdx={null}
        isAcknowledgingRun={false}
        onToggleLogsExpanded={() => {}}
        onCancelRun={() => {}}
        onNavigateToSeed={() => {}}
        onAcknowledgeRun={() => {}}
        onToggleFindingIgnored={() => {}}
        onPlantSeed={() => {}}
        onInvestigateInSession={() => {}}
      />
    )
    assert.ok(validPrHtml.includes('https://github.com/acme/core-platform/pull/99'))

    const unsafePrHtml = renderWithProviders(
      <RoutineRunInspector
        routine={routine}
        runsCount={1}
        selectedRun={makeTestRoutineRun({
          output: { pull_request_url: 'javascript:alert(document.cookie)' },
        })}
        runAgent={mockAgents[0]}
        triggeredByUser={null}
        allSeeds={mockSeeds}
        canModify={true}
        nowMs={Date.parse('2026-12-06T08:05:00Z')}
        logsExpanded={false}
        runLogs={undefined}
        isCancelling={false}
        promotingKey={null}
        plantedSeedsByKey={{}}
        startingSessionKey={null}
        togglingFindingIdx={null}
        isAcknowledgingRun={false}
        onToggleLogsExpanded={() => {}}
        onCancelRun={() => {}}
        onNavigateToSeed={() => {}}
        onAcknowledgeRun={() => {}}
        onToggleFindingIgnored={() => {}}
        onPlantSeed={() => {}}
        onInvestigateInSession={() => {}}
      />
    )
    assert.equal(unsafePrHtml.includes('javascript:alert'), false)
  })

  it('forwards AbortSignal and invokes unauthorized handler on 401 in api.routines.fetchArtifactBlob', async () => {
    let capturedSignal: AbortSignal | null | undefined
    let unauthorizedCount = 0
    setOnUnauthorized(() => {
      unauthorizedCount += 1
    })

    const controller = new AbortController()
    globalThis.fetch = (async (_input: RequestInfo | URL, init?: RequestInit) => {
      capturedSignal = init?.signal
      return new Response('hello', {
        status: 200,
        headers: { 'content-type': 'text/plain' },
      })
    }) as typeof fetch

    const blob = await api.routines.fetchArtifactBlob(
      'rrn_012',
      'reports/out.txt',
      controller.signal
    )
    assert.equal(await blob.text(), 'hello')
    assert.equal(capturedSignal, controller.signal)
    assert.equal(unauthorizedCount, 0)

    globalThis.fetch = (async () =>
      new Response(JSON.stringify({ detail: 'Session expired' }), {
        status: 401,
        headers: { 'content-type': 'application/json' },
      })) as typeof fetch

    await assert.rejects(
      () =>
        api.routines.fetchArtifactBlob('rrn_012', 'reports/out.txt', {
          signal: controller.signal,
        }),
      (err: unknown) => err instanceof ApiError && err.status === 401
    )
    assert.equal(unauthorizedCount, 1)
  })

  it('unblocks checkpoint vs cap budgets in unblockSeedBudget and formats sizes/durations', async () => {
    assert.equal(formatFileSize(512), '512 B')
    assert.equal(formatFileSize(2048), '2.0 KB')
    assert.equal(formatFileSize(3 * 1024 * 1024), '3.00 MB')
    assert.equal(formatFileSize(12 * 1024 * 1024), '12.0 MB')
    assert.equal(formatDurationSeconds(45), '45s')
    assert.equal(formatDurationSeconds(125), '2m 5s')
    const baseNow = Date.parse('2026-12-06T08:10:00Z')
    assert.equal(formatElapsedSince('2026-12-06T08:08:30Z', { nowMs: baseNow }), '1m')
    assert.equal(formatElapsedDuration('2026-12-06T08:05:00Z', baseNow), '5m')

    let approvedArgs: { id: string; through: string | number } | null = null
    let updatedArgs: { id: string; cap: string | number | null | undefined } | null = null
    const mockSeedActions = {
      approveCheckpoint: async (
        id: string,
        throughAmount: string | number
      ): Promise<Seed> => {
        approvedArgs = { id, through: throughAmount }
        return mockSeeds[0]
      },
      update: async (
        id: string,
        data: { budget_cap?: string | number | null }
      ): Promise<Seed> => {
        updatedArgs = { id, cap: data.budget_cap }
        return mockSeeds[0]
      },
    }

    await unblockSeedBudget(
      {
        id: 's_chk',
        spent: '12.50',
        budget_cap: '50.00',
        blocked_reason: 'Spend checkpoint reached ($10.00)',
        checkpoint_approved_through: '10.00',
      },
      mockSeedActions
    )
    assert.deepEqual(approvedArgs, { id: 's_chk', through: 37.5 })
    assert.equal(updatedArgs, null)

    await unblockSeedBudget(
      {
        id: 's_cap',
        spent: '20.00',
        budget_cap: '25.00',
        blocked_reason: 'Seed budget cap exceeded',
        checkpoint_approved_through: '0.00',
      },
      mockSeedActions
    )
    assert.deepEqual(updatedArgs, { id: 's_cap', cap: 50 })
  })

  it('renders SlideOverDrawer, SeedDraftCompareModal execute details, AgentDrawer, RunNowModal, and RoutineDrawer', () => {
    const drawerHtml = renderWithProviders(
      <SlideOverDrawer
        isOpen={true}
        onClose={() => {}}
        titleId="test-drawer-heading"
      >
        <h2 id="test-drawer-heading">Custom Drawer</h2>
      </SlideOverDrawer>
    )
    assert.ok(drawerHtml.includes('role="dialog"'))
    assert.ok(drawerHtml.includes('aria-modal="true"'))
    assert.ok(drawerHtml.includes('aria-labelledby="test-drawer-heading"'))

    const execRunA: Run = {
      ...mockRuns[0],
      id: 'run-exec-a',
      stage: 'execute',
      status: 'succeeded',
      output: {
        summary_comment: 'Implemented strict CSP injection and CSV parser.',
        branch_name: 'seed/42-csp-hardening',
        commit_sha: 'abcdef1234567890',
        completed_task_ids: ['t1', 't2'],
      },
    }
    const execRunB: Run = {
      ...mockRuns[0],
      id: 'run-exec-b',
      stage: 'execute',
      status: 'succeeded',
      output: {
        summary: 'Fallback summary field check.',
      },
    }

    const compareHtml = renderWithProviders(
      <div>
        <SeedDraftCompareBody
          compareStage="execute"
          compareRunAId="run-exec-a"
          compareRunBId="run-exec-b"
          onChangeCompareRunAId={() => {}}
          onChangeCompareRunBId={() => {}}
          onSwitchCompareStage={() => {}}
          getAllStageRuns={(st) => (st === 'execute' ? [execRunA, execRunB] : [])}
          agents={mockAgents}
          resolveRunAgentHandle={() => '@coder'}
          canEditSpec={false}
          canEditPlan={false}
          activeIdeateRunId={null}
          activePlanRunId={null}
          selectingRunId={null}
          onSelectDraftRun={() => {}}
        />
        <SeedDraftCompareModal
          compareStage="execute"
          compareRunAId="run-exec-a"
          compareRunBId="run-exec-b"
          onChangeCompareRunAId={() => {}}
          onChangeCompareRunBId={() => {}}
          onSwitchCompareStage={() => {}}
          onClose={() => {}}
          getAllStageRuns={(st) => (st === 'execute' ? [execRunA, execRunB] : [])}
          agents={mockAgents}
          resolveRunAgentHandle={() => '@coder'}
          canEditSpec={false}
          canEditPlan={false}
          activeIdeateRunId={null}
          activePlanRunId={null}
          selectingRunId={null}
          onSelectDraftRun={() => {}}
        />
      </div>
    )
    assert.ok(compareHtml.includes('Implemented strict CSP injection and CSV parser.'))
    assert.ok(compareHtml.includes('seed/42-csp-hardening'))
    assert.ok(compareHtml.includes('abcdef12'))
    assert.ok(compareHtml.includes('2 tasks completed'))
    assert.ok(compareHtml.includes('Fallback summary field check.'))

    const routine = makeTestRoutine()
    const agentDrawerHtml = renderWithProviders(
      <div>
        <AgentDrawer
          isOpen={true}
          onClose={() => {}}
          agentToEdit={{
            ...mockAgents[0],
            skills: ['security-review'],
            tools: ['gitseed-mcp', 'github-tools'],
          }}
        />
        <RunNowModal
          isOpen={true}
          onClose={() => {}}
          routine={routine}
          onTriggered={() => {}}
        />
        <RoutineDrawer
          isOpen={true}
          onClose={() => {}}
          routineToEdit={routine}
        />
      </div>
    )
    // AgentDrawer renders directly into SlideOverDrawer in SSR (non-HeroUI Modal)
    assert.ok(agentDrawerHtml.includes('role="dialog"'))
    assert.ok(agentDrawerHtml.includes(mockAgents[0].name))
  })

  it('covers routine templates, sandboxed preview badge, memory provenance, set-cap warning, and clean numeric markdown', () => {
    const presetIds = ROUTINE_PRESETS.filter((p) => p.featured).map((p) => p.label)
    assert.deepEqual(presetIds, [
      'Security & CVE Sweep',
      'Docs & Spec Drift Check',
      'Failed Run Triage',
      'Receipt Audit',
    ])

    const gridHtml = renderWithProviders(
      <RoutineTemplateGrid
        selectedPresetId={null}
        expanded={true}
        onExpandChange={() => {}}
        hasCustomEdits={false}
        onApplyPreset={() => {}}
        onStartBlank={() => {}}
      />
    )
    assert.ok(gridHtml.includes('Receipt Audit'))
    assert.ok(gridHtml.includes('Start blank'))

    // MarkdownContent renders plain numbers/dates without code chips while preserving path/SHA code chips
    const mdHtml = renderWithProviders(
      <MarkdownContent content="Checked `42` files on `2026-11-12` at `src/app.ts` (`abcdef12`)." />
    )
    assert.equal(mdHtml.includes('>42</code>'), false)
    assert.equal(mdHtml.includes('>2026-11-12</code>'), false)
    assert.ok(mdHtml.includes('>src/app.ts</code>'))
    assert.ok(mdHtml.includes('>abcdef12</code>'))

    // Sandboxed preview badge on HTML deliverables + Usage unavailable + Memory for next run + Signed receipt
    const onDemandRoutine = makeTestRoutine({
      schedule_cron: null,
      max_cost_per_run: null,
      last_run_at: '2026-12-06T07:00:00Z',
      last_run_status: 'succeeded',
      last_outcome: 'nominal',
    })
    const headerHtml = renderWithProviders(
      <RoutineHeaderStrip
        routine={onDemandRoutine}
        project={null}
        assignedAgent={mockAgents[0]}
        canModify={true}
        activeRun={null}
        selectedRunId={null}
        passRateStats={{ pct: 100, passed: 1, total: 1 }}
        nowMs={Date.parse('2026-12-06T08:05:00Z')}
        isTogglingEnabled={false}
        isCancelling={false}
        isTriggering={false}
        isDuplicating={false}
        isRestoring={false}
        actionError={null}
        onDismissError={() => {}}
        onBackToRoutines={() => {}}
        onToggleEnabled={() => {}}
        onOpenEdit={() => {}}
        onOpenSetCap={() => {}}
        onOpenRunModal={() => {}}
        onQuickRunNow={() => {}}
        onCancelRun={() => {}}
        onDuplicate={() => {}}
        onOpenArchiveDialog={() => {}}
        onRestore={() => {}}
        onSelectSparkRun={() => {}}
      />
    )
    assert.ok(headerHtml.includes('Last Run'))
    assert.ok(headerHtml.includes('No per-run cap'))
    assert.ok(headerHtml.includes('Set cap'))
    assert.equal(headerHtml.includes('Schedule active'), false)

    const inspectorHtml = renderWithProviders(
      <RoutineRunInspector
        routine={onDemandRoutine}
        runsCount={2}
        selectedRun={makeTestRoutineRun({
          input_tokens: 0,
          output_tokens: 0,
          output: {
            carryover_note: 'Baseline 0 open CVEs.',
            used_carryover: {
              note: 'Previous baseline from Friday.',
              from_run_at: '2026-12-05T08:00:00Z',
            },
            artifacts: [
              {
                name: 'dashboard.html',
                rel_path: 'dashboard.html',
                mime_type: 'text/html',
                size_bytes: 1024,
                preview_kind: 'html',
                sha256: 'a'.repeat(64),
              },
            ],
          },
        })}
        runAgent={mockAgents[0]}
        triggeredByUser={null}
        allSeeds={mockSeeds}
        canModify={true}
        nowMs={Date.parse('2026-12-06T08:05:00Z')}
        logsExpanded={false}
        runLogs={undefined}
        isCancelling={false}
        promotingKey={null}
        plantedSeedsByKey={{}}
        startingSessionKey={null}
        togglingFindingIdx={null}
        isAcknowledgingRun={false}
        onToggleLogsExpanded={() => {}}
        onCancelRun={() => {}}
        onNavigateToSeed={() => {}}
        onAcknowledgeRun={() => {}}
        onToggleFindingIgnored={() => {}}
        onPlantSeed={() => {}}
        onInvestigateInSession={() => {}}
      />
    )
    assert.ok(inspectorHtml.includes('Sandboxed preview'))
    assert.ok(inspectorHtml.includes('Usage unavailable'))
    assert.ok(inspectorHtml.includes('Memory for next run'))
    assert.ok(inspectorHtml.includes('Using carryover from'))
    assert.ok(inspectorHtml.includes('Signed receipt'))
  })
})
