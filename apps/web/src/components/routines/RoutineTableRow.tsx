import React from 'react'
import {
  AlertTriangle,
  Archive,
  CalendarClock,
  Copy,
  Edit2,
  FolderGit2,
  Loader2,
  Play,
  RotateCcw,
  ShieldCheck,
  SlidersHorizontal,
} from 'lucide-react'
import { formatRelativeTime, formatUsd } from '../../utils/format'
import {
  ROUTINE_WORKSPACE_LABELS,
  formatCountdownTo,
  getRoutineRunBadgeMeta,
  getSparkCellMeta,
  isRoutineFindingsAcknowledged,
} from '../../utils/routines'
import { ActionMenu, type ActionMenuItem } from '../common/ActionMenu'
import { RuntimeIcon } from '../common/ProviderIcon'
import { ToggleSwitch } from '../common/ToggleSwitch'
import { Tooltip } from '../common/Tooltip'
import type { Agent, Project, Routine } from '../../types'

export interface RoutineTableRowProps {
  routine: Routine
  agent: Agent | undefined
  project: Project | null | undefined
  selectedProject: string | null
  canModify: boolean
  nowMs: number
  isTriggering: boolean
  isToggling: boolean
  isRestoring: boolean
  onOpenRoutine: (routineId: string, runId?: string) => void
  onInlineRunNow: (e: React.MouseEvent, routine: Routine) => void
  onOpenRunModal: (routine: Routine) => void
  onOpenEdit: (routine: Routine) => void
  onDuplicate: (routine: Routine) => void
  onRequestArchive: (routine: Routine) => void
  onRestore: (routine: Routine) => void
  onToggleEnabled: (routine: Routine, nextEnabled: boolean) => void
}

