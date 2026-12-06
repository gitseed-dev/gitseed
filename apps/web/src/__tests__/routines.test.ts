import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import { VIEWS, buildPath, parsePath } from '../constants'
import { buildDocumentTitle } from '../hooks/useDocumentTitle'
import type { Routine } from '../types'
import { resolveRunContextWindow } from '../utils/format'
import {
  ROUTINE_MCP_MODE_LABELS,
  ROUTINE_SEED_START_LABELS,
  ROUTINE_WORKSPACE_LABELS,
  buildDuplicateRoutinePayload,
  formatCountdownTo,
  formatRunDuration,
  getRoutineRunBadgeMeta,
  parseRoutineBooleanInput,
  routineHasCriticalFailure,
  routineNeedsAttention,
} from '../utils/routines'

function makeRoutine(overrides: Partial<Routine> = {}): Routine {
  return {
    id: 'rtn_test123456',
    project_id: 'prj_1',
    name: 'Nightly Security Sweep',
    slug: 'nightly-security-sweep',
    description: 'Audit dependencies',
    enabled: true,
    agent_id: 'agt_1',
    additional_skills: [],
    additional_tools: [],
    gitseed_mcp_mode: 'read_only',
    seed_start_mode: 'staged',
    max_seeds_per_run: 3,
    workspace_mode: 'read_only',
    ref: 'main',
    skip_if_repo_unchanged: true,
    prompt: 'Audit lockfiles',
    input_schema: [],
    schedule_cron: '0 2 * * 1-5',
    schedule_summary: 'At 02:00, Monday through Friday',
    timezone: 'America/Los_Angeles',
    next_run_at: '2026-12-06T10:00:00Z',
    overlap_policy: 'skip',
    timeout_minutes: 30,
    max_attempts: 1,
    max_cost_per_run: '2.00',
    auto_pause_after_failures: 5,
    consecutive_failures: 0,
    last_run_at: null,
    last_run_status: null,
    last_outcome: null,
    state_watermark: {},
    active_run_id: null,
    recent_runs: [],
    total_runs: 0,
    total_cost: '0.00',
    created_by: 'usr_1',
    archived_at: null,
    archived_by: null,
    created_at: '2026-12-05T00:00:00Z',
    updated_at: '2026-12-05T00:00:00Z',
    ...overrides,
  }
}

