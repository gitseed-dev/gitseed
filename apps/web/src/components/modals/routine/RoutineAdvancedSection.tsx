import React from 'react'
import {
  ArrowRight,
  BookOpen,
  Check,
  ChevronDown,
  Plus,
  SlidersHorizontal,
  Trash2,
} from 'lucide-react'
import { parseRoutineBooleanInput } from '../../../utils/routines'
import { ToggleSwitch } from '../../common/ToggleSwitch'
import type {
  Agent,
  RoutineGitSeedMCPMode,
  RoutineInputType,
  RoutineOverlapPolicy,
  RoutineSeedStartMode,
  RoutineWorkspaceMode,
  Skill,
} from '../../../types'
import type { EditableRoutineInputParam } from './routinePresets'

export interface RoutineAdvancedSectionProps {
  advancedOpen: boolean
  onToggleAdvancedOpen: () => void
  limitsSummary: string
  advancedBadges: string[]
  costCapInputRef?: React.RefObject<HTMLInputElement | null>
  projectId: string
  workspaceMode: RoutineWorkspaceMode
  description: string
  onChangeDescription: (val: string) => void
  refBranch: string
  onChangeRefBranch: (val: string) => void
  gitseedMcpMode: RoutineGitSeedMCPMode
  onChangeGitseedMcpMode: (mode: RoutineGitSeedMCPMode) => void
  agentHasGitSeedMcp: boolean
  showSeedStartControl: boolean
  seedStartMode: RoutineSeedStartMode
  onChangeSeedStartMode: (mode: RoutineSeedStartMode) => void
  maxSeedsPerRun: number
  onChangeMaxSeedsPerRun: (val: number) => void
  skipUnchanged: boolean
  onChangeSkipUnchanged: (next: boolean) => void
  includePreviousArtifacts?: boolean
  onChangeIncludePreviousArtifacts?: (next: boolean) => void
  overlapPolicy: RoutineOverlapPolicy
  onChangeOverlapPolicy: (policy: RoutineOverlapPolicy) => void
  timeoutMinutesInput: string
  onChangeTimeoutMinutesInput: (val: string) => void
  onBlurTimeoutMinutesInput: () => void
  maxCostPerRun: string
  onChangeMaxCostPerRun: (val: string) => void
  autoPauseFailures: number
  onChangeAutoPauseFailures: (val: number) => void
  inputSchema: EditableRoutineInputParam[]
  onAddInputParam: () => void
  onUpdateInputParam: (
    uid: string,
    patch: Partial<EditableRoutineInputParam>
  ) => void
  onRemoveInputParam: (uid: string) => void
  onInsertPromptToken: (token: string) => void
  availableSkills: Skill[]
  selectedAgentObj: Agent | null
  additionalSkills: string[]
  onToggleAdditionalSkill: (skillId: string) => void
  onNavigateToSkills: () => void
}

