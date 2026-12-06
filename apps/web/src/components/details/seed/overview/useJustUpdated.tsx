import React, { useEffect, useRef, useState } from 'react'
import { Check } from 'lucide-react'

/** Editor height that fits the text (12–32 lines) instead of a cramped fixed 7 rows. */
export const editorRows = (text: string): number => {
  const lines = (text || '')
    .split('\n')
    .reduce((n, ln) => n + Math.max(1, Math.ceil(ln.length / 100)), 0)
  return Math.min(32, Math.max(12, lines + 2))
}

export const isLongMarkdown = (text: string | null | undefined): boolean => {
  if (!text) return false
  return text.length > 500 || text.split('\n').length >= 10
}

/** Card chrome: a soft sky ring while an agent is writing into the section. */
export const sectionCardClass = (working: boolean): string =>
  `p-5 sm:p-6 min-w-0 overflow-hidden rounded-2xl border bg-white/88 dark:bg-zinc-900/88 backdrop-blur-xl shadow-xs flex flex-col gap-4 transition-[box-shadow,border-color] duration-500 ${
    working
      ? 'border-sky-500/40 ring-2 ring-sky-500/15 dark:ring-sky-400/15'
      : 'border-zinc-200 dark:border-zinc-700/80 ring-0 ring-transparent'
  }`

export const hasActiveTextSelection = (): boolean => {
  if (typeof window === 'undefined') return false
  const sel = window.getSelection()
  return Boolean(sel && sel.toString().trim().length > 0)
}

/**
 * After a run finishes, briefly say who updated the section (only if its content changed).
 * Stores the timeout in a ref so subsequent poll updates within 6 seconds do not cancel
 * the clear timer and leave the badge stuck forever.
 */
export function useJustUpdated(
  working: boolean,
  content: string,
  handle: string
): string | null {
  const [updatedBy, setUpdatedBy] = useState<string | null>(null)
  const prev = useRef({ working, content, handle })
  const clearTimerRef = useRef<number | null>(null)

  useEffect(() => {
    const was = prev.current
    if (was.working && !working && was.content !== content) {
      if (clearTimerRef.current !== null) {
        window.clearTimeout(clearTimerRef.current)
      }
      setUpdatedBy(was.handle)
      clearTimerRef.current = window.setTimeout(() => {
        clearTimerRef.current = null
        setUpdatedBy(null)
      }, 6_000)
      prev.current = { working, content, handle }
      return
    }
    // Keep the pre-run snapshot while working so the comparison spans the whole run
    if (!working || !was.working) {
      prev.current = { working, content, handle }
    } else {
      prev.current = { ...was, handle }
    }
  }, [working, content, handle])

  useEffect(() => {
    return () => {
      if (clearTimerRef.current !== null) {
        window.clearTimeout(clearTimerRef.current)
        clearTimerRef.current = null
      }
    }
  }, [])

  return updatedBy
}

/** Header status: "@architect is drafting…" while working, "Updated by @architect just now" after. */
export const SectionAgentStatus: React.FC<{
  working: boolean
  handle: string
  verb: string
  updatedBy: string | null
}> = ({ working, handle, verb, updatedBy }) => {
  if (working) {
    return (
      <span
        title={`${handle} is ${verb}…`}
        className="inline-flex items-center gap-1.5 text-xs font-medium text-sky-700 dark:text-sky-300 max-w-[190px] sm:max-w-[220px] min-w-0 shrink-0"
      >
        <span className="relative flex w-1.5 h-1.5 shrink-0">
          <span className="absolute inline-flex w-full h-full rounded-full bg-sky-400 opacity-60 animate-ping" />
          <span className="relative inline-flex w-1.5 h-1.5 rounded-full bg-sky-500" />
        </span>
        <span className="truncate">
          {handle} is {verb}…
        </span>
      </span>
    )
  }
  if (updatedBy) {
    return (
      <span
        title={`Updated by ${updatedBy} just now`}
        className="inline-flex items-center gap-1 text-xs font-medium text-emerald-700 dark:text-emerald-300 animate-fadeIn max-w-[190px] sm:max-w-[220px] min-w-0 shrink-0"
      >
        <Check size={11} className="shrink-0" />
        <span className="truncate">Updated by {updatedBy} just now</span>
      </span>
    )
  }
  return null
}

/** Quiet heads-up when editing a section the agent is still writing. */
export const AgentEditingNote: React.FC<{ handle: string }> = ({ handle }) => (
  <div className="text-xs text-sky-800 dark:text-sky-200 bg-sky-500/10 border border-sky-500/25 rounded-xl px-3 py-2">
    {handle} is still working on this section; your edits may be overwritten when
    it finishes.
  </div>
)

