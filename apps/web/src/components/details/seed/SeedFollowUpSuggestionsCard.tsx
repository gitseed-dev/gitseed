import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowUpRight, CheckCircle2, Play, Plus, Sparkles, X } from 'lucide-react'
import React, { useState } from 'react'
import { api } from '../../../api/client'
import { VIEWS } from '../../../constants'
import { useData } from '../../../context/DataContext'
import type { FollowUpSuggestionItem, Seed } from '../../../types'

const PRIORITY_STYLES: Record<FollowUpSuggestionItem['priority'], string> = {
  high: 'bg-red-500/10 text-red-600 dark:text-red-400 border-red-500/20',
  medium: 'bg-amber-500/10 text-amber-600 dark:text-amber-400 border-amber-500/20',
  low: 'bg-zinc-100 dark:bg-zinc-800 text-zinc-600 dark:text-zinc-400 border-zinc-200 dark:border-zinc-700',
}

const MODE_LABELS: Record<string, string> = {
  suggest: 'Suggest only',
  auto_stage: 'Auto-stage on merge',
  auto_chain: 'Autonomous chain on merge',
  off: 'Off',
}

export const SeedFollowUpSuggestionsCard: React.FC<{
  seed: Seed
  canContribute: boolean
}> = ({ seed, canContribute }) => {
  const queryClient = useQueryClient()
  const { navigateToDetail } = useData()
  const [busyIndex, setBusyIndex] = useState<number | null>(null)
  const [error, setError] = useState<string | null>(null)

  const { data } = useQuery({
    queryKey: ['seedFollowUpSuggestions', seed.id],
    queryFn: () => api.seeds.listFollowUpSuggestions(seed.id),
    staleTime: 15_000,
  })

  const visibleItems = (data?.items ?? []).filter(
    (item) => !item.dismissed || Boolean(item.planted_seed_id)
  )
  if (visibleItems.length === 0) return null

  const invalidateAll = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['seedFollowUpSuggestions', seed.id] }),
      queryClient.invalidateQueries({ queryKey: ['seedLinks', seed.id] }),
      queryClient.invalidateQueries({ queryKey: ['seeds'] }),
    ])
  }

  const handlePlant = async (item: FollowUpSuggestionItem, start: boolean) => {
    setBusyIndex(item.index)
    setError(null)
    try {
      await api.seeds.plantFollowUpSuggestion(seed.id, item.index, { start })
      await invalidateAll()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to plant follow-up seed')
    } finally {
      setBusyIndex(null)
    }
  }

  const handleDismiss = async (item: FollowUpSuggestionItem) => {
    setBusyIndex(item.index)
    setError(null)
    try {
      await api.seeds.dismissFollowUpSuggestion(seed.id, item.index)
      await invalidateAll()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to dismiss suggestion')
    } finally {
      setBusyIndex(null)
    }
  }

  const modeLabel = data?.mode ? MODE_LABELS[data.mode] || data.mode : 'Suggest only'

  return (
    <section
      data-testid="seed-follow-up-suggestions-card"
      className="rounded-2xl border border-zinc-200 dark:border-zinc-800 bg-white dark:bg-zinc-900 overflow-hidden"
    >
      <div className="flex items-center justify-between gap-3 px-6 py-3.5 border-b border-zinc-200 dark:border-zinc-800 bg-zinc-50/70 dark:bg-zinc-900/60">
        <div className="flex items-center gap-2 min-w-0">
          <Sparkles size={15} className="text-teal-500 shrink-0" />
          <h3 className="text-sm font-semibold text-zinc-900 dark:text-zinc-100 truncate">
            Suggested Follow-Ups
          </h3>
          <span className="text-[11px] font-medium px-1.5 py-0.5 rounded-full bg-zinc-100 dark:bg-zinc-800 text-zinc-600 dark:text-zinc-300 border border-zinc-200 dark:border-zinc-700">
            {visibleItems.length}
          </span>
        </div>
        <div className="flex items-center gap-2 text-xs text-zinc-500 dark:text-zinc-400 shrink-0">
          <span>{modeLabel}</span>
          {data?.mode === 'auto_chain' && (
            <span className="font-mono text-[11px] px-1.5 py-0.5 rounded bg-zinc-100 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700">
              {data.max_chain_depth === 0
                ? `depth ${data.chain_depth} · unlimited`
                : `depth ${data.chain_depth}/${data.max_chain_depth}`}
            </span>
          )}
        </div>
      </div>

      {error && (
        <div className="px-6 py-2 text-xs text-red-600 dark:text-red-400 bg-red-500/5 border-b border-zinc-200 dark:border-zinc-800">
          {error}
        </div>
      )}

      <div className="divide-y divide-zinc-100 dark:divide-zinc-800/80">
        {visibleItems.map((item) => {
          const isBusy = busyIndex === item.index
          return (
            <div
              key={`${item.run_id}-${item.index}`}
              className="px-6 py-4 flex flex-col sm:flex-row sm:items-start justify-between gap-3"
            >
              <div className="min-w-0 flex-1 space-y-1">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-sm font-medium text-zinc-900 dark:text-zinc-100">
                    {item.title}
                  </span>
                  <span
                    className={`text-[10px] font-medium px-1.5 py-0.5 rounded border capitalize ${PRIORITY_STYLES[item.priority]}`}
                  >
                    {item.priority}
                  </span>
                  <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-zinc-100 dark:bg-zinc-800 text-zinc-500 dark:text-zinc-400 border border-zinc-200 dark:border-zinc-700">
                    from {item.source_stage}
                  </span>
                </div>
                {item.description && (
                  <p className="text-xs text-zinc-600 dark:text-zinc-300 leading-relaxed">
                    {item.description}
                  </p>
                )}
                {item.rationale && (
                  <p className="text-xs text-zinc-500 dark:text-zinc-400 leading-relaxed">
                    {item.rationale}
                  </p>
                )}
              </div>

              <div className="flex items-center gap-1.5 shrink-0 sm:pt-0.5">
                {item.planted_seed_id ? (
                  <button
                    type="button"
                    onClick={() =>
                      navigateToDetail(VIEWS.SEEDS, item.planted_seed_id!)
                    }
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-medium bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20 hover:bg-emerald-500/15 transition-colors cursor-pointer"
                  >
                    <CheckCircle2 size={13} />
                    <span>#{item.planted_seed_number}</span>
                    <ArrowUpRight size={12} />
                  </button>
                ) : canContribute ? (
                  <>
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => void handlePlant(item, false)}
                      className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-medium border border-zinc-200 dark:border-zinc-700 bg-zinc-50 dark:bg-zinc-800 text-zinc-700 dark:text-zinc-200 hover:bg-zinc-100 dark:hover:bg-zinc-700 transition-colors disabled:opacity-50 cursor-pointer"
                      title="Create as a paused draft seed linked to this seed"
                    >
                      <Plus size={12} />
                      <span>Plant draft</span>
                    </button>
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => void handlePlant(item, true)}
                      className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-medium bg-teal-600 text-white hover:bg-teal-500 transition-colors disabled:opacity-50 cursor-pointer"
                      title="Create and immediately start this follow-up seed"
                    >
                      <Play size={11} />
                      <span>Plant &amp; start</span>
                    </button>
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => void handleDismiss(item)}
                      aria-label={`Dismiss follow-up ${item.title}`}
                      className="p-1 rounded-lg text-zinc-400 hover:text-zinc-700 dark:hover:text-zinc-200 hover:bg-zinc-100 dark:hover:bg-zinc-800 transition-colors disabled:opacity-50 cursor-pointer"
                      title="Dismiss suggestion"
                    >
                      <X size={14} />
                    </button>
                  </>
                ) : null}
              </div>
            </div>
          )
        })}
      </div>
    </section>
  )
}
