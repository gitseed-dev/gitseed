import React, { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { Bot, Box, CalendarClock, CheckSquare, ChevronDown, ChevronLeft, ChevronRight, Code2, Lightbulb, PanelBottom, Plus, SlidersHorizontal, Sprout, Square } from 'lucide-react'
import { Button } from '@heroui/react'
import { useData } from '../../../context/DataContext'
import { ProjectAvatar } from '../../common/ProjectAvatar'
import { AgentProviderIcon } from '../../common/ProviderIcon'
import type { Agent, Project } from '../../../types'

export const LAUNCH_IN_DOCK_STORAGE_KEY = 'gitseed_launch_session_in_dock'

export function getLaunchSessionInDock(): boolean {
  try {
    const stored = window.localStorage.getItem(LAUNCH_IN_DOCK_STORAGE_KEY)
    return stored === null ? true : stored === '1'
  } catch {
    return true
  }
}

export function setLaunchSessionInDock(value: boolean): void {
  try {
    window.localStorage.setItem(LAUNCH_IN_DOCK_STORAGE_KEY, value ? '1' : '0')
  } catch {
    /* ignore */
  }
}

export type NewSessionKind = 'terminal' | 'editor' | 'chat' | 'brainstorm'

export type NewSessionChoice =
  | { kind: 'terminal' }
  | { kind: 'editor' }
  | { kind: 'chat'; agentId: string | null }
  | { kind: 'brainstorm' }
  | { kind: 'options' }

export interface NewSessionMenuProps {
  onChoose: (choice: NewSessionChoice) => void
  /** Optional handler to show "Create a seed" in the top section of "+ New" */
  onNewSeed?: () => void
  /** Optional handler to show "Create a routine" in the top section of "+ New" */
  onNewRoutine?: () => void
  /** Custom button label override; defaults to "New" when `onNewSeed` or `onNewRoutine` is provided, otherwise "New session" */
  buttonLabel?: string
  /** Agents offered under "Chat with another agent…" */
  agents?: Agent[]
  /** The project's default agent (shown as "Chat with @handle") */
  defaultAgent?: Agent | null
  /** Show the Brainstorm entry (project header) */
  includeBrainstorm?: boolean
  /** Show "Options…" for sessions that need a branch, image, model, root… */
  includeOptions?: boolean
  /** When multiple projects are available and none is active, drill down inline inside this popover instead of opening a centered modal */
  pickerProjects?: Project[]
  /** Optional last-used project ID to highlight at the top of the inline project picker */
  lastUsedProjectId?: string | null
  /** Callback when a project is chosen in the inline project picker */
  onChooseForProject?: (projectId: string, choice: NewSessionChoice) => void
  /** `primary` = solid teal; `secondary` = outlined (next to Create Seed) */
  tone?: 'primary' | 'secondary'
  /** Match neighbouring header buttons: `md` on page headers, `sm` on compact headers */
  size?: 'sm' | 'md'
  disabled?: boolean
  busy?: boolean
  align?: 'left' | 'right'
  className?: string
}

export const NewSessionMenu: React.FC<NewSessionMenuProps> = ({
  onChoose,
  onNewSeed,
  onNewRoutine,
  buttonLabel,
  agents = [],
  defaultAgent = null,
  includeBrainstorm = false,
  includeOptions = true,
  pickerProjects,
  lastUsedProjectId = null,
  onChooseForProject,
  tone = 'secondary',
  size = 'md',
  disabled = false,
  busy = false,
  align = 'right',
  className = '',
}) => {
  const { backends } = useData()
  const [open, setOpen] = useState(false)
  const [showAgents, setShowAgents] = useState(false)
  const [pendingChoice, setPendingChoice] = useState<NewSessionChoice | null>(null)
  const [launchInDock, setLaunchInDockState] = useState<boolean>(() => getLaunchSessionInDock())
  const rootRef = useRef<HTMLDivElement | null>(null)
  const menuRef = useRef<HTMLDivElement | null>(null)
  const [menuStyle, setMenuStyle] = useState<React.CSSProperties>({})

  const updateMenuPosition = useCallback(() => {
    if (typeof window === 'undefined' || !rootRef.current) return
    const rect = rootRef.current.getBoundingClientRect()
    const menuWidth = 272
    const margin = 12
    const spaceBelow = window.innerHeight - rect.bottom - margin
    const spaceAbove = rect.top - margin
    const openUpwards = spaceBelow < 240 && spaceAbove > spaceBelow

    const nextStyle: React.CSSProperties = {
      position: 'fixed',
      zIndex: 99999,
      width: menuWidth,
      maxWidth: `calc(100vw - ${margin * 2}px)`,
      overflowY: 'auto',
    }

    if (openUpwards) {
      nextStyle.bottom = `${Math.max(margin, window.innerHeight - rect.top + 6)}px`
      nextStyle.maxHeight = `${Math.max(160, spaceAbove - 6)}px`
    } else {
      nextStyle.top = `${Math.max(margin, rect.bottom + 6)}px`
      nextStyle.maxHeight = `${Math.max(160, spaceBelow - 6)}px`
    }

    if (align === 'right') {
      const rightOffset = Math.max(margin, window.innerWidth - rect.right)
      nextStyle.right = `${Math.min(rightOffset, Math.max(margin, window.innerWidth - menuWidth - margin))}px`
    } else {
      nextStyle.left = `${Math.max(margin, Math.min(rect.left, window.innerWidth - menuWidth - margin))}px`
    }

    setMenuStyle(nextStyle)
  }, [align])

  useLayoutEffect(() => {
    if (open) {
      updateMenuPosition()
    }
  }, [open, showAgents, pendingChoice, updateMenuPosition])

  useEffect(() => {
    if (!open) {
      setShowAgents(false)
      setPendingChoice(null)
      return
    }
    setLaunchInDockState(getLaunchSessionInDock())
    const onDocClick = (e: Event) => {
      const target = e.target as Node | null
      if (!target) return
      if (
        rootRef.current &&
        !rootRef.current.contains(target) &&
        (!menuRef.current || !menuRef.current.contains(target))
      ) {
        setOpen(false)
      }
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false)
    }
    const onViewportChange = () => {
      updateMenuPosition()
    }
    window.addEventListener('scroll', onViewportChange, true)
    window.addEventListener('resize', onViewportChange)
    document.addEventListener('pointerdown', onDocClick, true)
    document.addEventListener('mousedown', onDocClick, true)
    document.addEventListener('keydown', onKey)
    return () => {
      window.removeEventListener('scroll', onViewportChange, true)
      window.removeEventListener('resize', onViewportChange)
      document.removeEventListener('pointerdown', onDocClick, true)
      document.removeEventListener('mousedown', onDocClick, true)
      document.removeEventListener('keydown', onKey)
    }
  }, [open, updateMenuPosition])

  const choose = (choice: NewSessionChoice) => {
    if (
      choice.kind !== 'options' &&
      pickerProjects &&
      pickerProjects.length > 1 &&
      onChooseForProject
    ) {
      setPendingChoice(choice)
      return
    }
    setOpen(false)
    onChoose(choice)
  }

  const orderedPickerProjects =
    pickerProjects && pickerProjects.length > 0
      ? [
          ...pickerProjects.filter((p) => p.id === lastUsedProjectId),
          ...pickerProjects
            .filter((p) => p.id !== lastUsedProjectId)
            .sort((a, b) => a.name.localeCompare(b.name, undefined, { sensitivity: 'base' })),
        ]
      : []

  const resolvedLabel = buttonLabel || (onNewSeed ? 'New' : 'New session')
  const otherAgents = agents.filter((a) => a.id !== defaultAgent?.id)
  const baseItemClass =
    'w-full flex items-center gap-2.5 px-2.5 py-2 rounded-lg text-left text-[13px] hover:bg-zinc-100 dark:hover:bg-zinc-800/80 cursor-pointer transition-colors'
  const itemClass = `${baseItemClass} font-semibold text-zinc-800 dark:text-zinc-100`

  return (
    <div ref={rootRef} className={`relative inline-flex ${className}`}>
      <Button
        type="button"
        variant={tone === 'primary' ? 'primary' : 'secondary'}
        size={size}
        isDisabled={disabled || busy}
        onClick={() => setOpen((v) => !v)}
        aria-haspopup="menu"
        aria-expanded={open}
        className={`flex items-center font-semibold shrink-0 rounded-xl cursor-pointer ${
          size === 'sm' ? 'text-xs gap-1.5' : 'gap-2'
        } ${
          tone === 'primary'
            ? size === 'sm'
              ? 'shadow-md shadow-teal-600/20'
              : 'shadow-lg shadow-teal-600/20 dark:shadow-teal-500/20'
            : 'border border-zinc-200 dark:border-zinc-700/80'
        }`}
      >
        <Plus size={size === 'md' ? 16 : 14} />
        <span>{busy ? 'Starting…' : resolvedLabel}</span>
        <ChevronDown size={size === 'md' ? 14 : 13} className={`transition ${open ? 'rotate-180' : ''}`} />
      </Button>

      {open && (() => {
        const menuNode = (
          <div
            ref={menuRef}
            role="menu"
            style={menuStyle}
            className="w-[272px] p-1 rounded-xl border border-zinc-200 dark:border-zinc-700/80 bg-white dark:bg-zinc-900 shadow-xl ring-1 ring-black/5 dark:ring-white/10"
          >
          {pendingChoice && onChooseForProject ? (
            <div className="flex flex-col gap-0.5">
              <div className="flex items-center gap-1.5 px-1.5 py-1.5 border-b border-zinc-100 dark:border-zinc-800 mb-0.5">
                <button
                  type="button"
                  onClick={() => setPendingChoice(null)}
                  className="p-1 rounded-md text-zinc-500 hover:text-zinc-900 dark:hover:text-zinc-100 hover:bg-zinc-100 dark:hover:bg-zinc-800 transition cursor-pointer"
                  aria-label="Back"
                >
                  <ChevronLeft size={14} />
                </button>
                <span className="text-[13px] font-semibold text-zinc-700 dark:text-zinc-200 truncate">
                  {pendingChoice.kind === 'brainstorm'
                    ? 'Brainstorm in…'
                    : 'Pick a project…'}
                </span>
              </div>
              <div className="max-h-60 overflow-y-auto flex flex-col gap-0.5">
                {orderedPickerProjects.map((proj) => (
                  <button
                    key={proj.id}
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      const chosen = pendingChoice
                      setOpen(false)
                      setPendingChoice(null)
                      onChooseForProject(proj.id, chosen)
                    }}
                    className={`${itemClass} justify-between`}
                  >
                    <span className="flex items-center gap-2 min-w-0">
                      <ProjectAvatar project={proj} size="xs" />
                      <span className="truncate">{proj.name}</span>
                    </span>
                    {proj.id === lastUsedProjectId && (
                      <span className="text-[10px] font-medium px-1.5 py-0.5 rounded bg-teal-500/10 text-teal-600 dark:text-teal-400 shrink-0">
                        Recent
                      </span>
                    )}
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <>
            {/* Section 0: Governed Seed Pipeline & Scheduled Routines (when consolidated into "+ New") */}
          {onNewSeed && (
            <>
              <button
                type="button"
                role="menuitem"
                onClick={() => {
                  setOpen(false)
                  onNewSeed()
                }}
                className={`${itemClass} justify-between`}
              >
                <span className="flex items-center gap-2.5">
                  <Sprout size={14} className="text-teal-600 dark:text-teal-400 shrink-0" />
                  <span>Create a seed</span>
                </span>
                <span className="text-[11px] font-medium px-1.5 py-0.5 rounded bg-teal-500/10 text-teal-600 dark:text-teal-400">
                  Pipeline
                </span>
              </button>
              {onNewRoutine && (
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setOpen(false)
                    onNewRoutine()
                  }}
                  className={`${itemClass} justify-between`}
                >
                  <span className="flex items-center gap-2.5">
                    <CalendarClock size={14} className="text-teal-600 dark:text-teal-400 shrink-0" />
                    <span>Create a routine</span>
                  </span>
                  <span className="text-[11px] font-medium px-1.5 py-0.5 rounded bg-zinc-100 dark:bg-zinc-800 text-zinc-500 dark:text-zinc-400">
                    Schedule
                  </span>
                </button>
              )}
              <div className="my-1 border-t border-zinc-100 dark:border-zinc-800" />
            </>
          )}

          {/* Section 1: Agent Workflows */}
          <button
            type="button"
            role="menuitem"
            onClick={() => choose({ kind: 'chat', agentId: defaultAgent?.id ?? null })}
            className={itemClass}
          >
            {defaultAgent ? (
              <AgentProviderIcon agent={defaultAgent} backends={backends} size={14} />
            ) : (
              <Bot size={14} className="text-teal-600 dark:text-teal-400 shrink-0" />
            )}
            <span className="truncate">
              Code with <span className="font-mono text-[13px]">@{defaultAgent?.handle || 'coder'}</span>
            </span>
          </button>
          {otherAgents.length > 0 && (
            <>
              <button
                type="button"
                role="menuitem"
                onClick={() => setShowAgents((v) => !v)}
                className={`${itemClass} justify-between`}
              >
                <span className="flex items-center gap-2.5">
                  <Bot size={14} className="text-zinc-400 shrink-0" />
                  <span>Code with another agent…</span>
                </span>
                <ChevronRight size={14} className={`text-zinc-400 shrink-0 transition ${showAgents ? 'rotate-90' : ''}`} />
              </button>
              {showAgents && (
                <div className="max-h-56 overflow-y-auto ml-5 my-0.5 border-l border-zinc-200 dark:border-zinc-800 pl-1.5 flex flex-col gap-0.5">
                  {otherAgents.map((a) => (
                    <button
                      key={a.id}
                      type="button"
                      role="menuitem"
                      onClick={() => choose({ kind: 'chat', agentId: a.id })}
                      className={itemClass}
                    >
                      <AgentProviderIcon agent={a} backends={backends} size={14} />
                      <span className="font-mono text-[13px] truncate">@{a.handle}</span>
                    </button>
                  ))}
                </div>
              )}
            </>
          )}
          {includeBrainstorm && (
            <button type="button" role="menuitem" onClick={() => choose({ kind: 'brainstorm' })} className={itemClass}>
              <Lightbulb size={14} className="text-teal-600 dark:text-teal-400 shrink-0" />
              <span>Brainstorm</span>
            </button>
          )}

          <div className="my-1 border-t border-zinc-100 dark:border-zinc-800" />

          {/* Section 2: Manual Shells & Environments */}
          <button
            type="button"
            role="menuitem"
            onClick={() => choose({ kind: 'terminal' })}
            className={itemClass}
          >
            <Box size={14} className="text-teal-600 dark:text-teal-400 shrink-0" />
            <span>Sandbox Terminal</span>
          </button>
          <button type="button" role="menuitem" onClick={() => choose({ kind: 'editor' })} className={itemClass}>
            <Code2 size={14} className="text-teal-600 dark:text-teal-400 shrink-0" />
            <span>Code editor</span>
          </button>

          {!onNewSeed && onNewRoutine && (
            <>
              <div className="my-1 border-t border-zinc-100 dark:border-zinc-800" />
              <button
                type="button"
                role="menuitem"
                onClick={() => {
                  setOpen(false)
                  onNewRoutine()
                }}
                className={`${itemClass} justify-between`}
              >
                <span className="flex items-center gap-2.5">
                  <CalendarClock size={14} className="text-teal-600 dark:text-teal-400 shrink-0" />
                  <span>Create a routine</span>
                </span>
                <span className="text-[11px] font-medium px-1.5 py-0.5 rounded bg-zinc-100 dark:bg-zinc-800 text-zinc-500 dark:text-zinc-400">
                  Schedule
                </span>
              </button>
            </>
          )}

          {includeOptions && (
            <>
              <div className="my-1 border-t border-zinc-100 dark:border-zinc-800" />
              <button
                type="button"
                role="menuitem"
                onClick={() => choose({ kind: 'options' })}
                className={`${baseItemClass} font-medium text-zinc-500 dark:text-zinc-400`}
              >
                <SlidersHorizontal size={14} className="shrink-0" />
                <span>Session options…</span>
              </button>
              <button
                type="button"
                role="menuitemcheckbox"
                aria-checked={launchInDock}
                onClick={() => {
                  const next = !launchInDock
                  setLaunchInDockState(next)
                  setLaunchSessionInDock(next)
                }}
                className={`${baseItemClass} justify-between font-medium text-zinc-500 dark:text-zinc-400`}
              >
                <span className="flex items-center gap-2.5">
                  {launchInDock ? (
                    <CheckSquare size={14} className="text-teal-600 dark:text-teal-400 shrink-0" />
                  ) : (
                    <Square size={14} className="text-zinc-400 shrink-0" />
                  )}
                  <span>Open in bottom dock</span>
                </span>
                <PanelBottom size={12} className="text-zinc-400 shrink-0" />
              </button>
            </>
          )}
            </>
          )}
          </div>
        )
        return typeof document !== 'undefined' && document.body
          ? createPortal(menuNode, document.body)
          : menuNode
      })()}
    </div>
  )
}
