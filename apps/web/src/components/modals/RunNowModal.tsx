import React, { useState } from 'react'
import { GitBranch, Loader2, Play } from 'lucide-react'
import { Button } from '@heroui/react'
import { api, ApiError } from '../../api/client'
import { useModalSessionInit } from '../../hooks/useModalSessionInit'
import { parseRoutineBooleanInput } from '../../utils/routines'
import { Modal } from '../common/Modal'
import { ToggleSwitch } from '../common/ToggleSwitch'
import type { Routine, RoutineRun } from '../../types'

export interface RunNowModalProps {
  isOpen: boolean
  onClose: () => void
  routine: Routine | null
  onTriggered: (run: RoutineRun) => void
}

export const RunNowModal: React.FC<RunNowModalProps> = ({
  isOpen,
  onClose,
  routine,
  onTriggered,
}) => {
  const [values, setValues] = useState<Record<string, unknown>>({})
  const [refOverride, setRefOverride] = useState('')
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useModalSessionInit(
    isOpen && Boolean(routine),
    routine ? routine.id : null,
    () => {
      if (!routine) return
      const defaults: Record<string, unknown> = {}
      for (const param of routine.input_schema || []) {
        if (param.type === 'boolean') {
          defaults[param.key] = parseRoutineBooleanInput(param.default)
        } else if (param.default !== undefined && param.default !== null) {
          const defaultStr = String(param.default)
          if (
            param.type === 'select' &&
            param.options &&
            param.options.length > 0
          ) {
            defaults[param.key] = param.options.includes(defaultStr)
              ? defaultStr
              : param.options[0]
          } else {
            defaults[param.key] = defaultStr
          }
        } else if (
          param.type === 'select' &&
          param.options &&
          param.options.length > 0
        ) {
          defaults[param.key] = param.options[0]
        } else {
          defaults[param.key] = ''
        }
      }
      setValues(defaults)
      setRefOverride(routine.ref || '')
      setError(null)
    }
  )

  if (!routine) return null

  const hasRepo = routine.project_id && routine.workspace_mode !== 'no_repo'
  const params = routine.input_schema || []

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setError(null)

    const cleanedInputs: Record<string, unknown> = {}
    for (const param of params) {
      const rawVal = values[param.key]
      if (param.type === 'boolean') {
        cleanedInputs[param.key] = parseRoutineBooleanInput(rawVal)
      } else if (param.type === 'number') {
        const rawStr =
          rawVal === undefined || rawVal === null ? '' : String(rawVal).trim()
        if (!rawStr) {
          if (param.required) {
            setError(`Parameter "${param.label}" requires a valid number.`)
            return
          }
        } else {
          const num = Number(rawStr)
          if (!Number.isFinite(num)) {
            setError(`Parameter "${param.label}" must be a valid number.`)
            return
          }
          cleanedInputs[param.key] = num
        }
      } else {
        const strVal =
          rawVal === undefined || rawVal === null ? '' : String(rawVal).trim()
        if (strVal || param.required) {
          cleanedInputs[param.key] = strVal
        }
      }
    }

    setIsSubmitting(true)
    try {
      const created = await api.routines.runNow(routine.id, {
        inputs: cleanedInputs,
        ref_override: hasRepo && refOverride.trim() ? refOverride.trim() : null,
      })
      onTriggered(created)
      onClose()
    } catch (err) {
      setError(
        err instanceof ApiError ? err.detail : 'Failed to start routine run'
      )
    } finally {
      setIsSubmitting(false)
    }
  }

  return (
    <Modal
      isOpen={isOpen}
      onClose={onClose}
      size="xl"
      title={
        <div className="flex items-center gap-2 min-w-0">
          <Play size={16} className="text-teal-500 shrink-0" />
          <span className="truncate">Run {routine.name}</span>
        </div>
      }
    >
      <form onSubmit={handleSubmit} className="flex flex-col gap-4">
        {error && (
          <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-xs text-rose-600 dark:text-rose-400 font-medium">
            {error}
          </div>
        )}

        <p className="text-xs sm:text-sm text-zinc-500 dark:text-zinc-400 leading-relaxed">
          Trigger an immediate on-demand execution of this routine
          {params.length > 0 ? ' with the input parameters below.' : '.'}
        </p>

        {params.map((param) => (
          <div key={param.key} className="flex flex-col gap-1.5">
            <div className="flex items-center justify-between gap-2">
              <label className="text-xs font-semibold text-zinc-700 dark:text-zinc-300">
                {param.label}{' '}
                {param.required && <span className="text-rose-500">*</span>}
              </label>
              <span className="text-xs font-mono text-zinc-400">
                {`{{inputs.${param.key}}}`}
              </span>
            </div>
            {param.description && (
              <p className="text-xs text-zinc-500 dark:text-zinc-400">
                {param.description}
              </p>
            )}
            {param.type === 'boolean' ? (
              <div className="flex items-center gap-2.5 pt-0.5">
                <ToggleSwitch
                  size="sm"
                  checked={Boolean(values[param.key])}
                  onChange={(next) =>
                    setValues((prev) => ({ ...prev, [param.key]: next }))
                  }
                  ariaLabel={param.label}
                />
                <span className="text-sm text-zinc-600 dark:text-zinc-300">
                  {values[param.key] ? 'Enabled' : 'Disabled'}
                </span>
              </div>
            ) : param.type === 'select' && (param.options || []).length > 0 ? (
              <select
                value={String(values[param.key] ?? '')}
                onChange={(e) =>
                  setValues((prev) => ({ ...prev, [param.key]: e.target.value }))
                }
                className="w-full h-9 px-3 rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200 dark:border-zinc-700/80 text-sm text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 cursor-pointer"
              >
                {(param.options || []).map((opt) => (
                  <option key={opt} value={opt}>
                    {opt}
                  </option>
                ))}
              </select>
            ) : (
              <input
                type={param.type === 'number' ? 'number' : 'text'}
                step={param.type === 'number' ? 'any' : undefined}
                required={param.required}
                value={String(values[param.key] ?? '')}
                onChange={(e) =>
                  setValues((prev) => ({ ...prev, [param.key]: e.target.value }))
                }
                placeholder={
                  param.default !== undefined && param.default !== null
                    ? String(param.default)
                    : ''
                }
                className="w-full px-3.5 py-2.5 rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200 dark:border-zinc-700/80 text-sm text-zinc-900 dark:text-zinc-100 focus:outline-none focus:ring-2 focus:ring-teal-500/30 focus:border-teal-500"
              />
            )}
          </div>
        ))}

        {hasRepo && (
          <div className="flex flex-col gap-1.5 pt-2 border-t border-zinc-200/70 dark:border-zinc-800">
            <label className="text-xs font-bold uppercase tracking-wider text-zinc-500 dark:text-zinc-400 flex items-center gap-1.5">
              <GitBranch size={12} className="text-zinc-400" />
              <span>Branch / Ref Override</span>
              <span className="font-normal lowercase text-zinc-400">
                (optional)
              </span>
            </label>
            <input
              type="text"
              value={refOverride}
              onChange={(e) => setRefOverride(e.target.value)}
              placeholder="Defaults to repository default branch (e.g. main)"
              className="w-full px-3.5 py-2 rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200 dark:border-zinc-700/80 text-sm font-mono text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500"
            />
          </div>
        )}

        <div className="flex items-center justify-end gap-2.5 pt-3 border-t border-zinc-200 dark:border-zinc-800">
          <Button
            type="button"
            variant="secondary"
            size="sm"
            onClick={onClose}
            isDisabled={isSubmitting}
            className="rounded-xl text-xs font-semibold cursor-pointer"
          >
            Cancel
          </Button>
          <Button
            type="submit"
            variant="primary"
            size="sm"
            isDisabled={isSubmitting}
            className="rounded-xl text-xs font-semibold px-4 inline-flex items-center gap-1.5 shadow-sm shadow-teal-600/20 cursor-pointer"
          >
            {isSubmitting ? (
              <Loader2 size={14} className="animate-spin" />
            ) : (
              <Play size={13} />
            )}
            <span>Start Run Now</span>
          </Button>
        </div>
      </form>
    </Modal>
  )
}
