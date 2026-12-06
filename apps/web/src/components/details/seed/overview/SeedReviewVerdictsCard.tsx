import React, { useState } from 'react'
import {
  AlertCircle,
  AlertTriangle,
  Check,
  ChevronDown,
  ChevronRight,
  Columns2,
  Loader2,
  ShieldCheck,
  XCircle,
} from 'lucide-react'
import { Card } from '@heroui/react'
import { MarkdownContent } from '../../../common/MarkdownContent'
import { sectionCardClass } from './useJustUpdated'
import type { Agent, Run } from '../../../../types'

export interface SeedReviewVerdictsCardProps {
  reviewCycleRuns: Run[]
  reviewAllRunsCount: number
  isReviewWorking: boolean
  anyReviewHasBlockingFindings: boolean
  agents: Agent[]
  onOpenCompareReview: () => void
}

export const SeedReviewVerdictsCard: React.FC<SeedReviewVerdictsCardProps> = ({
  reviewCycleRuns,
  reviewAllRunsCount,
  isReviewWorking,
  anyReviewHasBlockingFindings,
  agents,
  onOpenCompareReview,
}) => {
  const [isReviewCollapsed, setIsReviewCollapsed] = useState(false)

  return (
    <Card className={sectionCardClass(isReviewWorking)}>
      <div
        className={`flex flex-col gap-2.5 min-w-0 ${
          isReviewCollapsed
            ? ''
            : 'pb-3 border-b border-zinc-100 dark:border-zinc-800'
        }`}
      >
        <div className="flex items-center justify-between gap-3 min-w-0">
          <button
            type="button"
            onClick={() => setIsReviewCollapsed((prev) => !prev)}
            className="flex items-center gap-2.5 text-left cursor-pointer group min-w-0 flex-1"
          >
            <div
              className={`w-8 h-8 rounded-xl flex items-center justify-center shrink-0 ${
                anyReviewHasBlockingFindings
                  ? 'bg-amber-500/15 text-amber-600 dark:text-amber-400'
                  : 'bg-teal-500/10 text-teal-600 dark:text-teal-400'
              }`}
            >
              <ShieldCheck size={16} />
            </div>
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-1.5 min-w-0">
                <h3 className="font-heading font-bold text-sm sm:text-base text-zinc-900 dark:text-zinc-100 truncate">
                  Code Review Verdicts ({reviewCycleRuns.length})
                </h3>
                <span className="text-zinc-400 group-hover:text-zinc-700 dark:group-hover:text-zinc-200 transition shrink-0">
                  {isReviewCollapsed ? (
                    <ChevronRight size={16} />
                  ) : (
                    <ChevronDown size={16} />
                  )}
                </span>
              </div>
              <p
                className="text-xs text-zinc-500 dark:text-zinc-400 truncate"
                title="All reviewer opinions are shown together and recorded in the approval snapshot"
              >
                All reviewer opinions are shown together and recorded in the
                approval snapshot
              </p>
            </div>
          </button>

          <div className="flex items-center gap-2 shrink-0">
            {!isReviewCollapsed && reviewAllRunsCount >= 2 && (
              <button
                type="button"
                onClick={onOpenCompareReview}
                className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-xl text-xs font-semibold bg-teal-500/10 hover:bg-teal-500/20 text-teal-700 dark:text-teal-300 border border-teal-500/25 transition cursor-pointer shrink-0 whitespace-nowrap"
                title="Compare Review verdicts side-by-side"
              >
                <Columns2 size={13} className="shrink-0" />
                <span>Compare Drafts ({reviewAllRunsCount})</span>
              </button>
            )}
            {anyReviewHasBlockingFindings && (
              <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-semibold bg-amber-500/15 border border-amber-500/30 text-amber-700 dark:text-amber-300 shrink-0 whitespace-nowrap">
                <AlertTriangle size={12} className="shrink-0" />
                <span className="hidden xl:inline">
                  Blocking findings reported
                </span>
                <span className="xl:hidden">Blocking findings</span>
              </span>
            )}
          </div>
        </div>
      </div>

      {!isReviewCollapsed && (
        <div className="flex flex-col gap-3 min-w-0">
          {reviewCycleRuns.map((r) => {
            const ag = r.agent_id
              ? agents.find((a) => a.id === r.agent_id)
              : undefined
            const handle = ag ? `@${ag.handle}` : '@reviewer'
            const out = (r.output || {}) as Record<string, unknown>
            const isSucceeded = r.status === 'succeeded'
            const isActive =
              r.status === 'running' ||
              r.status === 'starting' ||
              r.status === 'queued'
            const isFailed = r.status === 'failed' || r.status === 'timed_out'
            const approved = isSucceeded ? out.approved !== false : null
            const summaryComment =
              typeof out.summary_comment === 'string'
                ? out.summary_comment.trim()
                : ''
            const findings = Array.isArray(out.findings)
              ? out.findings.filter(
                  (f): f is string => typeof f === 'string' && Boolean(f.trim())
                )
              : []

            return (
              <div
                key={r.id}
                className={`p-4 rounded-xl border flex flex-col gap-2.5 min-w-0 ${
                  approved === false
                    ? 'bg-amber-50/60 dark:bg-amber-950/30 border-amber-500/30'
                    : isFailed
                      ? 'bg-rose-50/60 dark:bg-rose-950/30 border-rose-500/25'
                      : 'bg-zinc-50/80 dark:bg-zinc-800/40 border-zinc-200 dark:border-zinc-700/80'
                }`}
              >
                <div className="flex items-center justify-between gap-2 min-w-0">
                  <div className="flex items-center gap-2 min-w-0 flex-1">
                    <span
                      title={handle}
                      className="text-xs font-mono font-bold text-zinc-900 dark:text-zinc-100 max-w-[160px] sm:max-w-[200px] truncate shrink-0"
                    >
                      {handle}
                    </span>
                    {ag && (
                      <span
                        title={`${ag.model} · ${ag.runtime}`}
                        className="text-xs font-mono text-zinc-500 dark:text-zinc-400 truncate min-w-0"
                      >
                        {ag.model} · {ag.runtime}
                      </span>
                    )}
                  </div>

                  {isActive ? (
                    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-xs font-semibold bg-sky-500/15 text-sky-700 dark:text-sky-300 border border-sky-500/25 shrink-0 whitespace-nowrap">
                      <Loader2 size={11} className="animate-spin shrink-0" />
                      <span>Reviewing…</span>
                    </span>
                  ) : isFailed ? (
                    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-xs font-semibold bg-rose-500/15 text-rose-700 dark:text-rose-300 border border-rose-500/25 shrink-0 whitespace-nowrap">
                      <XCircle size={11} className="shrink-0" />
                      <span>Failed</span>
                    </span>
                  ) : approved ? (
                    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-xs font-semibold bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border border-emerald-500/25 shrink-0 whitespace-nowrap">
                      <Check size={11} className="shrink-0" />
                      <span>Approved</span>
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-xs font-semibold bg-amber-500/15 text-amber-800 dark:text-amber-300 border border-amber-500/30 shrink-0 whitespace-nowrap">
                      <AlertCircle size={11} className="shrink-0" />
                      <span>Changes Requested</span>
                    </span>
                  )}
                </div>

                {isFailed && r.error && (
                  <p className="text-xs text-rose-600 dark:text-rose-400 font-mono">
                    {r.error}
                  </p>
                )}

                {summaryComment && (
                  <div className="text-xs sm:text-sm text-zinc-800 dark:text-zinc-200">
                    <MarkdownContent content={summaryComment} />
                  </div>
                )}

                {findings.length > 0 && (
                  <div className="pt-2 border-t border-zinc-200/70 dark:border-zinc-700/70 flex flex-col gap-1.5">
                    <span className="text-xs font-bold uppercase tracking-wider text-zinc-500 dark:text-zinc-400">
                      Findings ({findings.length})
                    </span>
                    <ul className="space-y-1 text-xs text-zinc-800 dark:text-zinc-200">
                      {findings.map((finding, idx) => (
                        <li
                          key={`${idx}-${finding}`}
                          className="flex items-start gap-2"
                        >
                          <span
                            className={`mt-1 w-1.5 h-1.5 rounded-full shrink-0 ${
                              approved === false
                                ? 'bg-amber-500'
                                : 'bg-teal-500'
                            }`}
                          />
                          <span className="min-w-0 flex-1">{finding}</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            )
          })}
        </div>
      )}
    </Card>
  )
}

