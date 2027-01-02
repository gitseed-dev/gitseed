import React, { useEffect, useMemo, useRef, useState } from 'react'
import {
  Bell,
  Check,
  ChevronDown,
  FileText,
  MessageSquare,
  ShieldCheck,
  Sprout,
} from 'lucide-react'
import { AGENT_RUNTIME_DEFINITIONS } from '../../../utils/agents'
import { AgentProviderIcon } from '../../common/ProviderIcon'
import type {
  Agent,
  Backend,
  RoutineGitSeedMCPMode,
  RoutineSeedStartMode,
} from '../../../types'

function getShortRuntimeLabel(runtime: string): string {
  const found = AGENT_RUNTIME_DEFINITIONS.find((d) => d.id === runtime)
  return found?.shortLabel || runtime
}

export interface RoutineAgentPickerProps {
  agentId: string
  onSelectAgent: (agentId: string) => void
  enabledAgents: Agent[]
  fallbackAssignedAgent: Agent | null
  hasUnavailableAgentId: boolean
  unavailableAgentId?: string | null
  backends: Backend[]
}

export const RoutineAgentPicker: React.FC<RoutineAgentPickerProps> = ({
  agentId,
  onSelectAgent,
  enabledAgents,
  fallbackAssignedAgent,
  hasUnavailableAgentId,
  unavailableAgentId,
  backends,
}) => {
  const [open, setOpen] = useState(false)
  const containerRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    const onPointerDown = (e: MouseEvent) => {
      if (
        containerRef.current &&
        !containerRef.current.contains(e.target as Node)
      ) {
        setOpen(false)
      }
    }
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false)
    }
    document.addEventListener('mousedown', onPointerDown)
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('mousedown', onPointerDown)
      document.removeEventListener('keydown', onKeyDown)
    }
  }, [open])

  const allChoices = useMemo(() => {
    const list: Array<{ agent: Agent; statusTag?: string }> = []
    if (fallbackAssignedAgent) {
      list.push({
        agent: fallbackAssignedAgent,
        statusTag: fallbackAssignedAgent.archived_at ? 'Archived' : 'Paused',
      })
    }
    for (const a of enabledAgents) {
      list.push({ agent: a })
    }
    return list
  }, [enabledAgents, fallbackAssignedAgent])

  const currentChoice = allChoices.find((c) => c.agent.id === agentId) || null

  return (
    <div ref={containerRef} className="relative">
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        aria-haspopup="listbox"
        aria-expanded={open}
        className="w-full h-10 px-3 text-sm rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 focus:outline-none focus:ring-2 focus:ring-teal-500/25 focus:border-teal-500 flex items-center justify-between gap-2 cursor-pointer"
      >
        <span className="flex items-center gap-2 min-w-0 truncate">
          {currentChoice ? (
            <>
              <AgentProviderIcon
                agent={currentChoice.agent}
                backends={backends}
                size={15}
              />
              <span className="font-mono text-sm font-semibold text-zinc-900 dark:text-zinc-100 truncate">
                @{currentChoice.agent.handle}
              </span>
              <span className="text-zinc-400 dark:text-zinc-500 shrink-0">·</span>
              <span className="text-sm text-zinc-600 dark:text-zinc-300 truncate">
                {getShortRuntimeLabel(currentChoice.agent.runtime)}
              </span>
              {currentChoice.statusTag && (
                <span className="px-1.5 py-0.5 rounded bg-amber-500/15 text-amber-700 dark:text-amber-300 text-xs font-semibold shrink-0">
                  {currentChoice.statusTag}
                </span>
              )}
            </>
          ) : hasUnavailableAgentId && unavailableAgentId ? (
            <span className="font-mono text-sm text-amber-600 dark:text-amber-400 truncate">
              {unavailableAgentId} [Unavailable]
            </span>
          ) : (
            <span className="text-zinc-400 text-sm">Select an agent…</span>
          )}
        </span>
        <ChevronDown
          size={14}
          className={`text-zinc-400 shrink-0 transition-transform ${
            open ? 'rotate-180' : ''
          }`}
        />
      </button>

      {open && (
        <div
          role="listbox"
          className="absolute z-50 left-0 right-0 mt-1.5 max-h-64 overflow-y-auto rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700/80 shadow-xl py-1"
        >
          {allChoices.map(({ agent, statusTag }) => {
            const isSelected = agent.id === agentId
            return (
              <button
                key={agent.id}
                type="button"
                role="option"
                aria-selected={isSelected}
                onClick={() => {
                  onSelectAgent(agent.id)
                  setOpen(false)
                }}
                className={`w-full px-3 py-2 text-left flex items-start justify-between gap-2 transition cursor-pointer ${
                  isSelected
                    ? 'bg-teal-500/10'
                    : 'hover:bg-zinc-100 dark:hover:bg-zinc-800/70'
                }`}
              >
                <div className="flex items-start gap-2.5 min-w-0">
                  <div className="mt-0.5 shrink-0">
                    <AgentProviderIcon
                      agent={agent}
                      backends={backends}
                      size={15}
                    />
                  </div>
                  <div className="flex flex-col min-w-0">
                    <div className="flex items-center gap-1.5 min-w-0">
                      <span className="font-mono text-sm font-semibold text-zinc-900 dark:text-zinc-100 truncate">
                        @{agent.handle}
                      </span>
                      <span className="text-zinc-400 dark:text-zinc-500">·</span>
                      <span className="text-sm font-medium text-zinc-700 dark:text-zinc-300 truncate">
                        {getShortRuntimeLabel(agent.runtime)}
                      </span>
                      {statusTag && (
                        <span className="px-1.5 py-0.5 rounded bg-amber-500/15 text-amber-700 dark:text-amber-300 text-xs font-semibold">
                          {statusTag}
                        </span>
                      )}
                    </div>
                    <span className="text-xs text-zinc-500 dark:text-zinc-400 truncate">
                      {agent.model || 'default'} · {agent.name}
                    </span>
                  </div>
                </div>
                {isSelected && (
                  <Check
                    size={14}
                    className="text-teal-600 dark:text-teal-400 shrink-0 mt-0.5"
                  />
                )}
              </button>
            )
          })}
        </div>
      )}
    </div>
  )
}

