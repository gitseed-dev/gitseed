import React, { useState } from 'react'
import { Check, ChevronDown, ChevronRight, GitBranch, Loader2, Plus } from 'lucide-react'
import type { SuggestedFollowUpSeed } from '../../../../types'

export interface SuggestedFollowUpsCardProps {
  suggestedFollowUps: SuggestedFollowUpSeed[]
  maxTasks: number
  canContribute: boolean
  creatingFollowUpIdx: number | null
  createdFollowUps: Record<number, { id: string; number: number }>
  onCreateFollowUp: (item: SuggestedFollowUpSeed, idx: number) => void
}

export const SuggestedFollowUpsCard: React.FC<SuggestedFollowUpsCardProps> = ({
  suggestedFollowUps,
  maxTasks,
  canContribute,
  creatingFollowUpIdx,
  createdFollowUps,
  onCreateFollowUp,
}) => {
  const [collapsed, setCollapsed] = useState(false)

  return (
    <div className="p-3.5 sm:p-4 rounded-2xl bg-white/88 dark:bg-zinc-900/88 border border-amber-500/30 shadow-xs flex flex-col gap-2.5">
      <button
        type="button"
        onClick={() => setCollapsed((prev) => !prev)}
        className="w-full flex flex-wrap items-center justify-between gap-2 text-left cursor-pointer"
      >
        <span className="text-xs font-semibold text-zinc-900 dark:text-zinc-100 flex items-center gap-1.5">
          <GitBranch
            size={13}
            className="text-teal-600 dark:text-teal-400 shrink-0"
          />
          <span>Suggested Follow-Up Seeds ({suggestedFollowUps.length})</span>
          {collapsed ? (
            <ChevronRight size={14} className="text-zinc-400 shrink-0" />
          ) : (
            <ChevronDown size={14} className="text-zinc-400 shrink-0" />
          )}
        </span>
        <span className="text-xs text-zinc-500 dark:text-zinc-400">
          Split out to keep this seed within {maxTasks} tasks
        </span>
      </button>
      {!collapsed && (
        <div className="flex flex-col gap-1.5">
          {suggestedFollowUps.map((item, idx) => {
            const created = createdFollowUps[idx]
            const isCreating = creatingFollowUpIdx === idx
            return (
              <div
                key={`${idx}-${item.title}`}
                className="px-3 py-2 rounded-lg bg-zinc-50/90 dark:bg-zinc-800/60 border border-zinc-200/80 dark:border-zinc-700/70 flex flex-col sm:flex-row sm:items-center justify-between gap-2 text-xs"
              >
                <div className="min-w-0">
                  <div className="font-semibold text-zinc-900 dark:text-zinc-100 wrap-break-word">
                    {item.title}
                  </div>
                  {(item.rationale || item.description) && (
                    <div className="text-zinc-600 dark:text-zinc-400 mt-0.5 line-clamp-2 wrap-break-word">
                      {item.rationale || item.description}
                    </div>
                  )}
                </div>
                {canContribute && (
                  <div className="shrink-0">
                    {created ? (
                      <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-emerald-500/10 border border-emerald-500/25 text-emerald-700 dark:text-emerald-300 font-semibold">
                        <Check size={12} />
                        <span>Created #{created.number} (staged)</span>
                      </span>
                    ) : (
                      <button
                        type="button"
                        disabled={creatingFollowUpIdx !== null}
                        onClick={() => onCreateFollowUp(item, idx)}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-teal-600 hover:bg-teal-500 disabled:opacity-50 text-white font-semibold transition cursor-pointer"
                      >
                        {isCreating ? (
                          <Loader2 size={12} className="animate-spin" />
                        ) : (
                          <Plus size={12} />
                        )}
                        <span>Split into Follow-Up Seed</span>
                      </button>
                    )}
                  </div>
                )}
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}

