import React from 'react'
import { Loader2, Play } from 'lucide-react'
import { Button, Card } from '@heroui/react'
import { formatRelativeTime, formatUsd } from '../../../utils/format'
import { formatRunDuration, getRoutineRunBadgeMeta } from '../../../utils/routines'
import { SegmentedControl } from '../../common/SegmentedControl'
import type { Routine, RoutineRun } from '../../../types'
import type { RunHistoryFilter } from './useRoutineActions'

export interface RoutineRunHistoryListProps {
  routine: Routine
  runs: RoutineRun[]
  filteredRuns: RoutineRun[]
  selectedRunId: string | null
  historyFilter: RunHistoryFilter
  isRunsLoading: boolean
  canModify: boolean
  nowMs: number
  onSelectFilter: (filter: RunHistoryFilter) => void
  onSelectRun: (runId: string) => void
  onQuickRunNow: () => void
}

export const RoutineRunHistoryList: React.FC<RoutineRunHistoryListProps> = ({
  routine,
  runs,
  filteredRuns,
  selectedRunId,
  historyFilter,
  isRunsLoading,
  canModify,
  nowMs,
  onSelectFilter,
  onSelectRun,
  onQuickRunNow,
}) => {
  return (
    <Card className="w-full lg:w-72 shrink-0 lg:sticky lg:top-4 p-3.5 rounded-2xl border border-zinc-200/80 dark:border-zinc-700/80 bg-white/88 dark:bg-zinc-900/88 backdrop-blur-xl shadow-xs flex flex-col gap-3">
      <div className="flex items-center justify-between gap-2 px-0.5">
        <h3 className="text-sm font-bold font-heading text-zinc-900 dark:text-zinc-100">
          Run History
        </h3>
        <span className="px-2 py-0.5 rounded-full text-xs font-semibold bg-zinc-100 dark:bg-zinc-800 text-zinc-600 dark:text-zinc-300 tabular-nums">
          {filteredRuns.length}
        </span>
      </div>

      {runs.length > 1 && (
        <SegmentedControl<RunHistoryFilter>
          selectedId={historyFilter}
          onSelect={onSelectFilter}
          className="w-full"
          ariaLabel="Filter routine runs"
          items={[
            { id: 'all', label: 'All' },
            { id: 'findings', label: 'Warnings' },
            { id: 'failed', label: 'Failed' },
            { id: 'manual', label: 'Manual' },
          ]}
        />
      )}

      {isRunsLoading ? (
        <div className="py-10 flex items-center justify-center gap-2 text-sm text-zinc-400">
          <Loader2 size={15} className="animate-spin" />
          <span>Loading runs…</span>
        </div>
      ) : filteredRuns.length === 0 ? (
        <div className="py-10 text-center px-3">
          <p className="text-sm text-zinc-500 dark:text-zinc-400">
            {runs.length === 0
              ? 'No executions recorded yet.'
              : 'No runs match this filter.'}
          </p>
          {runs.length === 0 && canModify && !routine.archived_at && (
            <Button
              size="sm"
              variant="secondary"
              onPress={onQuickRunNow}
              className="mt-3 rounded-xl text-xs font-semibold inline-flex items-center gap-1.5 cursor-pointer"
            >
              <Play size={13} />
              <span>Trigger First Run</span>
            </Button>
          )}
        </div>
      ) : (
        <div className="flex flex-col gap-1 max-h-[620px] overflow-y-auto pr-0.5">
          {filteredRuns.map((r) => {
            const badge = getRoutineRunBadgeMeta(
              r.status,
              r.outcome,
              Boolean(r.output?.findings_acknowledged)
            )
            const isSelected = selectedRunId === r.id
            const findingsCount = r.output?.findings?.length ?? 0
            const runCost = Number(r.cost || 0)
            return (
              <button
                key={r.id}
                type="button"
                onClick={() => onSelectRun(r.id)}
                className={`w-full text-left p-3 rounded-xl border transition cursor-pointer flex flex-col gap-1.5 ${
                  isSelected
                    ? 'bg-teal-500/8 dark:bg-teal-500/12 border-teal-500/40 shadow-2xs'
                    : 'bg-transparent border-transparent hover:bg-zinc-100/80 dark:hover:bg-zinc-800/60'
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span
                    className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold border ${badge.classes}`}
                  >
                    <span className={`w-1.5 h-1.5 rounded-full ${badge.dotClass}`} />
                    <span>{badge.label}</span>
                  </span>
                  <span className="text-xs text-zinc-500 dark:text-zinc-400 tabular-nums">
                    {formatRelativeTime(r.started_at || r.created_at)}
                  </span>
                </div>

                <div className="flex items-center justify-between gap-2 text-xs text-zinc-500 dark:text-zinc-400 tabular-nums">
                  <span className="truncate">
                    {r.trigger === 'manual'
                      ? 'Manual'
                      : r.trigger === 'api'
                        ? 'API'
                        : 'Scheduled'}
                    {' · '}
                    {formatRunDuration(r.started_at, r.finished_at, nowMs)}
                  </span>
                  <div className="flex items-center gap-2 shrink-0">
                    {findingsCount > 0 && (
                      <span className="text-amber-600 dark:text-amber-400 font-semibold">
                        {findingsCount} finding{findingsCount === 1 ? '' : 's'}
                      </span>
                    )}
                    {runCost > 0 && <span>{formatUsd(runCost)}</span>}
                  </div>
                </div>
              </button>
            )
          })}
        </div>
      )}
    </Card>
  )
}

