import React from 'react'
import {
  AlertTriangle,
  Archive,
  CalendarClock,
  Copy,
  Edit2,
  Loader2,
  Play,
  RotateCcw,
  SlidersHorizontal,
  Square,
} from 'lucide-react'
import { Button, Card } from '@heroui/react'
import { formatRelativeTime, formatUsd } from '../../../utils/format'
import {
  ROUTINE_WORKSPACE_LABELS,
  formatCountdownTo,
  getRoutineRunBadgeMeta,
  getSparkCellMeta,
  isRoutineFindingsAcknowledged,
} from '../../../utils/routines'
import { ActionMenu } from '../../common/ActionMenu'
import { PageBreadcrumb } from '../../common/PageBreadcrumb'
import { RuntimeIcon } from '../../common/ProviderIcon'
import { ToggleSwitch } from '../../common/ToggleSwitch'
import { Tooltip } from '../../common/Tooltip'
import type { Agent, Project, Routine, RoutineRun } from '../../../types'

export interface RoutineHeaderStripProps {
  routine: Routine
  project: Project | null
  assignedAgent: Agent | null
  canModify: boolean
  activeRun: RoutineRun | null
  selectedRunId: string | null
  passRateStats: { pct: number; passed: number; total: number } | null
  nowMs: number
  isTogglingEnabled: boolean
  isCancelling: boolean
  isTriggering: boolean
  isDuplicating: boolean
  isRestoring: boolean
  actionError: string | null
  onDismissError: () => void
  onBackToRoutines: () => void
  onToggleEnabled: (nextEnabled: boolean) => void
  onOpenEdit: () => void
  onOpenSetCap: () => void
  onOpenRunModal: () => void
  onQuickRunNow: () => void
  onCancelRun: (runId: string) => void
  onDuplicate: () => void
  onOpenArchiveDialog: () => void
  onRestore: () => void
  onSelectSparkRun: (runId: string) => void
}

