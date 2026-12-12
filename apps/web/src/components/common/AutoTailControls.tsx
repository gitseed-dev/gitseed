import React from 'react'
import { ArrowDown, ArrowDownToLine } from 'lucide-react'

export interface AutoTailPinButtonProps {
  isPinned: boolean
  onToggle: () => void
  className?: string
}

export const AutoTailPinButton: React.FC<AutoTailPinButtonProps> = ({
  isPinned,
  onToggle,
  className = '',
}) => (
  <button
    type="button"
    onClick={onToggle}
    aria-pressed={isPinned}
    title={
      isPinned
        ? 'Auto-scrolling to latest output — click or scroll up to unpin'
        : 'Jump to bottom and pin to live output'
    }
    className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg border text-xs font-semibold transition-colors cursor-pointer shrink-0 ${
      isPinned
        ? 'border-teal-500/35 bg-teal-500/15 text-teal-700 dark:text-teal-300'
        : 'border-zinc-200/80 dark:border-zinc-700/80 bg-white/70 dark:bg-zinc-950/70 hover:bg-zinc-200/70 dark:hover:bg-zinc-800 text-zinc-600 dark:text-zinc-300'
    } ${className}`.trim()}
  >
    <ArrowDownToLine className="w-3.5 h-3.5" />
    <span>{isPinned ? 'Pinned' : 'Follow'}</span>
  </button>
)

export interface AutoTailFollowPillProps {
  onPinToBottom: () => void
}

export const AutoTailFollowPill: React.FC<AutoTailFollowPillProps> = ({
  onPinToBottom,
}) => (
  <div className="pointer-events-none absolute inset-x-0 bottom-3 flex justify-center">
    <button
      type="button"
      onClick={onPinToBottom}
      className="pointer-events-auto inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full bg-teal-600 hover:bg-teal-500 text-white text-xs font-semibold shadow-lg shadow-teal-950/30 transition cursor-pointer"
    >
      <ArrowDown className="w-3.5 h-3.5" />
      <span>Follow live output</span>
    </button>
  </div>
)

