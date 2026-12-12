import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import React from 'react'
import { SeedRunsTab } from '../components/details/seed/SeedRunsTab'
import {
  computeNextPinStateOnScroll,
  DEFAULT_REPIN_THRESHOLD_PX,
  DEFAULT_UNPIN_THRESHOLD_PX,
} from '../hooks/useAutoTailScroll'
import {
  mockAgents,
  mockBackends,
  mockPolicies,
  mockRuns,
  mockSeeds,
  renderWithProviders,
  setupTestDom,
} from './setup'
import type { Run } from '../types'

setupTestDom()

describe('useAutoTailScroll & SeedRunsTab live tail controls', () => {
  it('auto-unpins above unpinThresholdPx and auto-repins within repinThresholdPx with hysteresis', () => {
    // At bottom (distance = 0): stays pinned
    assert.deepEqual(
      computeNextPinStateOnScroll(
        { scrollTop: 600, scrollHeight: 1000, clientHeight: 400 },
        true
      ),
      { nextPinned: true, clearNewOutput: false }
    )

    // Small drift within threshold (distance = 40 <= DEFAULT_UNPIN_THRESHOLD_PX): stays pinned
    assert.deepEqual(
      computeNextPinStateOnScroll(
        {
          scrollTop: 1000 - 400 - DEFAULT_UNPIN_THRESHOLD_PX,
          scrollHeight: 1000,
          clientHeight: 400,
        },
        true
      ),
      { nextPinned: true, clearNewOutput: false }
    )

    // User scrolls up > 40px (distance = 45): unpins
    assert.deepEqual(
      computeNextPinStateOnScroll(
        { scrollTop: 555, scrollHeight: 1000, clientHeight: 400 },
        true
      ),
      { nextPinned: false, clearNewOutput: false }
    )

    // While unpinned, hysteresis zone (distance = 30 > DEFAULT_REPIN_THRESHOLD_PX): stays unpinned
    assert.deepEqual(
      computeNextPinStateOnScroll(
        { scrollTop: 570, scrollHeight: 1000, clientHeight: 400 },
        false
      ),
      { nextPinned: false, clearNewOutput: false }
    )

    // User scrolls back near bottom (distance = 24 <= DEFAULT_REPIN_THRESHOLD_PX): repins and clears new output badge
    assert.deepEqual(
      computeNextPinStateOnScroll(
        {
          scrollTop: 1000 - 400 - DEFAULT_REPIN_THRESHOLD_PX,
          scrollHeight: 1000,
          clientHeight: 400,
        },
        false
      ),
      { nextPinned: true, clearNewOutput: true }
    )
  })

  it('defaults live running runs to Pinned in SeedRunsTab', () => {
    const seed = mockSeeds[0]
    const liveRun: Run = {
      ...mockRuns[0],
      id: 'run_live_tail_1',
      seed_id: seed.id,
      task_id: null,
      stage: seed.stage,
      attempt: 1,
      agent_id: mockAgents[0].id,
      compute_backend_id: mockBackends[0].id,
      runtime: 'opencode',
      model: 'claude-sonnet-5-5',
      status: 'running',
      input_tokens: 1200,
      output_tokens: 340,
      cost: '0.02',
      output: {
        log_tail: '[runner] Starting stage agent...\n[tool] bash pytest -q\n',
      },
      error: null,
      started_at: '2026-12-12T10:00:00Z',
      finished_at: null,
      created_at: '2026-12-12T10:00:00Z',
    }

    const html = renderWithProviders(
      <SeedRunsTab
        seed={seed}
        runs={[liveRun]}
        tasks={[]}
        agents={mockAgents}
        backends={mockBackends}
        effectivePolicies={mockPolicies}
        canContribute
        isDispatching={false}
        onDispatchRun={() => {}}
      />
    )

    assert.ok(html.includes('LIVE'), 'Expected LIVE badge on streaming run')
    assert.ok(html.includes('Pinned'), 'Expected live run log drawer to be Pinned by default')
    assert.ok(html.includes('aria-pressed="true"'))
  })
})
