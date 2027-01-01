import type { Agent, BudgetEnforcement, Run, Seed } from '../types'

export type SeedCostClassification = 'enforced' | 'estimated' | 'mixed' | 'unpriced'

export interface SeedSpendSummary {
  billedSpend: number
  estimatedSubSpend: number
  unpricedTokens: number
  totalTokens: number
  classification: SeedCostClassification
}

export interface SpendBreakdown {
  billedSpend: number
  estimatedSubSpend: number
  totalCombinedValue: number
  billedTokens: number
  estimatedTokens: number
  unpricedTokens: number
  totalTokens: number
  hasBilled: boolean
  hasEstimated: boolean
  hasUnpriced: boolean
  bySeed: Map<string, SeedSpendSummary>
}

export function resolveRunCostEnforcement(
  run: Pick<Run, 'cost_enforcement' | 'output' | 'cost' | 'input_tokens' | 'output_tokens'>
): BudgetEnforcement {
  if (run.cost_enforcement === 'estimated' || run.cost_enforcement === 'unpriced') {
    return run.cost_enforcement
  }
  const out =
    run.output && typeof run.output === 'object'
      ? (run.output as Record<string, unknown>)
      : null
  if (out) {
    const rawEnf = out.cost_enforcement ?? out.budget_enforcement ?? out.enforcement
    if (rawEnf === 'estimated' || out.auth_mode === 'cli_oauth') {
      return 'estimated'
    }
    if (rawEnf === 'unpriced') {
      return 'unpriced'
    }
  }
  if (run.cost_enforcement === 'enforced') {
    return 'enforced'
  }
  return 'enforced'
}

export function summarizeSpendBreakdown(params: {
  runs: Run[]
  seeds?: Seed[]
  agents?: Agent[]
  isGlobalScope?: boolean
  projectEnforcement?: BudgetEnforcement | null
}): SpendBreakdown {
  const {
    runs,
    seeds = [],
    agents = [],
    isGlobalScope = false,
    projectEnforcement = null,
  } = params

  let billedSpend = 0
  let estimatedSubSpend = 0
  let billedTokens = 0
  let estimatedTokens = 0
  let unpricedTokens = 0
  let sawBilledRun = false
  let sawEstimatedRun = false
  let sawUnpricedRun = false

  const bySeed = new Map<string, SeedSpendSummary>()
  const seedsWithLoadedRuns = new Set<string>()

  const getOrInitSeed = (seedId: string): SeedSpendSummary => {
    const existing = bySeed.get(seedId)
    if (existing) return existing
    const created: SeedSpendSummary = {
      billedSpend: 0,
      estimatedSubSpend: 0,
      unpricedTokens: 0,
      totalTokens: 0,
      classification: 'enforced',
    }
    bySeed.set(seedId, created)
    return created
  }

  for (const r of runs) {
    const cost = Math.max(0, parseFloat(r.cost) || 0)
    const tok = Math.max(0, (r.input_tokens || 0) + (r.output_tokens || 0))
    const enf = resolveRunCostEnforcement(r)
    seedsWithLoadedRuns.add(r.seed_id)
    const seedEntry = getOrInitSeed(r.seed_id)
    seedEntry.totalTokens += tok

    if (enf === 'estimated') {
      estimatedSubSpend += cost
      estimatedTokens += tok
      seedEntry.estimatedSubSpend += cost
      if (cost > 0 || tok > 0) sawEstimatedRun = true
    } else if (enf === 'unpriced' || (cost <= 0 && tok > 0 && projectEnforcement === 'unpriced')) {
      unpricedTokens += tok
      seedEntry.unpricedTokens += tok
      if (tok > 0) sawUnpricedRun = true
    } else {
      billedSpend += cost
      billedTokens += tok
      seedEntry.billedSpend += cost
      if (cost > 0) sawBilledRun = true
    }
  }

  // Account for seeds whose historical runs are not loaded in the current slice
  for (const s of seeds) {
    const seedCost = Math.max(0, parseFloat(s.spent) || 0)
    if (!seedsWithLoadedRuns.has(s.id)) {
      const seedEntry = getOrInitSeed(s.id)
      if (seedCost > 0) {
        if (projectEnforcement === 'estimated') {
          estimatedSubSpend += seedCost
          seedEntry.estimatedSubSpend += seedCost
          sawEstimatedRun = true
        } else if (projectEnforcement === 'unpriced') {
          sawUnpricedRun = true
        } else {
          billedSpend += seedCost
          seedEntry.billedSpend += seedCost
          sawBilledRun = true
        }
      }
    } else {
      // If a seed's cumulative `spent` exceeds the sum of currently loaded runs for that seed,
      // attribute the unloaded remainder using the seed's observed run classification.
      const seedEntry = getOrInitSeed(s.id)
      const loadedSeedCost = seedEntry.billedSpend + seedEntry.estimatedSubSpend
      const delta = seedCost - loadedSeedCost
      if (delta > 0.0001) {
        if (seedEntry.estimatedSubSpend > 0 && seedEntry.billedSpend <= 0) {
          estimatedSubSpend += delta
          seedEntry.estimatedSubSpend += delta
        } else if (projectEnforcement === 'estimated' && seedEntry.billedSpend <= 0) {
          estimatedSubSpend += delta
          seedEntry.estimatedSubSpend += delta
          sawEstimatedRun = true
        } else {
          billedSpend += delta
          seedEntry.billedSpend += delta
          sawBilledRun = true
        }
      }
    }
  }

  // Global-only fallback when no runs/seeds carry spend yet but agent totals exist (metered only)
  if (
    isGlobalScope &&
    runs.length === 0 &&
    billedSpend <= 0 &&
    estimatedSubSpend <= 0 &&
    projectEnforcement !== 'estimated'
  ) {
    const agentSpend = agents.reduce((acc, a) => acc + Math.max(0, parseFloat(a.total_cost) || 0), 0)
    if (agentSpend > 0) {
      billedSpend = agentSpend
      sawBilledRun = true
    }
  }

  for (const [, entry] of bySeed) {
    if (entry.billedSpend > 0 && entry.estimatedSubSpend > 0) {
      entry.classification = 'mixed'
    } else if (entry.estimatedSubSpend > 0) {
      entry.classification = 'estimated'
    } else if (entry.billedSpend <= 0 && entry.unpricedTokens > 0) {
      entry.classification = 'unpriced'
    } else {
      entry.classification = 'enforced'
    }
  }

  const totalTokens = billedTokens + estimatedTokens + unpricedTokens
  const totalCombinedValue = billedSpend + estimatedSubSpend

  return {
    billedSpend,
    estimatedSubSpend,
    totalCombinedValue,
    billedTokens,
    estimatedTokens,
    unpricedTokens,
    totalTokens,
    hasBilled: sawBilledRun || billedSpend > 0,
    hasEstimated: sawEstimatedRun || estimatedSubSpend > 0,
    hasUnpriced: sawUnpricedRun || unpricedTokens > 0,
    bySeed,
  }
}