export interface RoutineCapabilitiesSectionProps {
  gitseedMcpMode: RoutineGitSeedMCPMode
  onChangeGitseedMcpMode: (mode: RoutineGitSeedMCPMode) => void
  agentHasGitSeedWriteMcp: boolean
  seedStartMode: RoutineSeedStartMode
  onChangeSeedStartMode: (mode: RoutineSeedStartMode) => void
  maxSeedsPerRun: number
  onChangeMaxSeedsPerRun: (val: number) => void
  externalToolBackends: Backend[]
  additionalTools: string[]
  onToggleAdditionalTool: (toolId: string) => void
  onClearAdditionalTools: () => void
  onNavigateToBackends: () => void
}

export const RoutineCapabilitiesSection: React.FC<
  RoutineCapabilitiesSectionProps
> = ({
  gitseedMcpMode,
  onChangeGitseedMcpMode,
  agentHasGitSeedWriteMcp,
  seedStartMode,
  onChangeSeedStartMode,
  maxSeedsPerRun,
  onChangeMaxSeedsPerRun,
  externalToolBackends,
  additionalTools,
  onToggleAdditionalTool,
  onClearAdditionalTools,
  onNavigateToBackends,
}) => {
  const [expanded, setExpanded] = useState(false)
  const effectiveWriteMcp =
    gitseedMcpMode === 'triage_write' ||
    (gitseedMcpMode === 'inherit' && agentHasGitSeedWriteMcp)

  const canCommentSeeds = effectiveWriteMcp
  const canOpenSeeds = effectiveWriteMcp && maxSeedsPerRun > 0
  const notifyEnabled = additionalTools.length > 0

  const summaryParts = [
    'Report & artifacts',
    canCommentSeeds ? 'Comment on seeds' : null,
    canOpenSeeds ? `Open up to ${maxSeedsPerRun} seed${maxSeedsPerRun === 1 ? '' : 's'}` : null,
    notifyEnabled
      ? `${additionalTools.length} notification tool${additionalTools.length === 1 ? '' : 's'}`
      : null,
  ].filter(Boolean) as string[]

  const handleToggleCommentSeeds = (checked: boolean) => {
    if (checked) {
      onChangeGitseedMcpMode('triage_write')
    } else {
      onChangeGitseedMcpMode('read_only')
      if (maxSeedsPerRun > 0) {
        onChangeMaxSeedsPerRun(0)
      }
    }
  }

  const handleToggleOpenSeeds = (checked: boolean) => {
    if (checked) {
      onChangeGitseedMcpMode('triage_write')
      if (maxSeedsPerRun <= 0) {
        onChangeMaxSeedsPerRun(3)
      }
    } else {
      onChangeMaxSeedsPerRun(0)
    }
  }

  return (
    <div className="rounded-xl border border-zinc-200 dark:border-zinc-700/80 overflow-hidden">
      <button
        type="button"
        onClick={() => setExpanded((v) => !v)}
        aria-expanded={expanded}
        className="w-full px-3.5 py-2.5 bg-zinc-50/60 dark:bg-zinc-800/30 hover:bg-zinc-100/70 dark:hover:bg-zinc-800/50 flex items-center justify-between gap-2 text-xs font-semibold text-zinc-700 dark:text-zinc-300 transition cursor-pointer"
      >
        <span className="inline-flex items-center gap-2 flex-wrap text-left">
          <ShieldCheck size={13} className="text-teal-500 shrink-0" />
          <span>Permissions &amp; outputs</span>
          <span className="font-normal text-zinc-500 dark:text-zinc-400">
            {summaryParts.join(' · ')}
          </span>
        </span>
        <ChevronDown
          size={15}
          className={`text-zinc-400 shrink-0 transition-transform ${
            expanded ? 'rotate-180' : ''
          }`}
        />
      </button>

      {expanded && (
      <div className="p-3.5 border-t border-zinc-200 dark:border-zinc-700/80 bg-zinc-50/40 dark:bg-zinc-900/30 grid grid-cols-1 sm:grid-cols-2 gap-2">
        {/* 1. Always-on report & artifacts */}
        <div className="px-3 py-2.5 rounded-lg bg-white/80 dark:bg-zinc-900/50 border border-zinc-200/80 dark:border-zinc-700/60 flex items-start gap-2.5">
          <span className="mt-0.5 w-4 h-4 rounded bg-teal-500/15 text-teal-600 dark:text-teal-400 flex items-center justify-center shrink-0">
            <Check size={11} />
          </span>
          <div className="flex flex-col gap-0.5 min-w-0">
            <span className="text-sm font-medium text-zinc-900 dark:text-zinc-100 inline-flex items-center gap-1.5">
              <FileText size={13} className="text-teal-500 shrink-0" />
              <span>Write a report &amp; attach artifacts</span>
            </span>
            <span className="text-xs text-zinc-500 dark:text-zinc-400 leading-snug">
              Saved to Run History with signed receipt
            </span>
          </div>
        </div>

        {/* 2. Comment on seeds */}
        <label className="px-3 py-2.5 rounded-lg bg-white/80 dark:bg-zinc-900/50 border border-zinc-200/80 dark:border-zinc-700/60 flex items-start gap-2.5 cursor-pointer hover:border-teal-500/40 transition">
          <input
            type="checkbox"
            checked={canCommentSeeds}
            onChange={(e) => handleToggleCommentSeeds(e.target.checked)}
            className="mt-0.5 rounded border-zinc-300 dark:border-zinc-600 text-teal-600 focus:ring-teal-500 cursor-pointer"
          />
          <div className="flex flex-col gap-0.5 min-w-0">
            <span className="text-sm font-medium text-zinc-900 dark:text-zinc-100 inline-flex items-center gap-1.5">
              <MessageSquare size={13} className="text-sky-500 shrink-0" />
              <span>Comment on seeds</span>
            </span>
            <span className="text-xs text-zinc-500 dark:text-zinc-400 leading-snug">
              Post diagnostics or status updates via GitSeed MCP
            </span>
          </div>
        </label>

        {/* 3. Open new seeds for findings */}
        <div className="px-3 py-2.5 rounded-lg bg-white/80 dark:bg-zinc-900/50 border border-zinc-200/80 dark:border-zinc-700/60 flex flex-col gap-1.5">
          <label className="flex items-start gap-2.5 cursor-pointer">
            <input
              type="checkbox"
              checked={canOpenSeeds}
              onChange={(e) => handleToggleOpenSeeds(e.target.checked)}
              className="mt-0.5 rounded border-zinc-300 dark:border-zinc-600 text-teal-600 focus:ring-teal-500 cursor-pointer"
            />
            <div className="flex flex-col gap-0.5 min-w-0">
              <span className="text-sm font-medium text-zinc-900 dark:text-zinc-100 inline-flex items-center gap-1.5">
                <Sprout size={13} className="text-emerald-500 shrink-0" />
                <span>Open new seeds for findings</span>
              </span>
              <span className="text-xs text-zinc-500 dark:text-zinc-400 leading-snug">
                {canOpenSeeds
                  ? 'Creates bounded follow-up seeds when issues are found'
                  : 'Drafts stay in report until you promote them'}
              </span>
            </div>
          </label>
          {canOpenSeeds && (
            <div className="pl-6 flex items-center gap-1.5 flex-wrap pt-0.5">
              <select
                value={seedStartMode}
                onChange={(e) =>
                  onChangeSeedStartMode(e.target.value as RoutineSeedStartMode)
                }
                aria-label="New seed mode"
                className="h-8 px-2.5 rounded-lg bg-zinc-50 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700 text-xs text-zinc-800 dark:text-zinc-200 cursor-pointer"
              >
                <option value="staged">Stage for review</option>
                <option value="auto_start">Auto-start pipeline</option>
                <option value="inherit_project">Project default</option>
              </select>
              <span className="text-xs text-zinc-500 dark:text-zinc-400">
                max
              </span>
              <input
                type="number"
                min={1}
                max={20}
                value={maxSeedsPerRun}
                onChange={(e) =>
                  onChangeMaxSeedsPerRun(
                    Math.max(1, Math.min(20, Number(e.target.value) || 1))
                  )
                }
                aria-label="Max seeds per run"
                className="w-14 h-8 px-1.5 rounded-lg bg-zinc-50 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700 text-xs tabular-nums text-center text-zinc-800 dark:text-zinc-200"
              />
            </div>
          )}
        </div>

        {/* 4. Notify by Slack or email (external MCP tools) */}
        <div className="px-3 py-2.5 rounded-lg bg-white/80 dark:bg-zinc-900/50 border border-zinc-200/80 dark:border-zinc-700/60 flex flex-col gap-1.5">
          <div className="flex items-start gap-2.5">
            {externalToolBackends.length > 0 ? (
              <input
                type="checkbox"
                checked={notifyEnabled}
                onChange={(e) => {
                  if (e.target.checked) {
                    onToggleAdditionalTool(externalToolBackends[0].id)
                  } else {
                    onClearAdditionalTools()
                  }
                }}
                aria-label="Notify via connected tool backend"
                className="mt-0.5 rounded border-zinc-300 dark:border-zinc-600 text-teal-600 focus:ring-teal-500 cursor-pointer"
              />
            ) : (
              <span className="mt-0.5 w-4 h-4 rounded border border-dashed border-zinc-300 dark:border-zinc-600 shrink-0" />
            )}
            <div className="flex flex-col gap-0.5 min-w-0">
              <span className="text-sm font-medium text-zinc-900 dark:text-zinc-100 inline-flex items-center gap-1.5">
                <Bell size={13} className="text-amber-500 shrink-0" />
                <span>Notify by Slack, email, or webhook</span>
              </span>
              {externalToolBackends.length > 0 ? (
                <div className="flex items-center gap-1.5 flex-wrap mt-1">
                  {externalToolBackends.map((b) => {
                    const selected = additionalTools.includes(b.id)
                    return (
                      <button
                        key={b.id}
                        type="button"
                        onClick={() => onToggleAdditionalTool(b.id)}
                        className={`px-2 py-0.5 rounded text-xs font-medium border transition cursor-pointer ${
                          selected
                            ? 'border-teal-500 bg-teal-500/10 text-teal-700 dark:text-teal-300'
                            : 'border-zinc-200 dark:border-zinc-700 text-zinc-600 dark:text-zinc-400'
                        }`}
                      >
                        {b.name}
                      </button>
                    )
                  })}
                </div>
              ) : (
                <span className="text-xs text-zinc-500 dark:text-zinc-400 leading-snug">
                  No Slack/email MCP connected ·{' '}
                  <button
                    type="button"
                    onClick={onNavigateToBackends}
                    className="font-semibold text-teal-600 dark:text-teal-400 hover:underline cursor-pointer"
                  >
                    Connect in Backends
                  </button>
                </span>
              )}
            </div>
          </div>
        </div>
      </div>
      )}
    </div>
  )
}