export const RoutineHeaderStrip: React.FC<RoutineHeaderStripProps> = ({
  routine,
  project,
  assignedAgent,
  canModify,
  activeRun,
  selectedRunId,
  passRateStats,
  nowMs,
  isTogglingEnabled,
  isCancelling,
  isTriggering,
  isDuplicating,
  isRestoring,
  actionError,
  onDismissError,
  onBackToRoutines,
  onToggleEnabled,
  onOpenEdit,
  onOpenSetCap,
  onOpenRunModal,
  onQuickRunNow,
  onCancelRun,
  onDuplicate,
  onOpenArchiveDialog,
  onRestore,
  onSelectSparkRun,
}) => {
  const autoPaused =
    !routine.archived_at && !routine.enabled && routine.consecutive_failures > 0
  const hasSchedule = Boolean(routine.schedule_cron)
  const latestBadge = getRoutineRunBadgeMeta(
    routine.last_run_status,
    routine.last_outcome,
    isRoutineFindingsAcknowledged(routine)
  )

  return (
    <>
      <div className="flex flex-col gap-3.5 pb-4 border-b border-zinc-200 dark:border-zinc-700/80">
        <PageBreadcrumb
          project={project}
          hideProject={!project}
          items={[
            {
              label: 'Routines',
              onClick: onBackToRoutines,
            },
          ]}
          currentLabel={routine.name}
        />

        <div className="flex flex-col lg:flex-row lg:items-start justify-between gap-4">
          <div className="min-w-0 flex-1 space-y-1.5">
            <div className="flex items-center gap-2.5 flex-wrap">
              <h2 className="text-2xl font-extrabold tracking-tight font-heading text-zinc-900 dark:text-zinc-100">
                {routine.name}
              </h2>
              {routine.archived_at ? (
                <span className="px-2 py-0.5 rounded-lg text-xs font-semibold bg-amber-500/12 text-amber-700 dark:text-amber-300 border border-amber-500/25">
                  Archived
                </span>
              ) : !canModify && (hasSchedule || !routine.enabled) ? (
                routine.enabled ? (
                  <span className="px-2 py-0.5 rounded-lg text-xs font-semibold bg-emerald-500/12 text-emerald-700 dark:text-emerald-300 border border-emerald-500/25">
                    Schedule active
                  </span>
                ) : (
                  <span className="px-2 py-0.5 rounded-lg text-xs font-semibold bg-zinc-200/80 dark:bg-zinc-800 text-zinc-600 dark:text-zinc-400 border border-zinc-300/80 dark:border-zinc-700">
                    Schedule paused
                  </span>
                )
              ) : null}
            </div>

            {routine.description && (
              <p className="text-sm text-zinc-500 dark:text-zinc-400 max-w-3xl leading-relaxed">
                {routine.description}
              </p>
            )}

            <div className="flex items-center gap-2.5 flex-wrap pt-1 text-xs sm:text-sm text-zinc-500 dark:text-zinc-400">
              {!project && (
                <>
                  <span className="font-medium text-zinc-700 dark:text-zinc-300">
                    Organization-wide
                  </span>
                  <span className="text-zinc-300 dark:text-zinc-600">·</span>
                </>
              )}

              {assignedAgent && (
                <>
                  <span className="inline-flex items-center gap-1.5 font-mono font-medium text-zinc-700 dark:text-zinc-200">
                    <RuntimeIcon runtime={assignedAgent.runtime} size={13} />
                    <span>@{assignedAgent.handle}</span>
                  </span>
                  <span className="text-zinc-300 dark:text-zinc-600">·</span>
                </>
              )}

              <span className="inline-flex items-center gap-1.5">
                <CalendarClock size={13} className="text-zinc-400 shrink-0" />
                <span>
                  {routine.schedule_summary}
                  {routine.schedule_cron ? ` (${routine.timezone})` : ''}
                </span>
              </span>

              <span className="text-zinc-300 dark:text-zinc-600">·</span>

              <span>
                {ROUTINE_WORKSPACE_LABELS[routine.workspace_mode]}
                {routine.ref ? (
                  <span className="font-mono text-xs text-zinc-600 dark:text-zinc-300">
                    {' '}
                    ({routine.ref})
                  </span>
                ) : null}
              </span>
            </div>
          </div>

          {canModify && !routine.archived_at && (
            <div className="flex items-center gap-2.5 flex-wrap shrink-0">
              {(hasSchedule || !routine.enabled) && (
                <div className="flex items-center gap-2 px-3 py-1.5 rounded-xl bg-white/88 dark:bg-zinc-900/88 border border-zinc-200/80 dark:border-zinc-700/80">
                  <ToggleSwitch
                    size="sm"
                    checked={routine.enabled}
                    disabled={isTogglingEnabled}
                    onChange={onToggleEnabled}
                    ariaLabel={
                      routine.enabled ? 'Pause schedule' : 'Resume schedule'
                    }
                  />
                  <span className="text-xs font-semibold text-zinc-700 dark:text-zinc-300">
                    {routine.enabled ? 'Schedule active' : 'Schedule paused'}
                  </span>
                </div>
              )}

              <Button
                size="sm"
                variant="secondary"
                onPress={onOpenEdit}
                className="rounded-xl border border-zinc-200 dark:border-zinc-700/80 text-xs font-semibold inline-flex items-center gap-1.5 cursor-pointer"
              >
                <Edit2 size={13} />
                <span>Edit</span>
              </Button>

              {activeRun ? (
                <Button
                  size="sm"
                  variant="danger"
                  isDisabled={isCancelling}
                  onPress={() => onCancelRun(activeRun.id)}
                  className="rounded-xl text-xs font-semibold inline-flex items-center gap-1.5 cursor-pointer"
                >
                  {isCancelling ? (
                    <Loader2 size={13} className="animate-spin" />
                  ) : (
                    <Square size={12} />
                  )}
                  <span>Stop Active Run</span>
                </Button>
              ) : (
                <div className="inline-flex items-center gap-1.5">
                  <Button
                    size="sm"
                    variant="primary"
                    isDisabled={isTriggering}
                    onPress={onQuickRunNow}
                    className="bg-teal-600 hover:bg-teal-500 text-white rounded-xl text-xs font-semibold px-3.5 inline-flex items-center gap-1.5 shadow-md shadow-teal-600/20 cursor-pointer"
                  >
                    {isTriggering ? (
                      <Loader2 size={13} className="animate-spin" />
                    ) : (
                      <Play size={13} />
                    )}
                    <span>Run now</span>
                  </Button>
                  {routine.input_schema.length === 0 &&
                    routine.project_id &&
                    routine.workspace_mode !== 'no_repo' && (
                      <Tooltip content="Run with branch or ref override">
                        <Button
                          size="sm"
                          variant="secondary"
                          onPress={onOpenRunModal}
                          aria-label="Run with custom options"
                          className="rounded-xl border border-zinc-200 dark:border-zinc-700/80 text-xs font-semibold inline-flex items-center gap-1.5 cursor-pointer"
                        >
                          <SlidersHorizontal size={13} />
                          <span>Options…</span>
                        </Button>
                      </Tooltip>
                    )}
                </div>
              )}

              <ActionMenu
                ariaLabel="More routine actions"
                items={[
                  {
                    label: 'Duplicate',
                    icon: <Copy size={14} />,
                    disabled: isDuplicating,
                    onClick: onDuplicate,
                  },
                  {
                    label: 'Archive Routine',
                    icon: <Archive size={14} />,
                    variant: 'danger',
                    dividerBefore: true,
                    onClick: onOpenArchiveDialog,
                  },
                ]}
              />
            </div>
          )}

          {canModify && Boolean(routine.archived_at) && (
            <div className="flex items-center gap-2.5 flex-wrap shrink-0">
              <Button
                size="sm"
                variant="secondary"
                isDisabled={isRestoring}
                onPress={onRestore}
                className="rounded-xl border border-zinc-200 dark:border-zinc-700/80 text-xs font-semibold inline-flex items-center gap-1.5 cursor-pointer"
              >
                {isRestoring ? (
                  <Loader2 size={13} className="animate-spin" />
                ) : (
                  <RotateCcw size={13} />
                )}
                <span>Restore Routine</span>
              </Button>

              <ActionMenu
                ariaLabel="More routine actions"
                items={[
                  {
                    label: 'Duplicate',
                    icon: <Copy size={14} />,
                    disabled: isDuplicating,
                    onClick: onDuplicate,
                  },
                ]}
              />
            </div>
          )}
        </div>
      </div>

      {actionError && (
        <div className="p-3.5 rounded-xl bg-rose-500/10 border border-rose-500/30 text-sm text-rose-700 dark:text-rose-300 font-medium flex items-center justify-between gap-3">
          <span>{actionError}</span>
          <button
            type="button"
            onClick={onDismissError}
            className="text-xs font-semibold text-rose-600 dark:text-rose-300 hover:underline shrink-0 cursor-pointer"
          >
            Dismiss
          </button>
        </div>
      )}

      {routine.archived_at && (
        <div className="p-4 rounded-2xl bg-zinc-100/90 dark:bg-zinc-900/90 border border-zinc-200 dark:border-zinc-700/80 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="flex items-start gap-2.5 text-sm text-zinc-700 dark:text-zinc-300">
            <Archive size={16} className="text-zinc-500 shrink-0 mt-0.5" />
            <div>
              <p className="font-semibold text-zinc-900 dark:text-zinc-100">
                This routine is archived
              </p>
              <p className="text-xs sm:text-sm text-zinc-500 dark:text-zinc-400 mt-0.5">
                Its recurring schedule is disabled while past execution reports and audit logs remain preserved.
              </p>
            </div>
          </div>
          {canModify && (
            <Button
              size="sm"
              variant="secondary"
              isDisabled={isRestoring}
              onPress={onRestore}
              className="rounded-xl border border-zinc-200 dark:border-zinc-700/80 text-xs font-semibold inline-flex items-center gap-1.5 shrink-0 cursor-pointer"
            >
              {isRestoring ? (
                <Loader2 size={13} className="animate-spin" />
              ) : (
                <RotateCcw size={13} />
              )}
              <span>Restore Routine</span>
            </Button>
          )}
        </div>
      )}

      {autoPaused && (
        <div className="p-4 rounded-2xl bg-amber-500/10 border border-amber-500/30 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="flex items-start gap-2.5 text-sm text-amber-800 dark:text-amber-200">
            <AlertTriangle size={16} className="text-amber-500 shrink-0 mt-0.5" />
            <div>
              <p className="font-semibold">
                Auto-paused after {routine.consecutive_failures} consecutive failed run
                {routine.consecutive_failures === 1 ? '' : 's'}
              </p>
              <p className="text-xs sm:text-sm text-amber-700/90 dark:text-amber-300/80 mt-0.5">
                Inspect the failure details below, then resume the schedule when ready.
              </p>
            </div>
          </div>
          {canModify && (
            <Button
              size="sm"
              variant="secondary"
              onPress={() => onToggleEnabled(true)}
              className="rounded-xl text-xs font-semibold shrink-0 inline-flex items-center gap-1.5 cursor-pointer"
            >
              <RotateCcw size={13} />
              <span>Resume Schedule</span>
            </Button>
          )}
        </div>
      )}

      <Card className="p-0 rounded-2xl border border-zinc-200/80 dark:border-zinc-700/80 bg-white/88 dark:bg-zinc-900/88 backdrop-blur-xl shadow-xs overflow-hidden">
        <div className="grid grid-cols-1 sm:grid-cols-3 divide-y sm:divide-y-0 sm:divide-x divide-zinc-200/80 dark:divide-zinc-800">
          <div className="p-4 sm:px-5 flex flex-col gap-1">
            {!hasSchedule && !routine.archived_at ? (
              <>
                <span className="text-xs font-semibold text-zinc-500 dark:text-zinc-400">
                  Last Run
                </span>
                <div className="flex items-baseline gap-2 flex-wrap">
                  <span className="text-lg font-bold font-heading text-zinc-900 dark:text-zinc-100 tabular-nums">
                    {routine.last_run_at
                      ? formatRelativeTime(routine.last_run_at)
                      : 'Not run yet'}
                  </span>
                  <span className="text-xs text-zinc-500 dark:text-zinc-400">
                    {routine.last_run_status
                      ? `· ${latestBadge.label}`
                      : 'On-demand routine'}
                  </span>
                </div>
              </>
            ) : (
              <>
                <span className="text-xs font-semibold text-zinc-500 dark:text-zinc-400">
                  Next Run
                </span>
                <div className="flex items-baseline gap-2 flex-wrap">
                  <span className="text-lg font-bold font-heading text-zinc-900 dark:text-zinc-100 tabular-nums">
                    {routine.archived_at
                      ? 'Archived'
                      : !routine.enabled
                        ? 'Schedule paused'
                        : formatCountdownTo(routine.next_run_at, nowMs)}
                  </span>
                  {routine.enabled && routine.next_run_at && (
                    <span className="text-xs text-zinc-500 dark:text-zinc-400 tabular-nums">
                      {new Date(routine.next_run_at).toLocaleString([], {
                        month: 'short',
                        day: 'numeric',
                        hour: '2-digit',
                        minute: '2-digit',
                      })}
                    </span>
                  )}
                </div>
              </>
            )}
          </div>

          <div className="p-4 sm:px-5 flex flex-col gap-1.5">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-semibold text-zinc-500 dark:text-zinc-400">
                Recent Health
              </span>
              <span className="text-xs font-medium text-zinc-600 dark:text-zinc-300 tabular-nums">
                {passRateStats
                  ? `${passRateStats.pct}% pass · ${routine.total_runs} run${
                      routine.total_runs === 1 ? '' : 's'
                    }`
                  : 'No runs yet'}
              </span>
            </div>
            <div className="flex items-center gap-1 min-h-5">
              {routine.recent_runs.length === 0 ? (
                <span className="text-sm text-zinc-400 dark:text-zinc-500">
                  Run history will appear here
                </span>
              ) : (
                routine.recent_runs.map((rr) => {
                  const cell = getSparkCellMeta(rr)
                  const isSelected = selectedRunId === rr.id
                  return (
                    <Tooltip key={rr.id} content={cell.title}>
                      <button
                        type="button"
                        onClick={() => onSelectSparkRun(rr.id)}
                        aria-label={cell.title}
                        className={`w-3.5 h-5 rounded-sm transition cursor-pointer ${cell.bgClass} ${
                          isSelected
                            ? 'ring-2 ring-offset-1 ring-teal-500 dark:ring-offset-zinc-900'
                            : 'opacity-85 hover:opacity-100'
                        }`}
                      />
                    </Tooltip>
                  )
                })
              )}
            </div>
          </div>

          <div className="p-4 sm:px-5 flex flex-col gap-1">
            <span className="text-xs font-semibold text-zinc-500 dark:text-zinc-400">
              Total Spend
            </span>
            <div className="flex items-center gap-2 flex-wrap">
              <span className="text-lg font-bold font-heading text-zinc-900 dark:text-zinc-100 tabular-nums">
                {formatUsd(routine.total_cost)}
              </span>
              {routine.max_cost_per_run ? (
                <span className="text-xs text-zinc-500 dark:text-zinc-400 tabular-nums">
                  Cap {formatUsd(routine.max_cost_per_run)}/run
                </span>
              ) : (
                <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-md bg-amber-500/10 border border-amber-500/25 text-xs font-medium text-amber-700 dark:text-amber-300">
                  <AlertTriangle size={11} className="text-amber-500 shrink-0" />
                  <span>No per-run cap</span>
                  {canModify && !routine.archived_at && (
                    <>
                      <span className="text-amber-400/70">·</span>
                      <button
                        type="button"
                        onClick={onOpenSetCap}
                        className="font-semibold underline underline-offset-2 hover:opacity-80 cursor-pointer"
                      >
                        Set cap
                      </button>
                    </>
                  )}
                </span>
              )}
            </div>
          </div>
        </div>
      </Card>
    </>
  )
}

