import React, { useEffect, useRef } from 'react'
import { createPortal } from 'react-dom'

export interface SlideOverDrawerProps {
  isOpen: boolean
  onClose: () => void
  titleId: string
  isCloseDisabled?: boolean
  maxWidthClass?: string
  children: React.ReactNode
}

const FOCUSABLE_SELECTOR =
  'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'

export const SlideOverDrawer: React.FC<SlideOverDrawerProps> = ({
  isOpen,
  onClose,
  titleId,
  isCloseDisabled = false,
  maxWidthClass = 'max-w-xl',
  children,
}) => {
  const panelRef = useRef<HTMLElement | null>(null)
  const previousFocusRef = useRef<HTMLElement | null>(null)
  const onCloseRef = useRef(onClose)
  onCloseRef.current = onClose
  const isCloseDisabledRef = useRef(isCloseDisabled)
  isCloseDisabledRef.current = isCloseDisabled

  useEffect(() => {
    if (!isOpen || typeof document === 'undefined') return

    previousFocusRef.current =
      document.activeElement instanceof HTMLElement ? document.activeElement : null

    const panel = panelRef.current
    if (panel && !panel.contains(document.activeElement)) {
      const firstFocusable =
        typeof panel.querySelector === 'function'
          ? panel.querySelector<HTMLElement>(FOCUSABLE_SELECTOR)
          : null
      if (firstFocusable && typeof firstFocusable.focus === 'function') {
        firstFocusable.focus()
      } else if (typeof panel.focus === 'function') {
        panel.focus()
      }
    }

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (isCloseDisabledRef.current) return
        // Do not dismiss the drawer if another dialog (HeroUI Modal/ConfirmDialog or custom
        // modal/command palette) is stacked above it. React Aria marks background DOM `inert`
        // or `aria-hidden="true"` and omits `aria-modal`, so check both.
        const panelEl = panelRef.current
        if (panelEl) {
          if (
            typeof panelEl.closest === 'function' &&
            panelEl.closest('[aria-hidden="true"], [inert]')
          ) {
            return
          }
          const openDialogs = document.querySelectorAll('[role="dialog"], [role="alertdialog"]')
          if (openDialogs.length > 0) {
            const topDialog = openDialogs[openDialogs.length - 1]
            if (topDialog !== panelEl && !panelEl.contains(topDialog)) {
              return
            }
          }
        }
        e.stopPropagation()
        onCloseRef.current()
        return
      }
      if (e.key === 'Tab' && panelRef.current && typeof panelRef.current.querySelectorAll === 'function') {
        const focusables = Array.from(
          panelRef.current.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)
        )
        if (focusables.length === 0) {
          e.preventDefault()
          return
        }
        const first = focusables[0]
        const last = focusables[focusables.length - 1]
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault()
          last.focus()
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault()
          first.focus()
        }
      }
    }

    window.addEventListener('keydown', handleKeyDown)
    return () => {
      window.removeEventListener('keydown', handleKeyDown)
      const prev = previousFocusRef.current
      previousFocusRef.current = null
      if (prev && typeof prev.focus === 'function') {
        try {
          prev.focus()
        } catch {
          // Ignore detached focus target
        }
      }
    }
  }, [isOpen])

  if (!isOpen) return null

  const overlay = (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-black/50 backdrop-blur-xs transition-opacity"
      onClick={() => {
        if (!isCloseDisabled) {
          onClose()
        }
      }}
    >
      <aside
        ref={panelRef}
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        className={`relative z-50 w-full ${maxWidthClass} bg-white dark:bg-zinc-900 border-l border-zinc-200 dark:border-zinc-700/80 h-full flex flex-col shadow-2xl overflow-hidden focus:outline-none`}
        onClick={(e) => e.stopPropagation()}
      >
        {children}
      </aside>
    </div>
  )

  const canPortal =
    typeof document !== 'undefined' &&
    Boolean(document.body) &&
    typeof (document.body as unknown as { nodeType?: unknown }).nodeType === 'number'

  return canPortal ? createPortal(overlay, document.body) : overlay
}

