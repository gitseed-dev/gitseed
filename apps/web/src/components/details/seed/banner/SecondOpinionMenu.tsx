import React, { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { ChevronDown, Users } from 'lucide-react'
import { Button } from '@heroui/react'
import type { Agent } from '../../../../types'

function canUseDomPortal(): boolean {
  return (
    typeof document !== 'undefined' &&
    Boolean(document.body) &&
    typeof (document.body as unknown as { nodeType?: unknown }).nodeType ===
      'number'
  )
}

export interface SecondOpinionMenuProps {
  isOpen: boolean
  onToggleOpen: () => void
  onClose: () => void
  isSubmitting: boolean
  stageLabel: string
  nonCancelledCycleRunsCount: number
  eligibleAgents: Agent[]
  onSelectAgent: (agentId: string) => void
}

export const SecondOpinionMenu: React.FC<SecondOpinionMenuProps> = ({
  isOpen,
  onToggleOpen,
  onClose,
  isSubmitting,
  stageLabel,
  nonCancelledCycleRunsCount,
  eligibleAgents,
  onSelectAgent,
}) => {
  const triggerRef = useRef<HTMLDivElement | null>(null)
  const dropdownRef = useRef<HTMLDivElement | null>(null)
  const [menuStyle, setMenuStyle] = useState<React.CSSProperties>({})

  const updatePosition = useCallback(() => {
    if (typeof window === 'undefined' || !triggerRef.current) return
    const rect = triggerRef.current.getBoundingClientRect()
    const menuWidth = 288
    const margin = 12
    const spaceBelow = window.innerHeight - rect.bottom - margin
    const spaceAbove = rect.top - margin
    const openUpwards = spaceBelow < 220 && spaceAbove > spaceBelow
    const style: React.CSSProperties = {
      position: 'fixed',
      zIndex: 99999,
      width: menuWidth,
      maxWidth: `calc(100vw - ${margin * 2}px)`,
      right: `${Math.max(
        margin,
        Math.min(
          window.innerWidth - rect.right,
          window.innerWidth - menuWidth - margin
        )
      )}px`,
    }
    if (openUpwards) {
      style.bottom = `${Math.max(margin, window.innerHeight - rect.top + 6)}px`
    } else {
      style.top = `${Math.max(margin, rect.bottom + 6)}px`
    }
    setMenuStyle(style)
  }, [])

  useLayoutEffect(() => {
    if (isOpen) {
      updatePosition()
    }
  }, [isOpen, updatePosition])

  useEffect(() => {
    if (!isOpen) return
    const handleOutsideClick = (e: MouseEvent) => {
      const target = e.target as Node
      if (
        triggerRef.current &&
        !triggerRef.current.contains(target) &&
        (!dropdownRef.current || !dropdownRef.current.contains(target))
      ) {
        onClose()
      }
    }
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault()
        e.stopPropagation()
        onClose()
      }
    }
    const handleViewport = () => updatePosition()
    window.addEventListener('scroll', handleViewport, true)
    window.addEventListener('resize', handleViewport)
    document.addEventListener('mousedown', handleOutsideClick)
    document.addEventListener('keydown', handleKeyDown, true)
    return () => {
      window.removeEventListener('scroll', handleViewport, true)
      window.removeEventListener('resize', handleViewport)
      document.removeEventListener('mousedown', handleOutsideClick)
      document.removeEventListener('keydown', handleKeyDown, true)
    }
  }, [isOpen, onClose, updatePosition])

  const dropdownNode = isOpen ? (
    <div
      ref={dropdownRef}
      role="menu"
      aria-label={`Second opinion agents for ${stageLabel}`}
      style={menuStyle}
      className="rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700/80 shadow-xl p-2 flex flex-col gap-1.5"
    >
      <div className="px-2 py-1 border-b border-zinc-100 dark:border-zinc-800">
        <div className="flex items-center justify-between gap-2">
          <span className="text-xs font-bold text-zinc-900 dark:text-zinc-100">
            Run another agent on {stageLabel}
          </span>
          <span className="text-xs font-mono text-zinc-500">
            {nonCancelledCycleRunsCount}/3 runs
          </span>
        </div>
      </div>
      <div className="max-h-56 overflow-y-auto flex flex-col gap-1">
        {eligibleAgents.map((ag) => (
          <button
            key={ag.id}
            type="button"
            role="menuitem"
            onClick={() => onSelectAgent(ag.id)}
            className="w-full px-2.5 py-2 rounded-lg text-left hover:bg-teal-500/10 transition flex items-center justify-between gap-2 cursor-pointer group"
          >
            <div className="min-w-0">
              <div className="text-xs font-semibold text-zinc-900 dark:text-zinc-100 group-hover:text-teal-600 dark:group-hover:text-teal-400 truncate">
                @{ag.handle}
              </div>
              <div className="text-xs font-mono text-zinc-500 dark:text-zinc-400 truncate">
                {ag.model} · {ag.runtime}
              </div>
            </div>
          </button>
        ))}
      </div>
    </div>
  ) : null

  return (
    <div ref={triggerRef} className="relative">
      <Button
        type="button"
        variant="secondary"
        size="sm"
        aria-haspopup="menu"
        aria-expanded={isOpen}
        onClick={onToggleOpen}
        isDisabled={isSubmitting}
        className="rounded-xl text-xs font-semibold flex items-center gap-1.5 cursor-pointer border border-zinc-200 dark:border-zinc-700/80"
      >
        <Users size={13} />
        <span>Second opinion</span>
        <ChevronDown
          size={12}
          className={`transition-transform ${isOpen ? 'rotate-180' : ''}`}
        />
      </Button>
      {dropdownNode &&
        (canUseDomPortal()
          ? createPortal(dropdownNode, document.body)
          : dropdownNode)}
    </div>
  )
}