describe('Routines Web UI utilities and routing', () => {
  it('parses and builds /routines/:id/:runId routes cleanly', () => {
    assert.deepEqual(parsePath('/routines'), {
      view: VIEWS.ROUTINES,
      detailId: null,
      subTab: null,
    })
    assert.deepEqual(parsePath('/routines/rtn_abc123/rrn_xyz789'), {
      view: VIEWS.ROUTINES,
      detailId: 'rtn_abc123',
      subTab: 'rrn_xyz789',
    })
    assert.equal(
      buildPath(VIEWS.ROUTINES, 'rtn_abc123', 'rrn_xyz789'),
      '/routines/rtn_abc123/rrn_xyz789'
    )
  })

  it('formats live countdowns and run durations accurately', () => {
    const baseMs = Date.parse('2026-12-06T08:00:00Z')
    assert.equal(formatCountdownTo(null, baseMs), 'Manual only')
    assert.equal(formatCountdownTo('2026-12-06T07:59:00Z', baseMs), 'Due now')
    assert.equal(formatCountdownTo('2026-12-06T08:00:45Z', baseMs), 'in 45s')
    assert.equal(formatCountdownTo('2026-12-06T10:14:00Z', baseMs), 'in 2h 14m')

    assert.equal(
      formatRunDuration('2026-12-06T08:00:00Z', '2026-12-06T08:02:15Z'),
      '2m 15s'
    )
  })

  it('distinguishes Passed, Warning, Action taken, Failed, and auto-paused states', () => {
    const nominal = makeRoutine({
      last_run_status: 'succeeded',
      last_outcome: 'nominal',
    })
    assert.equal(routineNeedsAttention(nominal), false)
    assert.equal(routineHasCriticalFailure(nominal), false)
    assert.equal(getRoutineRunBadgeMeta('succeeded', 'nominal').label, 'Passed')
    assert.equal(
      getRoutineRunBadgeMeta('succeeded', 'action_taken').label,
      'Passed · Action taken'
    )

    const withFindings = makeRoutine({
      last_run_status: 'succeeded',
      last_outcome: 'findings',
    })
    assert.equal(routineNeedsAttention(withFindings), true)
    assert.equal(routineHasCriticalFailure(withFindings), false)
    assert.equal(
      getRoutineRunBadgeMeta('succeeded', 'findings').label,
      'Warning'
    )

    const acknowledgedFindings = makeRoutine({
      last_run_status: 'succeeded',
      last_outcome: 'findings',
      findings_acknowledged: true,
      state_watermark: { findings_acknowledged: true },
    })
    assert.equal(routineNeedsAttention(acknowledgedFindings), false)
    assert.equal(
      getRoutineRunBadgeMeta('succeeded', 'findings', true).label,
      'Reviewed'
    )

    const autoPaused = makeRoutine({
      enabled: false,
      consecutive_failures: 5,
    })
    assert.equal(routineNeedsAttention(autoPaused), true)
    assert.equal(routineHasCriticalFailure(autoPaused), true)
  })

  it('builds project-scoped document titles for Routines', () => {
    const title = buildDocumentTitle({
      pathname: '/routines',
      isAuthenticated: true,
      activeView: VIEWS.ROUTINES,
      activeDetailId: null,
      activeDetailTab: null,
      selectedProjectObj: {
        id: 'prj_1',
        name: 'Core Platform',
        slug: 'core',
        description: '',
        tags: [],
        visibility: 'private',
        seed_counter: 1,
        monthly_budget: null,
        seed_budget_cap: null,
        spend_checkpoint: null,
        max_concurrent_runs: null,
        sandbox_config: {},
        backends_restricted: false,
        allowed_backend_ids: [],
        my_role: 'maintainer',
        archived_at: null,
        archived_by: null,
        created_at: null,
        created_by: null,
        updated_at: null,
      },
      projects: [],
      allSeeds: [],
      users: [],
    })
    assert.equal(title, 'Routines · Core Platform · GitSeed')
  })

  it('parses boolean input defaults without treating string "false" as truthy', () => {
    assert.equal(parseRoutineBooleanInput(false), false)
    assert.equal(parseRoutineBooleanInput(true), true)
    assert.equal(parseRoutineBooleanInput('false'), false)
    assert.equal(parseRoutineBooleanInput('0'), false)
    assert.equal(parseRoutineBooleanInput(''), false)
    assert.equal(parseRoutineBooleanInput('true'), true)
    assert.equal(parseRoutineBooleanInput('1'), true)
    assert.equal(parseRoutineBooleanInput('yes'), true)
  })

  it('suppresses context window badges when reported tokens exceed a stale max_tokens cap', () => {
    assert.equal(
      resolveRunContextWindow({
        output: {
          context_window: {
            used_tokens: 340_000,
            peak_tokens: 340_000,
            max_tokens: 200_000,
            turns: 12,
          },
        },
      }),
      null
    )
    const valid = resolveRunContextWindow({
      output: {
        context_window: {
          used_tokens: 55_000,
          peak_tokens: 55_000,
          max_tokens: 1_000_000,
          turns: 4,
        },
      },
    })
    assert.equal(valid?.max_tokens, 1_000_000)
    assert.equal(valid?.utilization_pct, 5.5)
  })

  it('clones routine payloads cleanly via buildDuplicateRoutinePayload and exposes shared labels', () => {
    assert.equal(ROUTINE_WORKSPACE_LABELS.branch_pr, 'Branch & PR')
    assert.equal(ROUTINE_MCP_MODE_LABELS.triage_write, 'Triage & Seed Write')
    assert.equal(ROUTINE_SEED_START_LABELS.auto_start, 'Auto-Start')

    const original = makeRoutine({
      name: 'Dependency Audit',
      enabled: true,
      additional_skills: ['sk_sec'],
      additional_tools: ['github-tools'],
      input_schema: [
        {
          key: 'severity',
          label: 'Minimum Severity',
          type: 'select',
          required: true,
          default: 'high',
          options: ['low', 'medium', 'high'],
        },
      ],
    })
    const copy = buildDuplicateRoutinePayload(original)
    assert.equal(copy.name, 'Dependency Audit (Copy)')
    assert.equal(copy.enabled, false)
    assert.equal(copy.project_id, original.project_id)
    assert.equal(copy.agent_id, original.agent_id)
    assert.deepEqual(copy.additional_skills, ['sk_sec'])
    assert.deepEqual(copy.additional_tools, ['github-tools'])
    assert.equal(copy.input_schema?.length, 1)
    assert.deepEqual(copy.input_schema?.[0]?.options, ['low', 'medium', 'high'])

    // Mutating the duplicate arrays must not mutate the source routine
    copy.additional_skills?.push('sk_other')
    copy.input_schema?.[0]?.options?.push('critical')
    assert.deepEqual(original.additional_skills, ['sk_sec'])
    assert.deepEqual(original.input_schema[0].options, ['low', 'medium', 'high'])
  })
})

