import { useEffect, useRef } from 'react'

/**
 * Runs `onInit` once per `(isOpen, sessionKey)` session so background polling,
 * SSE cache invalidations, and window-focus refetches never overwrite unsaved
 * form edits while a modal or drawer remains open.
 */
export function useModalSessionInit(
  isOpen: boolean,
  sessionKey: string | null,
  onInit: () => void,
  onCloseReset?: () => void
): void {
  const initializedKeyRef = useRef<string | null>(null)
  const onInitRef = useRef(onInit)
  onInitRef.current = onInit
  const onCloseResetRef = useRef(onCloseReset)
  onCloseResetRef.current = onCloseReset

  useEffect(() => {
    if (!isOpen || sessionKey === null) {
      if (!isOpen && initializedKeyRef.current !== null) {
        onCloseResetRef.current?.()
      }
      if (!isOpen) {
        initializedKeyRef.current = null
      }
      return
    }
    if (initializedKeyRef.current === sessionKey) {
      return
    }
    initializedKeyRef.current = sessionKey
    onInitRef.current()
  }, [isOpen, sessionKey])
}

