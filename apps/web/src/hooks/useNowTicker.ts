import { useEffect, useState } from 'react'

/**
 * Periodically returns an updated epoch timestamp (in ms) for live relative
 * countdowns and running duration labels.
 */
export function useNowTicker(intervalMs = 5_000, enabled = true): number {
  const [nowMs, setNowMs] = useState(() => Date.now())

  useEffect(() => {
    if (!enabled || intervalMs <= 0 || typeof window === 'undefined') return
    const timer = window.setInterval(() => {
      setNowMs(Date.now())
    }, intervalMs)
    return () => window.clearInterval(timer)
  }, [enabled, intervalMs])

  return nowMs
}

