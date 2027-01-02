import React, { useCallback, useEffect, useRef, useState } from 'react'
import { useQueries, useQueryClient } from '@tanstack/react-query'
import {
  Bot,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Code2,
  Columns2,
  ExternalLink,
  Loader2,
  Maximize2,
  Minimize2,
  Pencil,
  Sprout,
  Square,
  Terminal,
  Trash2,
  X,
} from 'lucide-react'
import { api, ApiError } from '../../api/client'
import { queryKeys } from '../../api/queryClient'
import { VIEWS } from '../../constants'
import { useAuth } from '../../context/AuthContext'
import { useData } from '../../context/DataContext'
import {
  dockKey,
  MAX_SPLIT_PANES,
  useSessionDock,
  type DockedPaneMode,
  type DockedSession,
} from '../../context/SessionDockContext'
import { AgentProviderIcon } from '../common/ProviderIcon'
import { ContextWindowBadge } from '../common/ContextWindowBadge'
import { Tooltip } from '../common/Tooltip'
import { SessionPushDialog } from '../details/project/SessionPushDialog'
import { SessionTerminal } from '../details/project/SessionTerminal'
import { SessionResumePrompt } from './SessionDetail'
import { SessionEditorPane } from './SessionEditorPane'
import { canStartSessions } from './SessionStartControl'
import { safeExternalUrl } from '../../utils/gitUrls'
import type { SessionListItem } from '../../types'

const HEIGHT_KEY = 'gitseed.sessionDock.height'
const SPLIT_RATIO_KEY = 'gitseed.sessionDock.splitRatio'
const MIN_HEIGHT = 200
const INACTIVE_DOCK_STATUSES = new Set([
  'sleeping',
  'stopped',
  'terminated',
  'failed',
  'completed',
  'archived',
])

function initialHeight(): number {
  const saved = Number(window.localStorage.getItem(HEIGHT_KEY))
  if (Number.isFinite(saved) && saved >= MIN_HEIGHT) return saved
  return Math.round(window.innerHeight * 0.4)
}

function initialSplitRatio(): number {
  const saved = Number(window.localStorage.getItem(SPLIT_RATIO_KEY))
  if (Number.isFinite(saved) && saved >= 25 && saved <= 75) return saved
  return 50
}

const PANE_SPLIT_RATIO_KEY = 'gitseed.sessionDock.paneSplitRatio'

function initialPaneSplitRatio(): number {
  const saved = Number(window.localStorage.getItem(PANE_SPLIT_RATIO_KEY))
  if (Number.isFinite(saved) && saved >= 25 && saved <= 75) return saved
  return 50
}

function statusDot(item: SessionListItem | undefined): string {
  if (!item) return 'bg-zinc-400'
  if (item.status === 'starting') return 'bg-teal-400 animate-pulse'
  if (item.status === 'failed') return 'bg-rose-500'
  return item.is_running ? 'bg-emerald-500' : 'bg-zinc-400'
}

/**
 * Bottom dock for minimized sessions: slim chips that persist across pages; one or more
 * expand into a resizable drawer (supporting side-by-side split view for up to 3 sessions).
 * Terminals only connect while expanded, and the server keeps the process running.
 */
