import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'

const useIsomorphicLayoutEffect =
  typeof HTMLElement !== 'undefined' ? useLayoutEffect : useEffect

export const DEFAULT_UNPIN_THRESHOLD_PX = 40
export const DEFAULT_REPIN_THRESHOLD_PX = 24

export interface ScrollMetricsSnapshot {
  scrollTop: number
  scrollHeight: number
  clientHeight: number
}

export interface PinScrollTransition {
  nextPinned: boolean
  clearNewOutput: boolean
}

/**
 * Pure threshold state-machine helper for auto-tail pin/unpin transitions on user scroll.
 */
export function computeNextPinStateOnScroll(
  metrics: ScrollMetricsSnapshot,
  currentlyPinned: boolean,
  unpinThresholdPx: number = DEFAULT_UNPIN_THRESHOLD_PX,
  repinThresholdPx: number = DEFAULT_REPIN_THRESHOLD_PX
): PinScrollTransition {
  const distanceFromBottom = Math.max(
    0,
    metrics.scrollHeight - metrics.scrollTop - metrics.clientHeight
  )
  if (currentlyPinned && distanceFromBottom > unpinThresholdPx) {
    return { nextPinned: false, clearNewOutput: false }
  }
  if (!currentlyPinned && distanceFromBottom <= repinThresholdPx) {
    return { nextPinned: true, clearNewOutput: true }
  }
  return { nextPinned: currentlyPinned, clearNewOutput: false }
}

export interface UseAutoTailScrollOptions {
  /** Monotonic/changing key representing rendered log content (e.g. log string + view mode). */
  contentKey: string
  /** True while the run is actively streaming (`starting` or `running`). */
  isLive: boolean
  /** Reset key when switching to a different run ID in a single inspector pane. */
  resetKey?: string | null
  /** Distance from bottom (px) above which a user scroll auto-unpins. Default: 40. */
  unpinThresholdPx?: number
  /** Distance from bottom (px) within which a user scroll auto-repins. Default: 24. */
  repinThresholdPx?: number
}

export interface UseAutoTailScrollResult {
  containerRef: (node: HTMLElement | null) => void
  handleScroll: () => void
  isPinned: boolean
  hasNewOutput: boolean
  pinToBottom: () => void
  unpin: () => void
  togglePin: () => void
}

/**
 * Keeps a live log container pinned to the bottom as new output arrives (via SSE or polling),
 * automatically unpinning when the user scrolls up and re-pinning near the bottom or on click.
 */
export function useAutoTailScroll({
  contentKey,
  isLive,
  resetKey = null,
  unpinThresholdPx = DEFAULT_UNPIN_THRESHOLD_PX,
  repinThresholdPx = DEFAULT_REPIN_THRESHOLD_PX,
}: UseAutoTailScrollOptions): UseAutoTailScrollResult {
  const [isPinned, setIsPinned] = useState<boolean>(isLive)
  const [hasNewOutput, setHasNewOutput] = useState<boolean>(false)

  const elementRef = useRef<HTMLElement | null>(null)
  const programmaticUntilRef = useRef<number>(0)
  const prevContentKeyRef = useRef<string>(contentKey)
  const prevIsLiveRef = useRef<boolean>(isLive)
  const prevResetKeyRef = useRef<string | null>(resetKey)

  const scrollElementToBottom = useCallback((el: HTMLElement | null) => {
    if (!el) return
    programmaticUntilRef.current = Date.now() + 80
    el.scrollTop = el.scrollHeight
  }, [])

  const containerRef = useCallback(
    (node: HTMLElement | null) => {
      elementRef.current = node
      if (node && isPinned) {
        scrollElementToBottom(node)
      }
    },
    [isPinned, scrollElementToBottom]
  )

  // Reset pin state when switching runs or when a run transitions into live execution
  useEffect(() => {
    const resetChanged = prevResetKeyRef.current !== resetKey
    const becameLive = !prevIsLiveRef.current && isLive
    prevResetKeyRef.current = resetKey
    prevIsLiveRef.current = isLive

    if (resetChanged) {
      setIsPinned(isLive)
      setHasNewOutput(false)
      prevContentKeyRef.current = contentKey
      if (isLive) {
        scrollElementToBottom(elementRef.current)
      }
    } else if (becameLive) {
      setIsPinned(true)
      setHasNewOutput(false)
      scrollElementToBottom(elementRef.current)
    }
  }, [resetKey, isLive, contentKey, scrollElementToBottom])

  // Synchronously pin to bottom right after React commits new log DOM nodes
  useIsomorphicLayoutEffect(() => {
    const contentChanged = prevContentKeyRef.current !== contentKey
    prevContentKeyRef.current = contentKey

    if (isPinned) {
      scrollElementToBottom(elementRef.current)
      if (hasNewOutput) {
        setHasNewOutput(false)
      }
    } else if (contentChanged && contentKey.length > 0) {
      setHasNewOutput(true)
    }
  }, [contentKey, isPinned, hasNewOutput, scrollElementToBottom])

  const handleScroll = useCallback(() => {
    const el = elementRef.current
    if (!el) return
    if (Date.now() < programmaticUntilRef.current) return

    const { nextPinned, clearNewOutput } = computeNextPinStateOnScroll(
      {
        scrollTop: el.scrollTop,
        scrollHeight: el.scrollHeight,
        clientHeight: el.clientHeight,
      },
      isPinned,
      unpinThresholdPx,
      repinThresholdPx
    )
    if (nextPinned !== isPinned) {
      setIsPinned(nextPinned)
    }
    if (clearNewOutput) {
      setHasNewOutput(false)
    }
  }, [isPinned, unpinThresholdPx, repinThresholdPx])

  const pinToBottom = useCallback(() => {
    setIsPinned(true)
    setHasNewOutput(false)
    scrollElementToBottom(elementRef.current)
  }, [scrollElementToBottom])

  const unpin = useCallback(() => {
    setIsPinned(false)
  }, [])

  const togglePin = useCallback(() => {
    if (isPinned) {
      setIsPinned(false)
    } else {
      setIsPinned(true)
      setHasNewOutput(false)
      scrollElementToBottom(elementRef.current)
    }
  }, [isPinned, scrollElementToBottom])

  return {
    containerRef,
    handleScroll,
    isPinned,
    hasNewOutput,
    pinToBottom,
    unpin,
    togglePin,
  }
}