export const RoutineTableRow: React.FC<RoutineTableRowProps> = ({
  routine,
  agent,
  project,
  selectedProject,
  canModify,
  nowMs,
  isTriggering,
  isToggling,
  isRestoring,
  onOpenRoutine,
  onInlineRunNow,
  onOpenRunModal,
  onOpenEdit,
  onDuplicate,
  onRequestArchive,
  onRestore,
  onToggleEnabled,
}) => {
  const latestBadge = getRoutineRunBadgeMeta(
    routine.last_run_status,
    routine.last_outcome,
    isRoutineFindingsAcknowledged(routine)
  )
  const autoPaused =
    !routine.archived_at && !routine.enabled && routine.consecutive_failures > 0

  const menuItems: ActionMenuItem[] = [
    {
      label: 'Inspect History & Logs',
      icon: <CalendarClock size={14} />,
      onClick: () => onOpenRoutine(routine.id),
    },
  ]

  if (canModify && !routine.archived_at) {
    menuItems.push(
      {
        label: 'Run with custom options…',
        icon: <SlidersHorizontal size={14} />,
        onClick: () => onOpenRunModal(routine),
      },
      {
        label: 'Edit Routine',
        icon: <Edit2 size={14} />,
        onClick: () => onOpenEdit(routine),
      },
      {
        label: 'Duplicate',
        icon: <Copy size={14} />,
        onClick: () => onDuplicate(routine),
      },
      {
        label: 'Archive Routine',
        icon: <Archive size={14} />,
        variant: 'danger',
        dividerBefore: true,
        onClick: () => onRequestArchive(routine),
      }
    )
  } else if (canModify && routine.archived_at) {
    menuItems.push(
      {
        label: 'Restore Routine',
        icon: <RotateCcw size={14} />,
        disabled: isRestoring,
        onClick: () => onRestore(routine),
      },
      {
        label: 'Duplicate',
        icon: <Copy size={14} />,
        onClick: () => onDuplicate(routine),
      }
    )
  }

  return (
    <tr
      onClick={() => onOpenRoutine(routine.id)}
      className="hover:bg-zinc-50/90 dark:hover:bg-zinc-800/40 transition-colors cursor-pointer group"
    >
      {/* Routine Name & Badges */}
      <td className="py-3.5 px-4 max-w-[290px]">
        <div className="flex flex-col gap-1 min-w-0">
          <div className="flex items-center gap-2 min-w-0">
            <span className="font-semibold text-sm text-zinc-900 dark:text-zinc-100 group-hover:text-teal-600 dark:group-hover:text-teal-400 transition-colors truncate">
              {routine.name}
            </span>
            {routine.archived_at && (
              <span className="px-2 py-0.5 rounded-md text-xs font-semibold bg-zinc-100 dark:bg-zinc-800 text-zinc-500 dark:text-zinc-400 border border-zinc-200 dark:border-zinc-700/80 shrink-0">
                Archived
              </span>
            )}
            {autoPaused && (
              <Tooltip content="Auto-paused after consecutive failures">
                <AlertTriangle size={13} className="text-amber-500 shrink-0" />
              </Tooltip>
            )}
          </div>
          <div className="flex items-center gap-1.5 flex-wrap text-xs text-zinc-500 dark:text-zinc-400">
            {!selectedProject && (
              <span className="inline-flex items-center gap-1 font-mono text-zinc-600 dark:text-zinc-300">
                <FolderGit2 size={11} className="text-zinc-400" />
                <span>{project ? project.slug : 'org-wide'}</span>
              </span>
            )}
            {routine.gitseed_mcp_mode !== 'off' && (
              <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-teal-500/10 text-teal-700 dark:text-teal-300 font-medium">
                <ShieldCheck size={10} />
                <span>MCP</span>
              </span>
            )}
            {routine.input_schema.length > 0 && (
              <span className="px-1.5 py-0.5 rounded bg-zinc-100 dark:bg-zinc-800 text-zinc-500 dark:text-zinc-400">
                {routine.input_schema.length} param
                {routine.input_schema.length === 1 ? '' : 's'}
              </span>
            )}
          </div>
        </div>
      </td>

      {/* Agent & Workspace Mode */}
      <td className="py-3.5 px-4 whitespace-nowrap">
        <div className="flex flex-col gap-0.5">
          {agent ? (
            <span className="inline-flex items-center gap-1.5 font-mono text-xs text-zinc-800 dark:text-zinc-200">
              <RuntimeIcon runtime={agent.runtime} size={13} />
              <span>@{agent.handle}</span>
            </span>
          ) : (
            <span className="font-mono text-xs text-zinc-400">
              {routine.agent_id}
            </span>
          )}
          <span className="text-xs text-zinc-500 dark:text-zinc-400">
            {ROUTINE_WORKSPACE_LABELS[routine.workspace_mode]}
          </span>
        </div>
      </td>

      {/* Schedule Summary */}
      <td className="py-3.5 px-4 max-w-[210px]">
        <div className="flex flex-col gap-0.5 min-w-0">
          <span className="text-xs font-medium text-zinc-700 dark:text-zinc-300 truncate">
            {routine.schedule_summary}
          </span>
          {routine.schedule_cron && (
            <span className="text-xs text-zinc-400 truncate">
              {routine.timezone}
            </span>
          )}
        </div>
      </td>

      {/* Next Run Live Countdown */}
      <td className="py-3.5 px-4 whitespace-nowrap">
        {routine.archived_at ? (
          <span className="text-xs text-zinc-400">Archived</span>
        ) : !routine.enabled ? (
          <span className="text-xs font-medium text-zinc-400">Paused</span>
        ) : routine.next_run_at ? (
          <Tooltip content={new Date(routine.next_run_at).toLocaleString()}>
            <div className="flex flex-col gap-0.5">
              <span className="text-xs font-semibold font-mono text-teal-700 dark:text-teal-300 tabular-nums">
                {formatCountdownTo(routine.next_run_at, nowMs)}
              </span>
              <span className="text-xs text-zinc-400 tabular-nums">
                {new Date(routine.next_run_at).toLocaleTimeString([], {
                  hour: '2-digit',
                  minute: '2-digit',
                })}
              </span>
            </div>
          </Tooltip>
        ) : (
          <span className="text-xs text-zinc-400">On demand</span>
        )}
      </td>

      {/* 7-Run Health Strip & Latest Outcome */}
      <td
        className="py-3.5 px-4 whitespace-nowrap"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex flex-col gap-1.5">
          <div className="flex items-center gap-2">
            <span
              onClick={() => onOpenRoutine(routine.id)}
              className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-md text-xs font-semibold border cursor-pointer ${latestBadge.classes}`}
            >
              <span
                className={`w-1.5 h-1.5 rounded-full ${latestBadge.dotClass}`}
              />
              <span>{latestBadge.label}</span>
            </span>
            {routine.last_run_at && (
              <span className="text-xs font-mono text-zinc-400">
                {formatRelativeTime(routine.last_run_at)}
              </span>
            )}
          </div>

          {routine.recent_runs.length > 0 && (
            <div className="flex items-center gap-1">
              {routine.recent_runs.map((rr) => {
                const cell = getSparkCellMeta(rr)
                return (
                  <Tooltip key={rr.id} content={cell.title}>
                    <button
                      type="button"
                      onClick={() => onOpenRoutine(routine.id, rr.id)}
                      aria-label={cell.title}
                      className={`w-2.5 h-3.5 rounded-[3px] ${cell.bgClass} opacity-85 hover:opacity-100 hover:scale-110 transition cursor-pointer`}
                    />
                  </Tooltip>
                )
              })}
            </div>
          )}
        </div>
      </td>

      {/* Total Spend */}
      <td className="py-3.5 px-4 text-right whitespace-nowrap">
        <div className="flex flex-col items-end gap-0.5">
          <span className="text-xs font-mono font-semibold text-zinc-800 dark:text-zinc-200">
            {formatUsd(routine.total_cost)}
          </span>
          <span className="text-xs text-zinc-400">
            {routine.total_runs} run{routine.total_runs === 1 ? '' : 's'}
          </span>
        </div>
      </td>

      {/* Inline Actions: Run Now + Toggle + Overflow Menu */}
      <td
        className="py-3.5 px-4 text-right whitespace-nowrap"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="inline-flex items-center justify-end gap-2">
          {canModify && !routine.archived_at && (
            <>
              {routine.active_run_id ? (
                <button
                  type="button"
                  onClick={() =>
                    onOpenRoutine(routine.id, routine.active_run_id || undefined)
                  }
                  className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-sky-500/15 text-sky-700 dark:text-sky-300 border border-sky-500/30 text-xs font-semibold cursor-pointer"
                >
                  <Loader2 size={11} className="animate-spin" />
                  <span>Running</span>
                </button>
              ) : (
                <Tooltip
                  content={
                    routine.input_schema.length > 0
                      ? 'Configure inputs & run now'
                      : 'Run now'
                  }
                >
                  <button
                    type="button"
                    disabled={isTriggering}
                    onClick={(e) => onInlineRunNow(e, routine)}
                    aria-label={`Run ${routine.name} now`}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-teal-600/10 hover:bg-teal-600 text-teal-700 dark:text-teal-300 hover:text-white border border-teal-500/30 text-xs font-semibold transition cursor-pointer disabled:opacity-50"
                  >
                    {isTriggering ? (
                      <Loader2 size={11} className="animate-spin" />
                    ) : (
                      <Play size={11} />
                    )}
                    <span>Run</span>
                  </button>
                </Tooltip>
              )}

              {(Boolean(routine.schedule_cron) || !routine.enabled) && (
                <Tooltip
                  content={
                    routine.enabled ? 'Pause schedule' : 'Resume schedule'
                  }
                >
                  <div>
                    <ToggleSwitch
                      size="sm"
                      checked={routine.enabled}
                      disabled={isToggling}
                      onChange={(next) => onToggleEnabled(routine, next)}
                      ariaLabel={
                        routine.enabled
                          ? `Pause schedule for ${routine.name}`
                          : `Resume schedule for ${routine.name}`
                      }
                    />
                  </div>
                </Tooltip>
              )}
            </>
          )}

          {canModify && Boolean(routine.archived_at) && (
            <button
              type="button"
              disabled={isRestoring}
              onClick={() => onRestore(routine)}
              aria-label={`Restore ${routine.name}`}
              className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-zinc-100 hover:bg-teal-600 dark:bg-zinc-800 dark:hover:bg-teal-600 text-zinc-700 dark:text-zinc-300 hover:text-white border border-zinc-200 dark:border-zinc-700 text-xs font-semibold transition cursor-pointer disabled:opacity-50"
            >
              {isRestoring ? (
                <Loader2 size={11} className="animate-spin" />
              ) : (
                <RotateCcw size={11} />
              )}
              <span>Restore</span>
            </button>
          )}

          <ActionMenu items={menuItems} />
        </div>
      </td>
    </tr>
  )
}