export const SessionDock: React.FC = () => {
  const { user } = useAuth()
  const queryClient = useQueryClient()
  const {
    items,
    expandedKeys,
    setExpanded,
    toggleSplit,
    collapsePane,
    collapseAll,
    undock,
    updateTitle,
    updatePane,
  } = useSessionDock()
  const { projects, agents, backends, activeView, activeDetailId, activeDetailTab, navigateToDetail } = useData()
  const [height, setHeight] = useState<number>(initialHeight)
  const [isMaximized, setIsMaximized] = useState<boolean>(false)
  const [splitRatio, setSplitRatio] = useState<number>(initialSplitRatio)
  const [paneSplitRatio, setPaneSplitRatio] = useState<number>(initialPaneSplitRatio)
  const [notice, setNotice] = useState<string | null>(null)
  const [editingKey, setEditingKey] = useState<string | null>(null)
  const [titleDraft, setTitleDraft] = useState<string>('')
  const [splitPickerOpen, setSplitPickerOpen] = useState(false)
  const [pushTarget, setPushTarget] = useState<DockedSession | null>(null)
  const [pushedSeedNotice, setPushedSeedNotice] = useState<{
    paneKey: string
    seedId: string
    seedNumber: number
    prUrl: string | null
  } | null>(null)
  // Sleeping agent sessions the user explicitly chose to wake (never woken just by expanding)
  const [resumed, setResumed] = useState<Set<string>>(() => new Set())
  // Docked sessions that have visited Code or Split (lazy-mounts Monaco once, then preserves drafts)
  const [mountedEditors, setMountedEditors] = useState<Set<string>>(() => new Set())
  const dragRef = useRef<{ startY: number; startH: number } | null>(null)
  const dragCleanupRef = useRef<(() => void) | null>(null)
  const colDragCleanupRef = useRef<(() => void) | null>(null)
  const innerSplitDragCleanupRef = useRef<(() => void) | null>(null)
  const panesContainerRef = useRef<HTMLDivElement | null>(null)
  const splitPickerRef = useRef<HTMLDivElement | null>(null)

  // The session whose own page is open is shown there, not duplicated in the dock
  const pageKey =
    activeView === VIEWS.SESSIONS && (activeDetailId === 'chat' || activeDetailId === 'terminal') && activeDetailTab
      ? dockKey(activeDetailId, activeDetailTab)
      : null

  const statuses = useQueries({
    queries: items.map((it) => ({
      queryKey: ['sessions', 'item', it.kind, it.id],
      queryFn: () => api.sessions.get(it.kind, it.id),
      refetchInterval: 15_000,
      retry: (count: number, err: unknown) => !(err instanceof ApiError && err.status === 404) && count < 2,
    })),
  })

  // Drop sessions that were deleted or (terminals) have ended; keep titles fresh
  useEffect(() => {
    items.forEach((it, idx) => {
      const q = statuses[idx]
      const key = dockKey(it.kind, it.id)
      if (q?.error instanceof ApiError && (q.error.status === 404 || q.error.status === 403)) {
        undock(key)
        setNotice(`“${it.title}” is no longer available`)
        return
      }
      const data = q?.data
      if (!data) return
      if (data.name && data.name !== it.title) updateTitle(key, data.name)
      const isActiveContainer =
        data.is_running && !INACTIVE_DOCK_STATUSES.has(data.status)
      // Awake again: a later sleep should ask before waking, so forget the resume request
      if (isActiveContainer)
        setResumed((s) => {
          if (!s.has(key)) return s
          const next = new Set(s)
          next.delete(key)
          return next
        })
    })
  }, [items, statuses, undock, updateTitle])

  useEffect(() => {
    if (!notice) return
    const t = window.setTimeout(() => setNotice(null), 4000)
    return () => window.clearTimeout(t)
  }, [notice])

  useEffect(() => {
    if (!splitPickerOpen) return
    const onDoc = (e: Event) => {
      const target = e.target as Node | null
      if (target && splitPickerRef.current && !splitPickerRef.current.contains(target)) {
        setSplitPickerOpen(false)
      }
    }
    document.addEventListener('pointerdown', onDoc, true)
    document.addEventListener('mousedown', onDoc, true)
    return () => {
      document.removeEventListener('pointerdown', onDoc, true)
      document.removeEventListener('mousedown', onDoc, true)
    }
  }, [splitPickerOpen])

  // Ctrl+` toggles the drawer (most recently docked session or collapses all open panes)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.ctrlKey && e.key === '`')) return
      const candidates = items.filter((i) => dockKey(i.kind, i.id) !== pageKey)
      if (candidates.length === 0) return
      e.preventDefault()
      const hasVisibleExpanded = candidates.some((i) =>
        expandedKeys.includes(dockKey(i.kind, i.id))
      )
      if (hasVisibleExpanded) {
        collapseAll()
      } else {
        const last = candidates[candidates.length - 1]
        setExpanded(dockKey(last.kind, last.id))
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [items, expandedKeys, pageKey, setExpanded, collapseAll])

  const onDragStart = useCallback(
    (e: React.MouseEvent) => {
      e.preventDefault()
      dragCleanupRef.current?.()
      const startH = isMaximized
        ? Math.max(MIN_HEIGHT, Math.round(window.innerHeight - 64))
        : height
      if (isMaximized) {
        setHeight(startH)
        setIsMaximized(false)
      }
      dragRef.current = { startY: e.clientY, startH }
      const onMove = (ev: MouseEvent) => {
        if (!dragRef.current) return
        const max = Math.round(window.innerHeight * 0.9)
        const next = Math.min(max, Math.max(MIN_HEIGHT, dragRef.current.startH + (dragRef.current.startY - ev.clientY)))
        setHeight(next)
      }
      const cleanup = () => {
        dragRef.current = null
        dragCleanupRef.current = null
        document.removeEventListener('mousemove', onMove)
        document.removeEventListener('mouseup', onUp)
        document.body.style.userSelect = ''
      }
      const onUp = () => {
        cleanup()
      }
      dragCleanupRef.current = cleanup
      document.body.style.userSelect = 'none'
      document.addEventListener('mousemove', onMove)
      document.addEventListener('mouseup', onUp)
    },
    [height, isMaximized]
  )

  const onColDragStart = useCallback((e: React.MouseEvent) => {
    e.preventDefault()
    colDragCleanupRef.current?.()
    const container = panesContainerRef.current
    if (!container) return
    const rect = container.getBoundingClientRect()
    if (rect.width <= 0) return

    const onMove = (ev: MouseEvent) => {
      const pct = ((ev.clientX - rect.left) / rect.width) * 100
      const clamped = Math.min(75, Math.max(25, Math.round(pct * 10) / 10))
      setSplitRatio(clamped)
    }
    const cleanup = () => {
      colDragCleanupRef.current = null
      document.removeEventListener('mousemove', onMove)
      document.removeEventListener('mouseup', onUp)
      document.body.style.userSelect = ''
    }
    const onUp = () => {
      cleanup()
    }
    colDragCleanupRef.current = cleanup
    document.body.style.userSelect = 'none'
    document.addEventListener('mousemove', onMove)
    document.addEventListener('mouseup', onUp)
  }, [])

  const onInnerSplitDragStart = useCallback((e: React.MouseEvent<HTMLDivElement>) => {
    e.preventDefault()
    innerSplitDragCleanupRef.current?.()
    const container = e.currentTarget.parentElement
    if (!container) return
    const rect = container.getBoundingClientRect()
    if (rect.width <= 0) return

    const onMove = (ev: MouseEvent) => {
      const pct = ((ev.clientX - rect.left) / rect.width) * 100
      const clamped = Math.min(75, Math.max(25, Math.round(pct * 10) / 10))
      setPaneSplitRatio(clamped)
    }
    const cleanup = () => {
      innerSplitDragCleanupRef.current = null
      document.removeEventListener('mousemove', onMove)
      document.removeEventListener('mouseup', onUp)
      document.body.style.userSelect = ''
    }
    const onUp = () => {
      cleanup()
    }
    innerSplitDragCleanupRef.current = cleanup
    document.body.style.userSelect = 'none'
    document.addEventListener('mousemove', onMove)
    document.addEventListener('mouseup', onUp)
  }, [])

  useEffect(() => {
    return () => {
      dragCleanupRef.current?.()
      colDragCleanupRef.current?.()
      innerSplitDragCleanupRef.current?.()
    }
  }, [])

  useEffect(() => {
    window.localStorage.setItem(HEIGHT_KEY, String(height))
  }, [height])

  useEffect(() => {
    window.localStorage.setItem(SPLIT_RATIO_KEY, String(splitRatio))
  }, [splitRatio])

  useEffect(() => {
    window.localStorage.setItem(PANE_SPLIT_RATIO_KEY, String(paneSplitRatio))
  }, [paneSplitRatio])

  const visible = items.filter((i) => dockKey(i.kind, i.id) !== pageKey)
  const expandedItems = expandedKeys
    .map((k) => visible.find((i) => dockKey(i.kind, i.id) === k))
    .filter((i): i is DockedSession => Boolean(i))
  const unexpandedItems = visible.filter((i) => !expandedItems.includes(i))

  const statusFor = (it: DockedSession) =>
    statuses[items.indexOf(it)]?.data as SessionListItem | undefined

  const workspaceFileQueries = useQueries({
    queries: expandedItems.map((it) => {
      const liveStatus = statusFor(it)
      const proj = projects.find((p) => p.id === it.projectId) || null
      const canContributePane = canStartSessions(user, proj)
      const isActivelyRunning = Boolean(
        liveStatus?.is_running && !INACTIVE_DOCK_STATUSES.has(liveStatus.status)
      )
      return {
        queryKey: ['sessionWorkspaceFiles', it.kind, it.projectId, it.id],
        queryFn: () =>
          api.projects.listSessionFiles(it.projectId, it.kind, it.id),
        enabled: canContributePane && isActivelyRunning,
        refetchInterval: isActivelyRunning ? 5_000 : false,
      }
    }),
  })

  useEffect(() => {
    if (expandedItems.length === 0) {
      dragCleanupRef.current?.()
      colDragCleanupRef.current?.()
      setSplitPickerOpen(false)
    }
  }, [expandedItems.length])

  useEffect(() => {
    const liveKeys = new Set(items.map((i) => dockKey(i.kind, i.id)))
    setMountedEditors((prev) => {
      let changed = false
      const next = new Set<string>()
      for (const k of prev) {
        if (liveKeys.has(k)) next.add(k)
        else changed = true
      }
      for (const it of expandedItems) {
        const p = it.pane || (it.title.startsWith('Editor ·') ? 'code' : 'terminal')
        if (p === 'code' || p === 'split') {
          const k = dockKey(it.kind, it.id)
          if (!next.has(k)) {
            next.add(k)
            changed = true
          }
        }
      }
      return changed ? next : prev
    })
  }, [items, expandedItems])

  if (visible.length === 0 && !notice) return null

  const resolvePane = (it: DockedSession): DockedPaneMode =>
    it.pane || (it.title.startsWith('Editor ·') ? 'code' : 'terminal')

  const selectDockPane = (it: DockedSession, pane: DockedPaneMode) => {
    const k = dockKey(it.kind, it.id)
    if (pane === 'code' || pane === 'split') {
      setMountedEditors((prev) => (prev.has(k) ? prev : new Set(prev).add(k)))
    }
    updatePane(k, pane)
  }

  const toggleDockPane = (it: DockedSession, target: 'terminal' | 'code') => {
    const k = dockKey(it.kind, it.id)
    const current = resolvePane(it)
    const hasTerminal = current === 'terminal' || current === 'split'
    const hasCode = current === 'code' || current === 'split'
    const nextTerminal = target === 'terminal' ? !hasTerminal : hasTerminal
    const nextCode = target === 'code' ? !hasCode : hasCode
    if (!nextTerminal && !nextCode) {
      collapsePane(k)
      return
    }
    const nextPane: DockedPaneMode =
      nextTerminal && nextCode ? 'split' : nextCode ? 'code' : 'terminal'
    selectDockPane(it, nextPane)
  }

  const openFull = (it: DockedSession) => {
    const pane = resolvePane(it)
    collapseAll()
    navigateToDetail(
      VIEWS.SESSIONS,
      it.kind,
      it.id,
      pane === 'code' || pane === 'split' ? { pane } : undefined
    )
  }

  const saveDockTitle = async (it: DockedSession) => {
    const k = dockKey(it.kind, it.id)
    const trimmed = titleDraft.trim()
    setEditingKey(null)
    if (!trimmed || trimmed === it.title) return
    updateTitle(k, trimmed)
    try {
      if (it.kind === 'chat') {
        await api.projects.updateAgentSession(it.projectId, it.id, { title: trimmed })
      } else {
        await api.projects.updateSandbox(it.projectId, it.id, { title: trimmed })
      }
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['sessions'] }),
        queryClient.invalidateQueries({ queryKey: ['sessions', 'item', it.kind, it.id] }),
      ])
    } catch (err) {
      updateTitle(k, it.title)
      setNotice(err instanceof Error ? err.message : 'Could not rename session')
    }
  }

  const isSplitMode = expandedItems.length > 1
  const safePushedPrUrl = safeExternalUrl(pushedSeedNotice?.prUrl)

  return (
    <div
      className={
        isMaximized && expandedItems.length > 0
          ? 'hidden md:flex flex-col absolute inset-0 z-30 bg-white/95 dark:bg-zinc-900 backdrop-blur'
          : 'hidden md:flex flex-col shrink-0 border-t border-zinc-200 dark:border-zinc-800 bg-white/95 dark:bg-zinc-900 backdrop-blur relative z-20'
      }
    >
      {pushTarget && (
        <SessionPushDialog
          projectId={pushTarget.projectId}
          kind={pushTarget.kind}
          sessionId={pushTarget.id}
          onClose={() => setPushTarget(null)}
          onPushed={async (result) => {
            const target = pushTarget
            setPushTarget(null)
            setPushedSeedNotice({
              paneKey: dockKey(target.kind, target.id),
              seedId: result.seed_id,
              seedNumber: result.seed_number,
              prUrl: result.pull_request_url,
            })
            await Promise.all([
              queryClient.invalidateQueries({
                queryKey: [
                  'sessionWorkspaceFiles',
                  target.kind,
                  target.projectId,
                  target.id,
                ],
              }),
              queryClient.invalidateQueries({ queryKey: ['sessions'] }),
              queryClient.invalidateQueries({ queryKey: queryKeys.seeds }),
            ])
          }}
        />
      )}

      {expandedItems.length > 0 && (
        <div
          className={isMaximized ? 'flex-1 min-h-0 flex flex-col' : 'flex flex-col'}
          style={isMaximized ? undefined : { height }}
        >
          <div
            onMouseDown={onDragStart}
            className="h-1.5 -mt-px cursor-row-resize hover:bg-teal-500/40 transition-colors shrink-0"
            title="Drag to resize height"
          />

          <div
            ref={panesContainerRef}
            className="flex-1 min-h-0 flex flex-row overflow-hidden"
          >
            {expandedItems.map((paneItem, paneIdx) => {
              const key = dockKey(paneItem.kind, paneItem.id)
              const liveStatus = statusFor(paneItem)
              const activePane = resolvePane(paneItem)
              const paneProject = projects.find((p) => p.id === paneItem.projectId) || null
              const canContributePane = canStartSessions(user, paneProject)
              const isPaneActivelyRunning = Boolean(
                liveStatus?.is_running &&
                  !INACTIVE_DOCK_STATUSES.has(liveStatus.status)
              )
              const changedFilesCount =
                workspaceFileQueries[paneIdx]?.data?.changed_files?.length ?? 0
              const hasPaneChanges = changedFilesCount > 0
              const isLastPane = paneIdx === expandedItems.length - 1
              const canAddSplit =
                isLastPane &&
                unexpandedItems.length > 0 &&
                expandedItems.length < MAX_SPLIT_PANES

              const widthStyle =
                expandedItems.length === 2
                  ? { width: `${paneIdx === 0 ? splitRatio : 100 - splitRatio}%` }
                  : undefined

              return (
                <React.Fragment key={key}>
                  {paneIdx > 0 && expandedItems.length === 2 && (
                    <div
                      onMouseDown={onColDragStart}
                      onDoubleClick={() => setSplitRatio(50)}
                      className="w-1.5 -mx-px cursor-col-resize bg-zinc-200/80 dark:bg-zinc-800 hover:bg-teal-500/50 transition-colors shrink-0 z-10"
                      title="Drag to resize split · Double-click to reset 50/50"
                    />
                  )}
                  {paneIdx > 0 && expandedItems.length !== 2 && (
                    <div className="w-px bg-zinc-200 dark:bg-zinc-800 shrink-0" />
                  )}

                  <div
                    style={widthStyle}
                    className={`flex flex-col min-w-0 min-h-0 ${
                      expandedItems.length === 2 ? 'shrink-0' : 'flex-1'
                    }`}
                  >
                    {/* Per-Pane Header */}
                    <div className="px-3 py-1.5 flex items-center justify-between gap-2 bg-zinc-50/90 dark:bg-zinc-900 border-b border-zinc-200/80 dark:border-zinc-800 shrink-0">
                      <div className="flex items-center gap-2 min-w-0 text-xs">
                        {isSplitMode && (
                          <span className="w-4 h-4 rounded bg-teal-500/15 border border-teal-500/30 text-xs font-mono font-bold text-teal-700 dark:text-teal-300 flex items-center justify-center shrink-0">
                            {paneIdx + 1}
                          </span>
                        )}
                        <span className={`w-2 h-2 rounded-full shrink-0 ${statusDot(liveStatus)}`} />
                        {editingKey === key ? (
                          <input
                            type="text"
                            autoFocus
                            value={titleDraft}
                            onChange={(e) => setTitleDraft(e.target.value)}
                            onBlur={() => void saveDockTitle(paneItem)}
                            onKeyDown={(e) => {
                              if (e.key === 'Enter') void saveDockTitle(paneItem)
                              if (e.key === 'Escape') setEditingKey(null)
                            }}
                            aria-label="Rename session"
                            className="px-1.5 py-0.5 text-xs font-semibold rounded-md bg-white dark:bg-zinc-950 border border-teal-500 text-zinc-900 dark:text-zinc-100 focus:outline-none min-w-[120px] max-w-[220px]"
                          />
                        ) : canContributePane ? (
                          <button
                            type="button"
                            onClick={() => {
                              setTitleDraft(paneItem.title)
                              setEditingKey(key)
                            }}
                            title="Click to rename session"
                            className="group inline-flex items-center gap-1 font-semibold text-zinc-900 dark:text-zinc-100 truncate hover:text-teal-700 dark:hover:text-teal-300 cursor-pointer min-w-0"
                          >
                            <span className="truncate">{paneItem.title}</span>
                            <Pencil
                              size={10}
                              className="opacity-0 group-hover:opacity-100 text-zinc-400 shrink-0 transition-opacity"
                            />
                          </button>
                        ) : (
                          <span className="font-semibold text-zinc-900 dark:text-zinc-100 truncate">
                            {paneItem.title}
                          </span>
                        )}
                        {liveStatus?.project_name && (
                          <span className="text-zinc-500 dark:text-zinc-400 truncate hidden sm:inline">
                            · {liveStatus.project_name}
                          </span>
                        )}
                        {paneItem.kind === 'chat' && liveStatus?.context_window && (
                          <ContextWindowBadge
                            contextWindow={liveStatus.context_window}
                            variant="inline"
                          />
                        )}
                        {liveStatus?.is_running && (
                          <div className="ml-1 inline-flex items-center gap-1 shrink-0">
                            {(['terminal', 'code'] as const).map((p) => {
                              const isOn =
                                p === 'terminal'
                                  ? activePane === 'terminal' || activePane === 'split'
                                  : activePane === 'code' || activePane === 'split'
                              const isOnlyActive =
                                isOn && activePane !== 'split'
                              const label = p === 'code' ? 'Code' : 'Terminal'
                              return (
                                <button
                                  key={p}
                                  type="button"
                                  aria-pressed={isOn}
                                  onClick={() => toggleDockPane(paneItem, p)}
                                  title={
                                    isOnlyActive
                                      ? `Hide ${label} (minimizes dock)`
                                      : isOn
                                        ? `Hide ${label}`
                                        : `Show ${label} side-by-side`
                                  }
                                  className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-md border text-xs font-semibold transition cursor-pointer ${
                                    isOn
                                      ? 'bg-teal-500/12 dark:bg-teal-500/15 border-teal-500/35 text-teal-700 dark:text-teal-300'
                                      : 'bg-zinc-100/80 dark:bg-zinc-900 border-zinc-200 dark:border-zinc-800 text-zinc-500 hover:text-zinc-800 dark:hover:text-zinc-200'
                                  }`}
                                >
                                  {p === 'terminal' ? (
                                    <Terminal size={11} />
                                  ) : (
                                    <Code2 size={11} />
                                  )}
                                  <span>{label}</span>
                                </button>
                              )
                            })}
                          </div>
                        )}
                      </div>

                      <div className="flex items-center gap-1 shrink-0">
                        {canContributePane && isPaneActivelyRunning && (
                          <Tooltip
                            content={
                              hasPaneChanges
                                ? `Push ${changedFilesCount} changed file${changedFilesCount === 1 ? '' : 's'} to the pipeline`
                                : 'No changes to push yet'
                            }
                          >
                            <span className="inline-flex">
                              <button
                                type="button"
                                disabled={!hasPaneChanges}
                                onClick={() => setPushTarget(paneItem)}
                                aria-label="Push to pipeline"
                                className={`inline-flex items-center gap-1 px-2 py-1 rounded-md text-xs font-semibold transition ${
                                  hasPaneChanges
                                    ? 'bg-teal-600 hover:bg-teal-500 text-white shadow-2xs cursor-pointer'
                                    : 'text-zinc-400 dark:text-zinc-600 bg-zinc-100/70 dark:bg-zinc-900/60 border border-zinc-200/70 dark:border-zinc-800/80 cursor-not-allowed'
                                }`}
                              >
                                <Sprout size={12} />
                                <span
                                  className={
                                    isSplitMode
                                      ? 'hidden xl:inline'
                                      : 'hidden sm:inline'
                                  }
                                >
                                  Push to pipeline
                                </span>
                                {hasPaneChanges && (
                                  <span className="px-1.5 rounded-full bg-white/20 text-xs font-mono">
                                    {changedFilesCount}
                                  </span>
                                )}
                              </button>
                            </span>
                          </Tooltip>
                        )}
                        {canAddSplit && (
                          <div ref={splitPickerRef} className="relative flex">
                            <button
                              type="button"
                              onClick={() => {
                                setSplitPickerOpen((v) => !v)
                              }}
                              title="Open another docked session side-by-side, or toggle Terminal + Code split"
                              className="inline-flex items-center gap-1 px-2 py-1 rounded-md text-xs font-semibold text-teal-700 dark:text-teal-300 hover:bg-teal-500/10 cursor-pointer"
                            >
                              <Columns2 size={13} />
                              <span className="hidden lg:inline">Side-by-side</span>
                            </button>
                            {splitPickerOpen && (
                              <div className="absolute right-0 top-full mt-1.5 z-50 w-64 p-1 rounded-xl border border-zinc-200 dark:border-zinc-700 bg-white dark:bg-zinc-900 shadow-lg text-xs">
                                {liveStatus?.is_running && (
                                  <>
                                    <div className="px-2.5 py-1.5 text-xs font-semibold text-zinc-400">
                                      This session container
                                    </div>
                                    <button
                                      type="button"
                                      onClick={() => {
                                        setSplitPickerOpen(false)
                                        selectDockPane(
                                          paneItem,
                                          activePane === 'split' ? 'terminal' : 'split'
                                        )
                                      }}
                                      className="w-full flex items-center gap-2 px-2.5 py-2 rounded-lg hover:bg-zinc-100 dark:hover:bg-zinc-800 cursor-pointer text-left"
                                    >
                                      <Code2 size={12} className="text-teal-600 dark:text-teal-400 shrink-0" />
                                      <span className="font-medium text-zinc-900 dark:text-zinc-100 truncate">
                                        {activePane === 'split'
                                          ? 'Exit Terminal + Code split'
                                          : 'Terminal + Code / Diff'}
                                      </span>
                                    </button>
                                    <div className="my-1 border-t border-zinc-100 dark:border-zinc-800" />
                                  </>
                                )}
                                <div className="px-2.5 py-1.5 text-xs font-semibold text-zinc-400">
                                  Another docked session
                                </div>
                                {unexpandedItems.map((cand) => {
                                  const candKey = dockKey(cand.kind, cand.id)
                                  return (
                                    <button
                                      key={candKey}
                                      type="button"
                                      onClick={() => {
                                        setSplitPickerOpen(false)
                                        toggleSplit(candKey)
                                      }}
                                      className="w-full flex items-center gap-2 px-2.5 py-2 rounded-lg hover:bg-zinc-100 dark:hover:bg-zinc-800 cursor-pointer text-left"
                                    >
                                      <Columns2 size={12} className="text-teal-600 dark:text-teal-400 shrink-0" />
                                      <span className="font-medium text-zinc-900 dark:text-zinc-100 truncate">
                                        {cand.title}
                                      </span>
                                    </button>
                                  )
                                })}
                              </div>
                            )}
                          </div>
                        )}
                        <DockIconButton title="Open full page" onClick={() => openFull(paneItem)}>
                          <ExternalLink size={13} />
                        </DockIconButton>
                        {isLastPane && (
                          <DockIconButton
                            title={isMaximized ? 'Restore dock height' : 'Maximize dock height'}
                            onClick={() => setIsMaximized((v) => !v)}
                          >
                            {isMaximized ? <Minimize2 size={13} /> : <Maximize2 size={13} />}
                          </DockIconButton>
                        )}
                        <DockIconButton
                          title={isSplitMode ? 'Collapse this pane' : 'Collapse (Ctrl+`)'}
                          onClick={() => collapsePane(key)}
                        >
                          <ChevronDown size={14} />
                        </DockIconButton>
                        <DockCloseMenu
                          item={paneItem}
                          running={!!liveStatus?.is_running}
                          canManage={canContributePane}
                          placement="below"
                          onRemove={() => undock(key)}
                          onStopped={() => {
                            undock(key)
                            setNotice(`Stopped “${paneItem.title}”`)
                          }}
                          onDeleted={() => {
                            undock(key)
                            setNotice(`Deleted “${paneItem.title}”`)
                          }}
                          onError={setNotice}
                        />
                      </div>
                    </div>

                    {pushedSeedNotice && pushedSeedNotice.paneKey === key && (
                      <div className="px-3 py-1.5 text-xs bg-emerald-500/10 text-emerald-800 dark:text-emerald-300 border-b border-emerald-500/20 flex items-center justify-between gap-2 shrink-0">
                        <span className="flex items-center gap-1.5 flex-wrap">
                          <CheckCircle2 size={13} className="shrink-0" />
                          <span>
                            Pushed. Seed #{pushedSeedNotice.seedNumber} is queued for Review.
                          </span>
                          <button
                            type="button"
                            onClick={() =>
                              navigateToDetail(VIEWS.SEEDS, pushedSeedNotice.seedId)
                            }
                            className="font-semibold underline cursor-pointer"
                          >
                            Open seed
                          </button>
                          {safePushedPrUrl && (
                            <a
                              href={safePushedPrUrl}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="font-semibold underline"
                            >
                              View PR
                            </a>
                          )}
                        </span>
                        <button
                          type="button"
                          onClick={() => setPushedSeedNotice(null)}
                          className="text-emerald-700 dark:text-emerald-300 hover:opacity-80 cursor-pointer"
                          aria-label="Dismiss push notice"
                        >
                          <X size={13} />
                        </button>
                      </div>
                    )}

                    {/* Per-Pane Body */}
                    {liveStatus &&
                    !liveStatus.is_running &&
                    !resumed.has(key) ? (
                      <SessionResumePrompt
                        agentHandle={paneItem.kind === 'chat' ? paneItem.agentHandle : null}
                        onResume={() => {
                          if (paneItem.kind === 'terminal') {
                            void (async () => {
                              try {
                                await api.projects.resumeSandbox(paneItem.projectId, paneItem.id)
                                await Promise.all([
                                  queryClient.invalidateQueries({
                                    queryKey: ['sessions', 'item', paneItem.kind, paneItem.id],
                                  }),
                                  queryClient.invalidateQueries({ queryKey: ['sessions'] }),
                                ])
                                setResumed((s) => new Set(s).add(key))
                              } catch (err) {
                                setNotice(
                                  err instanceof Error
                                    ? err.message
                                    : 'Could not resume terminal session'
                                )
                              }
                            })()
                          } else {
                            setResumed((s) => new Set(s).add(key))
                          }
                        }}
                        className="flex-1 min-h-0"
                      />
                    ) : liveStatus ? (
                      <div className="flex-1 min-h-0 flex flex-row overflow-hidden">
                        <div
                          style={
                            activePane === 'split' && liveStatus.is_running
                              ? { width: `${paneSplitRatio}%` }
                              : undefined
                          }
                          className={
                            activePane === 'code' &&
                            !(paneItem.kind === 'chat' && !liveStatus.is_running && resumed.has(key))
                              ? 'hidden'
                              : activePane === 'split' && liveStatus.is_running
                                ? 'min-w-0 min-h-0 flex flex-col shrink-0'
                                : 'flex-1 min-w-0 min-h-0 flex flex-col'
                          }
                        >
                          <SessionTerminal
                            key={key}
                            url={api.projects.sessionPtyUrl(paneItem.projectId, paneItem.kind, paneItem.id)}
                            connectingLabel={
                              paneItem.kind === 'chat' && paneItem.agentHandle
                                ? `Resuming @${paneItem.agentHandle}…`
                                : undefined
                            }
                            className="flex-1 min-h-0"
                          />
                        </div>
                        {activePane === 'split' && liveStatus.is_running && (
                          <div
                            onMouseDown={onInnerSplitDragStart}
                            onDoubleClick={() => setPaneSplitRatio(50)}
                            className="w-1.5 -mx-px cursor-col-resize bg-zinc-200/80 dark:bg-zinc-800 hover:bg-teal-500/50 transition-colors shrink-0 z-10"
                            title="Drag to resize Terminal / Code split · Double-click to reset 50/50"
                          />
                        )}
                        {liveStatus.is_running &&
                          (activePane === 'code' ||
                            activePane === 'split' ||
                            mountedEditors.has(key)) && (
                            <div
                              className={
                                activePane === 'code' || activePane === 'split'
                                  ? 'flex-1 min-w-0 min-h-0 flex flex-col'
                                  : 'hidden'
                              }
                            >
                              <SessionEditorPane
                                key={`editor-${key}`}
                                projectId={paneItem.projectId}
                                kind={paneItem.kind}
                                sessionId={paneItem.id}
                                canContribute={canContributePane}
                                isAgentBusy={
                                  paneItem.kind === 'chat' &&
                                  (liveStatus.status === 'running_turn' ||
                                    liveStatus.status === 'starting')
                                }
                                agentHandle={paneItem.agentHandle}
                                preferDiffOnInitialChange={activePane === 'split'}
                                onOpenPush={() => setPushTarget(paneItem)}
                                className="flex-1 min-w-0 min-h-0"
                              />
                            </div>
                          )}
                      </div>
                    ) : (
                      <div className="flex-1 min-h-0 bg-zinc-950" />
                    )}
                  </div>
                </React.Fragment>
              )
            })}
          </div>
        </div>
      )}

      {/* No overflow clipping here: the close menu pops up above the chips */}
      <div className="h-9 px-2 flex items-center gap-1.5 min-w-0">
        {visible.map((it) => {
          const key = dockKey(it.kind, it.id)
          const splitIndex = expandedItems.findIndex((e) => dockKey(e.kind, e.id) === key)
          const isOpen = splitIndex !== -1
          const itemPane = resolvePane(it)
          const liveItem = statusFor(it)
          const matchedAgent =
            it.kind === 'chat'
              ? agents.find(
                  (a) =>
                    (it.agentHandle && a.handle.toLowerCase() === it.agentHandle.toLowerCase()) ||
                    (liveItem?.agent_handle && a.handle.toLowerCase() === liveItem.agent_handle.toLowerCase())
                ) || null
              : null
          const canToggleSplit =
            !isOpen &&
            expandedItems.length > 0 &&
            expandedItems.length < MAX_SPLIT_PANES

          return (
            <div
              key={key}
              className={`group shrink-0 max-w-[280px] h-7 pl-2 pr-1 flex items-center gap-1 rounded-lg border text-xs transition ${
                isOpen
                  ? 'border-teal-500/50 bg-teal-500/10 text-teal-800 dark:text-teal-200'
                  : 'border-zinc-200 dark:border-zinc-800 text-zinc-700 dark:text-zinc-300 hover:bg-zinc-100 dark:hover:bg-zinc-900'
              }`}
            >
              <button
                type="button"
                onClick={(e) => {
                  if (e.shiftKey || e.metaKey || e.ctrlKey) {
                    toggleSplit(key)
                    return
                  }
                  if (isOpen) {
                    collapsePane(key)
                  } else {
                    setExpanded(key)
                  }
                }}
                className="flex items-center gap-1.5 min-w-0 cursor-pointer"
                title={
                  isOpen
                    ? 'Collapse pane'
                    : expandedItems.length > 0
                      ? 'Switch to session (Shift+Click to open side-by-side)'
                      : 'Expand session'
                }
              >
                {isSplitMode && isOpen && (
                  <span className="w-3.5 h-3.5 rounded bg-teal-500/20 text-xs font-mono font-bold text-teal-700 dark:text-teal-300 flex items-center justify-center shrink-0">
                    {splitIndex + 1}
                  </span>
                )}
                <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${statusDot(liveItem)}`} />
                {it.kind === 'chat' ? (
                  matchedAgent ? (
                    <AgentProviderIcon agent={matchedAgent} backends={backends} size={12} />
                  ) : (
                    <Bot size={12} className="shrink-0" />
                  )
                ) : itemPane === 'code' ? (
                  <Code2 size={12} className="shrink-0" />
                ) : (
                  <Terminal size={12} className="shrink-0" />
                )}
                <span className="truncate font-medium">{it.title}</span>
                {isOpen ? (
                  <ChevronDown size={12} className="shrink-0 opacity-60" />
                ) : (
                  <ChevronUp size={12} className="shrink-0 opacity-60" />
                )}
              </button>

              {canToggleSplit && (
                <button
                  type="button"
                  onClick={() => toggleSplit(key)}
                  title="Open side-by-side"
                  aria-label={`Open ${it.title} side-by-side`}
                  className="p-1 rounded-md text-zinc-400 hover:text-teal-600 dark:hover:text-teal-300 hover:bg-teal-500/10 cursor-pointer shrink-0"
                >
                  <Columns2 size={11} />
                </button>
              )}

              <DockCloseMenu
                item={it}
                running={!!statusFor(it)?.is_running}
                canManage={canStartSessions(
                  user,
                  projects.find((p) => p.id === it.projectId) || null
                )}
                placement="above"
                size={11}
                onRemove={() => undock(key)}
                onStopped={() => {
                  undock(key)
                  setNotice(`Stopped “${it.title}”`)
                }}
                onDeleted={() => {
                  undock(key)
                  setNotice(`Deleted “${it.title}”`)
                }}
                onError={setNotice}
              />
            </div>
          )
        })}

        {isSplitMode && (
          <button
            type="button"
            onClick={collapseAll}
            title="Collapse all split panes (Ctrl+`)"
            className="ml-1 px-2 py-1 rounded-md text-xs font-semibold text-zinc-500 hover:text-zinc-900 dark:text-zinc-400 dark:hover:text-zinc-100 hover:bg-zinc-100 dark:hover:bg-zinc-900 cursor-pointer shrink-0"
          >
            Collapse all
          </button>
        )}

        {notice && (
          <span className="ml-auto pr-2 text-xs text-zinc-500 dark:text-zinc-400 shrink-0">
            {notice}
          </span>
        )}
      </div>
    </div>
  )
}

/**
 * × on a docked session: choose between removing from dock, stopping (while running),
 * or permanently deleting the session (with inline confirmation).
 */
const DockCloseMenu: React.FC<{
  item: DockedSession
  running: boolean
  canManage: boolean
  placement: 'above' | 'below'
  size?: number
  onRemove: () => void
  onStopped: () => void
  onDeleted: () => void
  onError: (message: string) => void
}> = ({
  item,
  running,
  canManage,
  placement,
  size = 14,
  onRemove,
  onStopped,
  onDeleted,
  onError,
}) => {
  const queryClient = useQueryClient()
  const [open, setOpen] = useState(false)
  const [stopping, setStopping] = useState(false)
  const [confirmingDelete, setConfirmingDelete] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const rootRef = useRef<HTMLDivElement | null>(null)

  useEffect(() => {
    if (!open) {
      setConfirmingDelete(false)
      return
    }
    const onDoc = (e: Event) => {
      const target = e.target as Node | null
      if (target && rootRef.current && !rootRef.current.contains(target)) setOpen(false)
    }
    const onEsc = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.stopPropagation()
        setOpen(false)
      }
    }
    document.addEventListener('pointerdown', onDoc, true)
    document.addEventListener('mousedown', onDoc, true)
    document.addEventListener('keydown', onEsc)
    return () => {
      document.removeEventListener('pointerdown', onDoc, true)
      document.removeEventListener('mousedown', onDoc, true)
      document.removeEventListener('keydown', onEsc)
    }
  }, [open])

  const stop = async () => {
    setStopping(true)
    try {
      if (item.kind === 'chat') await api.projects.stopAgentSession(item.projectId, item.id)
      else await api.projects.stopSandbox(item.projectId, item.id)
      await queryClient.invalidateQueries({ queryKey: ['sessions'] })
      onStopped()
    } catch (err) {
      onError(err instanceof Error ? err.message : 'Could not stop session')
    } finally {
      setStopping(false)
      setOpen(false)
    }
  }

  const removePermanently = async () => {
    setDeleting(true)
    try {
      if (item.kind === 'chat') await api.projects.deleteAgentSession(item.projectId, item.id)
      else await api.projects.deleteSandbox(item.projectId, item.id)
      await queryClient.invalidateQueries({ queryKey: ['sessions'] })
      onDeleted()
    } catch (err) {
      onError(err instanceof Error ? err.message : 'Could not delete session')
    } finally {
      setDeleting(false)
      setConfirmingDelete(false)
      setOpen(false)
    }
  }

  const hasMenu = running || canManage

  return (
    <div ref={rootRef} className="relative flex">
      <button
        type="button"
        onClick={() => (hasMenu ? setOpen((v) => !v) : onRemove())}
        title={hasMenu ? 'Close or delete…' : 'Remove from dock'}
        className="p-1 rounded-md text-zinc-500 hover:text-zinc-900 dark:hover:text-zinc-100 hover:bg-zinc-200 dark:hover:bg-zinc-800 cursor-pointer"
      >
        <X size={size} />
      </button>
      {open && (
        <div
          className={`absolute z-50 w-60 p-1 rounded-xl border border-zinc-200 dark:border-zinc-700 bg-white dark:bg-zinc-900 shadow-lg text-xs ${
            placement === 'above' ? 'left-0 bottom-full mb-1.5' : 'right-0 top-full mt-1.5'
          }`}
        >
          <button
            type="button"
            onClick={() => {
              setOpen(false)
              onRemove()
            }}
            className="w-full flex flex-col items-start px-2.5 py-2 rounded-lg hover:bg-zinc-100 dark:hover:bg-zinc-800 cursor-pointer text-left"
          >
            <span className="font-semibold text-zinc-900 dark:text-zinc-100">Remove from dock</span>
            <span className="text-xs text-zinc-500 dark:text-zinc-400">
              {running
                ? 'Keeps running; reopen it from Sessions'
                : 'Hides from dock; stays in Sessions'}
            </span>
          </button>
          {running && canManage && (
            <button
              type="button"
              disabled={stopping || deleting}
              onClick={() => void stop()}
              className="w-full flex flex-col items-start px-2.5 py-2 rounded-lg hover:bg-amber-500/10 cursor-pointer text-left disabled:opacity-60"
            >
              <span className="font-semibold text-amber-600 dark:text-amber-400 inline-flex items-center gap-1.5">
                {stopping ? <Loader2 size={12} className="animate-spin" /> : <Square size={11} />}
                {stopping ? 'Stopping…' : 'Stop session'}
              </span>
              <span className="text-xs text-zinc-500 dark:text-zinc-400">
                {item.kind === 'chat'
                  ? 'Ends the agent and puts the workspace to sleep'
                  : 'Puts the terminal to sleep (resumable)'}
              </span>
            </button>
          )}
          {canManage && (
            <>
              <div className="my-1 border-t border-zinc-100 dark:border-zinc-800" />
              {confirmingDelete ? (
                <div className="p-2 rounded-lg bg-rose-500/10 border border-rose-500/30 flex flex-col gap-2">
                  <span className="text-rose-800 dark:text-rose-200 leading-snug">
                    Delete this session, its container, transcript and artifacts?
                  </span>
                  <div className="flex gap-1.5">
                    <button
                      type="button"
                      disabled={deleting}
                      onClick={() => void removePermanently()}
                      className="flex-1 px-2 py-1 rounded-md bg-rose-600 hover:bg-rose-500 text-white font-semibold cursor-pointer disabled:opacity-60 inline-flex items-center justify-center gap-1"
                    >
                      {deleting && <Loader2 size={11} className="animate-spin" />}
                      {deleting ? 'Deleting…' : 'Delete'}
                    </button>
                    <button
                      type="button"
                      disabled={deleting}
                      onClick={() => setConfirmingDelete(false)}
                      className="flex-1 px-2 py-1 rounded-md border border-zinc-300 dark:border-zinc-700 text-zinc-700 dark:text-zinc-300 font-semibold cursor-pointer"
                    >
                      Cancel
                    </button>
                  </div>
                </div>
              ) : (
                <button
                  type="button"
                  disabled={stopping}
                  onClick={() => setConfirmingDelete(true)}
                  className="w-full flex flex-col items-start px-2.5 py-2 rounded-lg hover:bg-rose-500/10 cursor-pointer text-left disabled:opacity-60"
                >
                  <span className="font-semibold text-rose-600 dark:text-rose-400 inline-flex items-center gap-1.5">
                    <Trash2 size={11} />
                    <span>Delete session…</span>
                  </span>
                  <span className="text-xs text-zinc-500 dark:text-zinc-400">
                    Permanently removes container &amp; history
                  </span>
                </button>
              )}
            </>
          )}
        </div>
      )}
    </div>
  )
}

const DockIconButton: React.FC<{ title: string; onClick: () => void; children: React.ReactNode }> = ({
  title,
  onClick,
  children,
}) => (
  <button
    type="button"
    title={title}
    onClick={onClick}
    className="p-1.5 rounded-md text-zinc-500 hover:text-zinc-900 dark:hover:text-zinc-100 hover:bg-zinc-100 dark:hover:bg-zinc-800 cursor-pointer"
  >
    {children}
  </button>
)
