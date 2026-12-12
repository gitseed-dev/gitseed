import React from 'react'
import { Bot, ChevronDown, ChevronRight, HelpCircle } from 'lucide-react'
import { Card } from '@heroui/react'
import {
  ROUTINE_MCP_MODE_LABELS,
  ROUTINE_SEED_START_LABELS,
  ROUTINE_WORKSPACE_LABELS,
} from '../../../utils/routines'
import { MarkdownContent } from '../../common/MarkdownContent'
import { Tooltip } from '../../common/Tooltip'
import type { Routine } from '../../../types'

export interface RoutineConfigCardProps {
  routine: Routine
  expanded: boolean
  onToggleExpanded: () => void
}

const ConfigLabel: React.FC<{ label: string; hint?: string }> = ({
  label,
  hint,
}) => (
  <span className="inline-flex items-center gap-1 text-xs font-medium text-zinc-500 dark:text-zinc-400">
    <span>{label}</span>
    {hint && (
      <Tooltip content={hint}>
        <HelpCircle
          size={11}
          className="text-zinc-400 hover:text-zinc-600 dark:hover:text-zinc-300 cursor-help shrink-0"
        />
      </Tooltip>
    )}
  </span>
)

export const RoutineConfigCard: React.FC<RoutineConfigCardProps> = ({
  routine,
  expanded,
  onToggleExpanded,
}) => {
  return (
    <Card className="p-4 sm:px-5 rounded-2xl border border-zinc-200/80 dark:border-zinc-700/80 bg-white/88 dark:bg-zinc-900/88 backdrop-blur-xl shadow-xs">
      <button
        type="button"
        onClick={onToggleExpanded}
        className="w-full flex items-center justify-between text-sm font-semibold text-zinc-800 dark:text-zinc-200 cursor-pointer py-0.5"
      >
        <span className="inline-flex items-center gap-2">
          <Bot size={15} className="text-teal-500" />
          <span>Routine Instructions &amp; Configuration</span>
        </span>
        {expanded ? (
          <ChevronDown size={15} className="text-zinc-400" />
        ) : (
          <ChevronRight size={15} className="text-zinc-400" />
        )}
      </button>

      {expanded && (
        <div className="mt-3.5 pt-3.5 border-t border-zinc-200/70 dark:border-zinc-800 flex flex-col gap-4">
          <div className="p-4 rounded-xl bg-zinc-50 dark:bg-zinc-900/70 border border-zinc-200 dark:border-zinc-800 text-sm text-zinc-800 dark:text-zinc-200">
            <MarkdownContent content={routine.prompt} />
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-x-6 gap-y-3 text-sm">
            <div>
              <ConfigLabel
                label="Repository Access"
                hint="Whether the routine clones the repository read-only, opens branches/PRs in a clean finalize phase, or runs without a repo."
              />
              <div className="font-medium text-zinc-800 dark:text-zinc-200">
                {ROUTINE_WORKSPACE_LABELS[routine.workspace_mode]}
                {routine.ref ? (
                  <span className="font-mono text-xs text-zinc-500 dark:text-zinc-400">
                    {' '}
                    ({routine.ref})
                  </span>
                ) : null}
              </div>
            </div>

            <div>
              <ConfigLabel
                label="GitSeed MCP Access"
                hint="Controls whether the agent receives an ephemeral project-scoped MCP token to inspect seeds/runs or post triage comments. 'Agent Default' inherits the agent's own MCP setting."
              />
              <div className="font-medium text-zinc-800 dark:text-zinc-200">
                {ROUTINE_MCP_MODE_LABELS[routine.gitseed_mcp_mode]}
              </div>
            </div>

            <div>
              <ConfigLabel
                label="Seed Creation Mode"
                hint="Whether follow-up seeds created by the routine wait for human review ('Staged') or start stage 1 automatically."
              />
              <div className="font-medium text-zinc-800 dark:text-zinc-200">
                {routine.max_seeds_per_run > 0
                  ? `${ROUTINE_SEED_START_LABELS[routine.seed_start_mode]} (max ${routine.max_seeds_per_run}/run)`
                  : 'Disabled (0/run)'}
              </div>
            </div>

            <div>
              <ConfigLabel label="Timeout & Retries" />
              <div className="font-medium text-zinc-800 dark:text-zinc-200">
                {routine.timeout_minutes} min · {routine.max_attempts} attempt
                {routine.max_attempts === 1 ? '' : 's'}
              </div>
            </div>

            <div>
              <ConfigLabel
                label="Auto-Pause Circuit Breaker"
                hint="Automatically pauses the recurring schedule after consecutive failed runs so repeated errors do not consume budget."
              />
              <div className="font-medium text-zinc-800 dark:text-zinc-200">
                {routine.auto_pause_after_failures > 0
                  ? `After ${routine.auto_pause_after_failures} failures`
                  : 'Disabled'}
              </div>
            </div>

            <div>
              <ConfigLabel
                label="Overlap Policy"
                hint="How GitSeed handles a scheduled trigger when a previous run of this routine is still running."
              />
              <div className="font-medium text-zinc-800 dark:text-zinc-200 capitalize">
                {routine.overlap_policy.replace('_', ' ')}
              </div>
            </div>

            <div>
              <ConfigLabel
                label="Previous Run Artifacts"
                hint="When enabled, artifacts saved by the last passing run are mounted read-only at /workspace/.gitseed/previous_artifacts/ for trend and delta comparison."
              />
              <div className="font-medium text-zinc-800 dark:text-zinc-200">
                {routine.include_previous_artifacts !== false
                  ? 'Mounted read-only'
                  : 'Disabled'}
              </div>
            </div>

            {routine.workspace_mode !== 'no_repo' && (
              <div>
                <ConfigLabel
                  label="Idle-Repo Optimization"
                  hint="Skips scheduled runs at $0.00 when the repository branch HEAD SHA has not changed since the last passing run."
                />
                <div className="font-medium text-zinc-800 dark:text-zinc-200">
                  {routine.skip_if_repo_unchanged
                    ? 'Skip when HEAD unchanged'
                    : 'Always run'}
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </Card>
  )
}