export const RoutineAdvancedSection: React.FC<RoutineAdvancedSectionProps> = ({
  advancedOpen,
  onToggleAdvancedOpen,
  limitsSummary,
  advancedBadges,
  costCapInputRef,
  projectId,
  workspaceMode,
  description,
  onChangeDescription,
  refBranch,
  onChangeRefBranch,
  gitseedMcpMode,
  onChangeGitseedMcpMode,
  agentHasGitSeedMcp,
  showSeedStartControl,
  seedStartMode,
  onChangeSeedStartMode,
  maxSeedsPerRun,
  onChangeMaxSeedsPerRun,
  skipUnchanged,
  onChangeSkipUnchanged,
  includePreviousArtifacts = true,
  onChangeIncludePreviousArtifacts,
  overlapPolicy,
  onChangeOverlapPolicy,
  timeoutMinutesInput,
  onChangeTimeoutMinutesInput,
  onBlurTimeoutMinutesInput,
  maxCostPerRun,
  onChangeMaxCostPerRun,
  autoPauseFailures,
  onChangeAutoPauseFailures,
  inputSchema,
  onAddInputParam,
  onUpdateInputParam,
  onRemoveInputParam,
  onInsertPromptToken,
  availableSkills,
  selectedAgentObj,
  additionalSkills,
  onToggleAdditionalSkill,
  onNavigateToSkills,
}) => {
  const hasRepoScope = projectId !== '__org__' && workspaceMode !== 'no_repo'

  return (
    <div className="rounded-xl border border-zinc-200 dark:border-zinc-700/80 overflow-hidden">
      <button
        type="button"
        onClick={onToggleAdvancedOpen}
        className="w-full px-3.5 py-2.5 bg-zinc-50/60 dark:bg-zinc-800/30 hover:bg-zinc-100/70 dark:hover:bg-zinc-800/50 flex items-center justify-between gap-2 text-xs font-semibold text-zinc-700 dark:text-zinc-300 transition cursor-pointer"
      >
        <span className="inline-flex items-center gap-2 flex-wrap text-left">
          <SlidersHorizontal size={13} className="text-zinc-400 shrink-0" />
          <span>Advanced options</span>
          <span className="font-normal text-zinc-500 dark:text-zinc-400">
            {limitsSummary}
          </span>
          {advancedBadges.map((b) => (
            <span
              key={b}
              className="px-1.5 py-0.5 rounded bg-teal-500/10 text-teal-700 dark:text-teal-300 font-medium"
            >
              {b}
            </span>
          ))}
        </span>
        <ChevronDown
          size={15}
          className={`text-zinc-400 shrink-0 transition-transform ${
            advancedOpen ? 'rotate-180' : ''
          }`}
        />
      </button>

      {advancedOpen && (
        <div className="p-4 flex flex-col gap-4 border-t border-zinc-200 dark:border-zinc-700/80 bg-white dark:bg-zinc-900/50">
          {/* Description & Optional Ref Override */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div className={hasRepoScope ? '' : 'sm:col-span-2'}>
              <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1.5">
                Description
              </label>
              <input
                type="text"
                value={description}
                onChange={(e) => onChangeDescription(e.target.value)}
                placeholder="Optional subtitle shown in the Routines list..."
                className="w-full h-9 px-3 rounded-xl bg-zinc-50 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700 text-sm text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:border-teal-500"
              />
            </div>

            {hasRepoScope && (
              <div>
                <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1.5">
                  Branch / Ref Override
                </label>
                <input
                  type="text"
                  value={refBranch}
                  onChange={(e) => onChangeRefBranch(e.target.value)}
                  placeholder="Default repository branch"
                  className="w-full h-9 px-3 rounded-xl bg-zinc-50 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700 text-sm font-mono text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:border-teal-500"
                />
              </div>
            )}
          </div>

          {/* GitSeed MCP & Seed Creation */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1.5">
                GitSeed Control Plane MCP
              </label>
              <select
                value={gitseedMcpMode}
                onChange={(e) =>
                  onChangeGitseedMcpMode(e.target.value as RoutineGitSeedMCPMode)
                }
                className="w-full h-9 px-3 rounded-xl bg-zinc-50 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700 text-sm text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 cursor-pointer"
              >
                <option value="inherit">
                  Inherit from Agent ({agentHasGitSeedMcp ? 'Enabled' : 'Off'})
                </option>
                <option value="off">Off (Repo / External MCP only)</option>
                <option value="read_only">
                  Read-Only (Inspect Seeds, Runs & Activity)
                </option>
                <option value="triage_write">
                  Triage & Seed Actions (Comment, Close & Plant Seeds)
                </option>
              </select>
            </div>

            {showSeedStartControl && (
              <div className="grid grid-cols-3 gap-2">
                <div className="col-span-2">
                  <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1.5">
                    Planted Seed Mode
                  </label>
                  <select
                    value={seedStartMode}
                    onChange={(e) =>
                      onChangeSeedStartMode(
                        e.target.value as RoutineSeedStartMode
                      )
                    }
                    className="w-full h-9 px-2.5 rounded-xl bg-zinc-50 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700 text-sm text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 cursor-pointer"
                  >
                    <option value="staged">Stage for review</option>
                    <option value="auto_start">Auto-start</option>
                    <option value="inherit_project">Project default</option>
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1.5">
                    Max Seeds
                  </label>
                  <input
                    type="number"
                    min={0}
                    max={20}
                    value={maxSeedsPerRun}
                    onChange={(e) =>
                      onChangeMaxSeedsPerRun(
                        Math.max(0, Math.min(20, Number(e.target.value) || 0))
                      )
                    }
                    className="w-full h-9 px-2.5 rounded-xl bg-zinc-50 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700 text-sm tabular-nums text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500"
                  />
                </div>
              </div>
            )}
          </div>

          {/* Idle-Repo Skip Toggle */}
          {hasRepoScope && (
            <div className="flex items-center justify-between gap-3 py-1">
              <div>
                <div className="text-xs font-medium text-zinc-800 dark:text-zinc-200">
                  Skip scheduled run when repository is unchanged
                </div>
                <p className="text-xs text-zinc-500 dark:text-zinc-400">
                  Skips at $0.00 when branch HEAD matches the last green run.
                </p>
              </div>
              <ToggleSwitch
                size="sm"
                checked={skipUnchanged}
                onChange={onChangeSkipUnchanged}
                ariaLabel="Skip if repository unchanged"
              />
            </div>
          )}

          {/* Previous Run Artifacts Continuity Toggle */}
          {onChangeIncludePreviousArtifacts && (
            <div className="flex items-center justify-between gap-3 py-1">
              <div>
                <div className="text-xs font-medium text-zinc-800 dark:text-zinc-200">
                  Mount previous run artifacts for longitudinal continuity
                </div>
                <p className="text-xs text-zinc-500 dark:text-zinc-400">
                  Hydrates the last passing run&apos;s artifacts read-only at{' '}
                  <code className="font-mono">/workspace/.gitseed/previous_artifacts/</code>.
                </p>
              </div>
              <ToggleSwitch
                size="sm"
                checked={includePreviousArtifacts}
                onChange={onChangeIncludePreviousArtifacts}
                ariaLabel="Mount previous run artifacts"
              />
            </div>
          )}

          {/* Guardrails */}
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
            <div>
              <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1">
                Overlap Policy
              </label>
              <select
                value={overlapPolicy}
                onChange={(e) =>
                  onChangeOverlapPolicy(e.target.value as RoutineOverlapPolicy)
                }
                className="w-full h-9 px-2.5 rounded-xl bg-zinc-50 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700 text-sm text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 cursor-pointer"
              >
                <option value="skip">Skip if running</option>
                <option value="queue_one">Queue at most 1</option>
                <option value="cancel_previous">Cancel previous</option>
              </select>
            </div>

            <div>
              <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1">
                Timeout (min)
              </label>
              <input
                type="number"
                min={1}
                max={720}
                value={timeoutMinutesInput}
                onChange={(e) => onChangeTimeoutMinutesInput(e.target.value)}
                onBlur={onBlurTimeoutMinutesInput}
                className="w-full h-9 px-2.5 rounded-xl bg-zinc-50 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700 text-sm tabular-nums text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500"
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1">
                Max Cost / Run ($)
              </label>
              <input
                ref={costCapInputRef}
                type="number"
                step="0.01"
                min="0.01"
                value={maxCostPerRun}
                onChange={(e) => onChangeMaxCostPerRun(e.target.value)}
                placeholder="No cap"
                className="w-full h-9 px-2.5 rounded-xl bg-zinc-50 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700 text-sm tabular-nums text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500"
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-zinc-500 dark:text-zinc-400 mb-1">
                Auto-Pause Failures
              </label>
              <input
                type="number"
                min={0}
                max={50}
                value={autoPauseFailures}
                onChange={(e) =>
                  onChangeAutoPauseFailures(
                    Math.max(0, Number(e.target.value) || 0)
                  )
                }
                className="w-full h-9 px-2.5 rounded-xl bg-zinc-50 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700 text-sm tabular-nums text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500"
              />
            </div>
          </div>

          {/* Input Parameters & Prompt Variables */}
          <div className="pt-2 border-t border-zinc-200/70 dark:border-zinc-800 flex flex-col gap-2">
            <div className="flex items-center justify-between gap-2 flex-wrap">
              <div className="flex items-center gap-1.5 flex-wrap">
                <span className="text-xs font-medium text-zinc-600 dark:text-zinc-300">
                  Input Parameters & Variables
                </span>
                {[
                  '{{date}}',
                  '{{last_successful_run_at}}',
                  '{{project.slug}}',
                ].map((tok) => (
                  <button
                    key={tok}
                    type="button"
                    onClick={() => onInsertPromptToken(tok)}
                    className="px-1.5 py-0.5 rounded bg-zinc-100 dark:bg-zinc-800 hover:bg-teal-500/10 text-xs font-mono text-zinc-500 dark:text-zinc-400 border border-zinc-200 dark:border-zinc-700 cursor-pointer transition"
                  >
                    +{tok}
                  </button>
                ))}
              </div>
              <button
                type="button"
                onClick={onAddInputParam}
                className="inline-flex items-center gap-1 text-xs font-semibold text-teal-600 dark:text-teal-400 hover:underline cursor-pointer"
              >
                <Plus size={12} />
                <span>Add Parameter</span>
              </button>
            </div>

            {inputSchema.map((param) => {
              const selectOpts = param.optionsText
                .split(',')
                .map((s) => s.trim())
                .filter(Boolean)

              return (
                <div
                  key={param._uid}
                  className="flex flex-col gap-2 p-2.5 rounded-xl bg-zinc-50 dark:bg-zinc-800/50 border border-zinc-200 dark:border-zinc-700/80"
                >
                  <div className="grid grid-cols-1 sm:grid-cols-12 gap-2 items-center">
                    <input
                      type="text"
                      value={param.key}
                      onChange={(e) =>
                        onUpdateInputParam(param._uid, {
                          key: e.target.value.replace(/[^a-zA-Z0-9_]/g, ''),
                        })
                      }
                      placeholder="key"
                      className="sm:col-span-3 h-8 px-2.5 rounded-lg bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700 text-xs font-mono text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500"
                    />
                    <input
                      type="text"
                      value={param.label}
                      onChange={(e) =>
                        onUpdateInputParam(param._uid, { label: e.target.value })
                      }
                      placeholder="Display label"
                      className="sm:col-span-3 h-8 px-2.5 rounded-lg bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700 text-xs text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500"
                    />
                    <select
                      value={param.type}
                      onChange={(e) => {
                        const nextType = e.target.value as RoutineInputType
                        const nextOptsText =
                          nextType === 'select' && !param.optionsText.trim()
                            ? 'option_1, option_2'
                            : param.optionsText
                        const parsedOpts = nextOptsText
                          .split(',')
                          .map((s) => s.trim())
                          .filter(Boolean)
                        onUpdateInputParam(param._uid, {
                          type: nextType,
                          optionsText: nextOptsText,
                          options: nextType === 'select' ? parsedOpts : undefined,
                          default:
                            nextType === 'boolean'
                              ? parseRoutineBooleanInput(param.default)
                              : nextType === 'number'
                                ? ''
                                : nextType === 'select'
                                  ? parsedOpts[0] || ''
                                  : String(param.default ?? ''),
                        })
                      }}
                      className="sm:col-span-2 h-8 px-2 rounded-lg bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700 text-xs text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 cursor-pointer"
                    >
                      <option value="text">Text</option>
                      <option value="number">Number</option>
                      <option value="boolean">Boolean</option>
                      <option value="select">Select</option>
                    </select>

                    {param.type === 'boolean' ? (
                      <select
                        value={
                          parseRoutineBooleanInput(param.default)
                            ? 'true'
                            : 'false'
                        }
                        onChange={(e) =>
                          onUpdateInputParam(param._uid, {
                            default: e.target.value === 'true',
                          })
                        }
                        className="sm:col-span-2 h-8 px-2 rounded-lg bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700 text-xs text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 cursor-pointer"
                      >
                        <option value="false">Default: false</option>
                        <option value="true">Default: true</option>
                      </select>
                    ) : param.type === 'select' && selectOpts.length > 0 ? (
                      <select
                        value={String(param.default ?? selectOpts[0] ?? '')}
                        onChange={(e) =>
                          onUpdateInputParam(param._uid, {
                            default: e.target.value,
                          })
                        }
                        className="sm:col-span-2 h-8 px-2 rounded-lg bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700 text-xs text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 cursor-pointer"
                      >
                        {selectOpts.map((opt) => (
                          <option key={opt} value={opt}>
                            {opt}
                          </option>
                        ))}
                      </select>
                    ) : (
                      <input
                        type={param.type === 'number' ? 'number' : 'text'}
                        step={param.type === 'number' ? 'any' : undefined}
                        value={String(param.default ?? '')}
                        onChange={(e) =>
                          onUpdateInputParam(param._uid, {
                            default: e.target.value,
                          })
                        }
                        placeholder="Default"
                        className="sm:col-span-2 h-8 px-2.5 rounded-lg bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700 text-xs text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500"
                      />
                    )}

                    <div className="sm:col-span-2 flex items-center justify-end gap-1.5">
                      <button
                        type="button"
                        onClick={() =>
                          onUpdateInputParam(param._uid, {
                            required: !param.required,
                          })
                        }
                        aria-pressed={Boolean(param.required)}
                        title="Toggle required parameter"
                        className={`h-8 px-2 rounded-lg border text-[11px] font-semibold transition cursor-pointer ${
                          param.required
                            ? 'border-teal-500/50 bg-teal-500/12 text-teal-700 dark:text-teal-300'
                            : 'border-zinc-200 dark:border-zinc-700 bg-white dark:bg-zinc-900 text-zinc-500 dark:text-zinc-400 hover:text-zinc-700 dark:hover:text-zinc-200'
                        }`}
                      >
                        Req
                      </button>
                      <button
                        type="button"
                        onClick={() => onRemoveInputParam(param._uid)}
                        aria-label="Remove parameter"
                        className="h-8 w-8 flex items-center justify-center rounded-lg text-zinc-400 hover:text-rose-500 cursor-pointer shrink-0"
                      >
                        <Trash2 size={14} />
                      </button>
                    </div>
                  </div>

                  {param.type === 'select' && (
                    <div className="flex items-center gap-2">
                      <span className="text-[11px] font-medium text-zinc-500 dark:text-zinc-400 shrink-0">
                        Options:
                      </span>
                      <input
                        type="text"
                        value={param.optionsText}
                        onChange={(e) => {
                          const nextText = e.target.value
                          const nextOpts = nextText
                            .split(',')
                            .map((s) => s.trim())
                            .filter(Boolean)
                          const curDefault = String(param.default ?? '')
                          onUpdateInputParam(param._uid, {
                            optionsText: nextText,
                            options: nextOpts,
                            default:
                              nextOpts.length > 0 && !nextOpts.includes(curDefault)
                                ? nextOpts[0]
                                : curDefault,
                          })
                        }}
                        placeholder="Comma-separated options (e.g. staging, production)"
                        className="flex-1 h-8 px-2.5 rounded-lg bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700 text-xs text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500"
                      />
                    </div>
                  )}
                </div>
              )
            })}
          </div>

          {/* Additional Routine Skills */}
          <div className="pt-2 border-t border-zinc-200/70 dark:border-zinc-800">
            <div className="flex items-center justify-between gap-2 mb-2">
              <label className="text-xs font-medium text-zinc-600 dark:text-zinc-300 inline-flex items-center gap-1.5">
                <BookOpen size={12} className="text-zinc-400" />
                <span>Additional Skills</span>
              </label>
              <button
                type="button"
                onClick={onNavigateToSkills}
                className="inline-flex items-center gap-1 text-xs font-semibold text-teal-600 dark:text-teal-400 hover:underline shrink-0 cursor-pointer"
              >
                <span>
                  {availableSkills.length > 0 ? 'Manage Skills' : 'Create Skill'}
                </span>
                <ArrowRight size={12} />
              </button>
            </div>

            {availableSkills.length > 0 ? (
              <div className="flex flex-wrap gap-1.5">
                {availableSkills.map((sk) => {
                  const inheritedViaAgent = Boolean(
                    selectedAgentObj &&
                      (selectedAgentObj.skills.includes(sk.id) ||
                        selectedAgentObj.skills.includes(sk.slug))
                  )
                  const checked =
                    inheritedViaAgent || additionalSkills.includes(sk.id)
                  return (
                    <button
                      key={sk.id}
                      type="button"
                      disabled={inheritedViaAgent}
                      title={
                        inheritedViaAgent && selectedAgentObj
                          ? `Already included via @${selectedAgentObj.handle}`
                          : sk.description || sk.slug
                      }
                      onClick={() => onToggleAdditionalSkill(sk.id)}
                      className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border text-xs font-medium transition ${
                        checked
                          ? 'border-teal-500/50 bg-teal-500/10 text-teal-700 dark:text-teal-300'
                          : 'border-zinc-200 dark:border-zinc-700/80 bg-zinc-50 dark:bg-zinc-800/40 text-zinc-600 dark:text-zinc-300 hover:border-zinc-300 dark:hover:border-zinc-600'
                      } ${
                        inheritedViaAgent
                          ? 'opacity-70 cursor-default'
                          : 'cursor-pointer'
                      }`}
                    >
                      {checked && <Check size={12} className="shrink-0" />}
                      <span>{sk.name}</span>
                    </button>
                  )
                })}
              </div>
            ) : (
              <p className="text-xs text-zinc-500 dark:text-zinc-400">
                No reusable skills defined yet.
              </p>
            )}
          </div>
        </div>
      )}
    </div>
  )
}

