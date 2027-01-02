import React, { useState } from 'react'
import { AlertTriangle, Check, Sparkles } from 'lucide-react'
import { ROUTINE_PRESETS, type RoutineTemplatePreset } from './routinePresets'

export interface RoutineTemplateGridProps {
  selectedPresetId: string | null
  expanded: boolean
  onExpandChange: (expanded: boolean) => void
  hasCustomEdits: boolean
  onApplyPreset: (tpl: RoutineTemplatePreset) => void
  onStartBlank: () => void
}

export const RoutineTemplateGrid: React.FC<RoutineTemplateGridProps> = ({
  selectedPresetId,
  expanded,
  onExpandChange,
  hasCustomEdits,
  onApplyPreset,
  onStartBlank,
}) => {
  const [showMore, setShowMore] = useState(false)
  const [pendingPreset, setPendingPreset] =
    useState<RoutineTemplatePreset | null>(null)

  const selectedTemplate = ROUTINE_PRESETS.find(
    (tpl) => tpl.id === selectedPresetId
  )
  const featuredPresets = ROUTINE_PRESETS.filter((tpl) => tpl.featured)
  const extraPresets = ROUTINE_PRESETS.filter((tpl) => !tpl.featured)
  const visiblePresets = showMore
    ? [...featuredPresets, ...extraPresets]
    : featuredPresets

  const handleCardClick = (tpl: RoutineTemplatePreset) => {
    if (selectedPresetId === tpl.id) {
      onExpandChange(false)
      return
    }
    if (hasCustomEdits) {
      setPendingPreset(tpl)
      return
    }
    onApplyPreset(tpl)
    onExpandChange(false)
  }

  if (!expanded) {
    return (
      <div className="px-3 py-2 rounded-xl bg-zinc-50/80 dark:bg-zinc-800/40 border border-zinc-200/80 dark:border-zinc-700/70 flex flex-col gap-2 text-xs">
        <div className="flex items-center justify-between gap-2 flex-wrap">
          <div className="flex items-center gap-1.5 flex-wrap min-w-0">
            <Sparkles size={13} className="text-teal-500 shrink-0" />
            <span className="font-semibold text-zinc-600 dark:text-zinc-300 shrink-0">
              Templates:
            </span>
            {featuredPresets.map((tpl) => {
              const active = selectedPresetId === tpl.id
              return (
                <button
                  key={tpl.id}
                  type="button"
                  onClick={() => handleCardClick(tpl)}
                  className={`px-2 py-0.5 rounded-lg border text-xs font-medium transition cursor-pointer ${
                    active
                      ? 'border-teal-500 bg-teal-500/12 text-teal-700 dark:text-teal-300 font-semibold'
                      : 'border-zinc-200 dark:border-zinc-700/80 bg-white dark:bg-zinc-900/60 text-zinc-700 dark:text-zinc-300 hover:border-teal-500/50 hover:text-teal-700 dark:hover:text-teal-300'
                  }`}
                >
                  {tpl.label}
                </button>
              )
            })}
          </div>
          <button
            type="button"
            onClick={() => {
              setPendingPreset(null)
              onExpandChange(true)
            }}
            className="font-semibold text-teal-600 dark:text-teal-400 hover:underline shrink-0 cursor-pointer"
          >
            {selectedTemplate ? 'Change' : 'Browse all'}
          </button>
        </div>

        {pendingPreset && (
          <div className="p-2.5 rounded-lg bg-amber-500/10 border border-amber-500/30 flex flex-col sm:flex-row sm:items-center justify-between gap-2 text-xs">
            <span className="inline-flex items-center gap-1.5 text-amber-800 dark:text-amber-200 font-medium">
              <AlertTriangle size={13} className="text-amber-500 shrink-0" />
              <span>
                Replace your current name and instructions with{' '}
                <strong>{pendingPreset.label}</strong>?
              </span>
            </span>
            <div className="flex items-center gap-2 shrink-0">
              <button
                type="button"
                onClick={() => setPendingPreset(null)}
                className="px-2.5 py-1 rounded-lg border border-zinc-300 dark:border-zinc-700 text-zinc-700 dark:text-zinc-300 hover:bg-zinc-100 dark:hover:bg-zinc-800 font-semibold cursor-pointer"
              >
                Keep mine
              </button>
              <button
                type="button"
                onClick={() => {
                  const chosen = pendingPreset
                  setPendingPreset(null)
                  onApplyPreset(chosen)
                  onExpandChange(false)
                }}
                className="px-2.5 py-1 rounded-lg bg-teal-600 hover:bg-teal-500 text-white font-semibold cursor-pointer"
              >
                Replace
              </button>
            </div>
          </div>
        )}
      </div>
    )
  }

  return (
    <div className="p-3.5 rounded-xl bg-zinc-50/70 dark:bg-zinc-800/30 border border-zinc-200 dark:border-zinc-700/80 flex flex-col gap-2.5">
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <span className="text-xs font-semibold text-zinc-800 dark:text-zinc-200 inline-flex items-center gap-1.5">
          <Sparkles size={13} className="text-teal-500" />
          <span>Start from a template</span>
        </span>
        <div className="flex items-center gap-3 text-xs">
          {extraPresets.length > 0 && (
            <button
              type="button"
              onClick={() => setShowMore((prev) => !prev)}
              className="text-zinc-500 dark:text-zinc-400 hover:text-zinc-800 dark:hover:text-zinc-200 font-medium cursor-pointer"
            >
              {showMore ? 'Fewer templates' : `+${extraPresets.length} more`}
            </button>
          )}
          <button
            type="button"
            onClick={() => {
              setPendingPreset(null)
              onStartBlank()
              onExpandChange(false)
            }}
            className="font-semibold text-teal-600 dark:text-teal-400 hover:underline cursor-pointer"
          >
            Start blank
          </button>
        </div>
      </div>

      {pendingPreset && (
        <div className="p-2.5 rounded-lg bg-amber-500/10 border border-amber-500/30 flex flex-col sm:flex-row sm:items-center justify-between gap-2 text-xs">
          <span className="inline-flex items-center gap-1.5 text-amber-800 dark:text-amber-200 font-medium">
            <AlertTriangle size={13} className="text-amber-500 shrink-0" />
            <span>
              Replace your current name and instructions with{' '}
              <strong>{pendingPreset.label}</strong>?
            </span>
          </span>
          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={() => setPendingPreset(null)}
              className="px-2.5 py-1 rounded-lg border border-zinc-300 dark:border-zinc-700 text-zinc-700 dark:text-zinc-300 hover:bg-zinc-100 dark:hover:bg-zinc-800 font-semibold cursor-pointer"
            >
              Keep mine
            </button>
            <button
              type="button"
              onClick={() => {
                const chosen = pendingPreset
                setPendingPreset(null)
                onApplyPreset(chosen)
                onExpandChange(false)
              }}
              className="px-2.5 py-1 rounded-lg bg-teal-600 hover:bg-teal-500 text-white font-semibold cursor-pointer"
            >
              Replace
            </button>
          </div>
        </div>
      )}

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
        {visiblePresets.map((tpl) => {
          const active = selectedPresetId === tpl.id
          return (
            <button
              key={tpl.id}
              type="button"
              onClick={() => handleCardClick(tpl)}
              className={`p-3 rounded-xl border text-left transition flex flex-col justify-between gap-1.5 cursor-pointer ${
                active
                  ? 'border-teal-500 bg-teal-500/10 shadow-2xs'
                  : 'border-zinc-200 dark:border-zinc-700/80 bg-white dark:bg-zinc-900/60 hover:border-teal-500/50'
              }`}
            >
              <div className="flex items-start justify-between gap-2">
                <span className="text-sm font-semibold text-zinc-900 dark:text-zinc-100">
                  {tpl.label}
                </span>
                {active && (
                  <Check
                    size={14}
                    className="text-teal-600 dark:text-teal-400 shrink-0 mt-0.5"
                  />
                )}
              </div>
              <p className="text-xs text-zinc-500 dark:text-zinc-400 line-clamp-2 leading-snug">
                {tpl.description}
              </p>
              <span className="text-xs text-zinc-500 dark:text-zinc-400 pt-0.5">
                {tpl.defaultsSummary}
              </span>
            </button>
          )
        })}
      </div>
    </div>
  )
}

