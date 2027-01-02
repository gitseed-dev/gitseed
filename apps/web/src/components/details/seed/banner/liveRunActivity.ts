const ANSI_ESCAPE_RE = new RegExp(`${String.fromCharCode(27)}\\[[0-9;]*[a-zA-Z]`, 'g')
const NOISE_LINE_RE = /^[\s{}[\](),.:;\-_=+*~`"'\\/|]+$/

export interface LiveRunActivity {
  latestLine: string | null
  tailLines: string[]
}

/**
 * Extract the latest meaningful activity line and a short tail preview from a
 * runner heartbeat `log_tail` string (ANSI-stripped, noise-filtered).
 */
export function extractLiveRunActivity(
  logTail: unknown,
  maxTailLines = 8
): LiveRunActivity {
  if (typeof logTail !== 'string' || !logTail.trim()) {
    return { latestLine: null, tailLines: [] }
  }
  const cleaned = logTail
    .replace(ANSI_ESCAPE_RE, '')
    .replace(/\r\n?/g, '\n')
    .split('\n')
    .map((line) => line.trim())
    .filter((line) => line.length > 0 && !NOISE_LINE_RE.test(line))

  if (cleaned.length === 0) {
    return { latestLine: null, tailLines: [] }
  }

  const tailLines = cleaned.slice(-maxTailLines)
  const rawLatest = tailLines[tailLines.length - 1]
  const latestLine =
    rawLatest.length > 140 ? `${rawLatest.slice(0, 139)}…` : rawLatest
  return { latestLine, tailLines }
}

