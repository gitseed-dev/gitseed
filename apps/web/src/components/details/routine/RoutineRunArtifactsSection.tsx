import React, { useEffect, useMemo, useState } from 'react'
import {
  Code2,
  Download,
  Eye,
  FileArchive,
  FileCode2,
  FileSpreadsheet,
  FileText,
  Image as ImageIcon,
  LayoutDashboard,
  Loader2,
  Maximize2,
  ShieldCheck,
} from 'lucide-react'
import { api } from '../../../api/client'
import { formatFileSize } from '../../../utils/format'
import { MarkdownContent } from '../../common/MarkdownContent'
import { Modal } from '../../common/Modal'
import { Tooltip } from '../../common/Tooltip'
import type { RoutineArtifactItem } from '../../../types'

export interface RoutineRunArtifactsSectionProps {
  runId: string
  artifacts: RoutineArtifactItem[]
}

export const ARTIFACT_IFRAME_CSP =
  "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:; connect-src 'none'; object-src 'none'; frame-src 'none'; base-uri 'none'; form-action 'none'"

export const ARTIFACT_CSP_META_TAG = `<meta http-equiv="Content-Security-Policy" content="${ARTIFACT_IFRAME_CSP}">`

export const MAX_INLINE_PREVIEW_BYTES: Record<
  Exclude<RoutineArtifactItem['preview_kind'], 'download'>,
  number
> = {
  html: 2 * 1024 * 1024,
  markdown: 2 * 1024 * 1024,
  text: 2 * 1024 * 1024,
  json: 1 * 1024 * 1024,
  csv: 5 * 1024 * 1024,
  image: 15 * 1024 * 1024,
}

export function buildSandboxedArtifactSrcDoc(rawHtml: string): string {
  const safeHeadLeadRe =
    /^(\s*(?:<!doctype\s+html[^>]*>\s*)?(?:<html\b[^>]*>\s*)?<head\b[^>]*>)/i
  const headMatch = rawHtml.match(safeHeadLeadRe)
  if (headMatch) {
    return `${headMatch[1]}${ARTIFACT_CSP_META_TAG}${rawHtml.slice(headMatch[0].length)}`
  }
  const doctypeRe = /^(\s*<!doctype\s+html[^>]*>)/i
  const doctypeMatch = rawHtml.match(doctypeRe)
  if (doctypeMatch) {
    return `${doctypeMatch[1]}<head>${ARTIFACT_CSP_META_TAG}</head>${rawHtml.slice(doctypeMatch[0].length)}`
  }
  return `<!DOCTYPE html><head>${ARTIFACT_CSP_META_TAG}</head>${rawHtml}`
}

export function parseCsvPreview(
  raw: string,
  maxRows = 100
): {
  headers: string[]
  rows: string[][]
  totalRows: number
} {
  if (!raw || !raw.trim()) {
    return { headers: [], rows: [], totalRows: 0 }
  }
  const text = raw.replace(/\r\n?/g, '\n')

  let sawComma = false
  let sawTab = false
  let quoteProbe = false
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i]
    if (ch === '"') {
      if (quoteProbe && text[i + 1] === '"') {
        i += 1
      } else {
        quoteProbe = !quoteProbe
      }
    } else if (!quoteProbe) {
      if (ch === '\n') break
      if (ch === ',') sawComma = true
      else if (ch === '\t') sawTab = true
    }
  }
  const delimiter = sawTab && !sawComma ? '\t' : ','

  let headers: string[] | null = null
  const rows: string[][] = []
  let totalRows = 0

  let currentRow: string[] = []
  let currentCell = ''
  let inQuotes = false
  let cellStarted = false

  const commitRow = () => {
    currentRow.push(currentCell)
    const isBlankRow =
      currentRow.length === 1 && currentRow[0].trim().length === 0 && !cellStarted
    currentCell = ''
    cellStarted = false
    if (isBlankRow) {
      currentRow = []
      return
    }
    if (headers === null) {
      headers = currentRow
    } else {
      totalRows += 1
      if (rows.length < maxRows) {
        rows.push(currentRow)
      }
    }
    currentRow = []
  }

  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i]
    if (inQuotes) {
      if (ch === '"') {
        if (text[i + 1] === '"') {
          currentCell += '"'
          i += 1
        } else {
          inQuotes = false
        }
      } else {
        currentCell += ch
      }
    } else if (ch === '"') {
      inQuotes = true
      cellStarted = true
    } else if (ch === delimiter) {
      currentRow.push(currentCell)
      currentCell = ''
      cellStarted = false
    } else if (ch === '\n') {
      commitRow()
    } else {
      currentCell += ch
      cellStarted = true
    }
  }

  if (cellStarted || currentRow.length > 0 || currentCell.length > 0) {
    commitRow()
  }

  return {
    headers: headers ?? [],
    rows,
    totalRows,
  }
}

function renderArtifactIcon(item: RoutineArtifactItem) {
  switch (item.preview_kind) {
    case 'html':
      return <LayoutDashboard size={14} className="text-teal-500 shrink-0" />
    case 'csv':
      return <FileSpreadsheet size={14} className="text-emerald-500 shrink-0" />
    case 'json':
      return <FileCode2 size={14} className="text-sky-500 shrink-0" />
    case 'markdown':
    case 'text':
      return <FileText size={14} className="text-zinc-500 shrink-0" />
    case 'image':
      return <ImageIcon size={14} className="text-violet-500 shrink-0" />
    default:
      return <FileArchive size={14} className="text-zinc-500 shrink-0" />
  }
}

export const RoutineRunArtifactsSection: React.FC<RoutineRunArtifactsSectionProps> = ({
  runId,
  artifacts,
}) => {
  const [selectedRelPath, setSelectedRelPath] = useState<string>(
    () => artifacts[0]?.rel_path || ''
  )
  const [viewMode, setViewMode] = useState<'preview' | 'source'>('preview')
  const [expandedModalOpen, setExpandedModalOpen] = useState(false)

  const [isLoadingContent, setIsLoadingContent] = useState(false)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [oversizedBytes, setOversizedBytes] = useState<number | null>(null)
  const [textContent, setTextContent] = useState<string>('')
  const [imageObjectUrl, setImageObjectUrl] = useState<string | null>(null)

  useEffect(() => {
    if (artifacts.length === 0) return
    if (!artifacts.some((a) => a.rel_path === selectedRelPath)) {
      setSelectedRelPath(artifacts[0].rel_path)
      setViewMode('preview')
    }
  }, [artifacts, selectedRelPath])

  const selectedArtifact = useMemo(
    () =>
      artifacts.find((a) => a.rel_path === selectedRelPath) ||
      artifacts[0] ||
      null,
    [artifacts, selectedRelPath]
  )

  const artifactRelPath = selectedArtifact?.rel_path ?? null
  const artifactPreviewKind = selectedArtifact?.preview_kind ?? null
  const artifactMimeType = selectedArtifact?.mime_type ?? null
  const artifactSizeBytes = selectedArtifact?.size_bytes ?? 0

  useEffect(() => {
    if (!artifactRelPath || !artifactPreviewKind || artifactPreviewKind === 'download') {
      setTextContent('')
      setImageObjectUrl(null)
      setLoadError(null)
      setOversizedBytes(null)
      setIsLoadingContent(false)
      return
    }

    const maxBytes = MAX_INLINE_PREVIEW_BYTES[artifactPreviewKind]
    if (artifactSizeBytes > maxBytes) {
      setTextContent('')
      setImageObjectUrl(null)
      setLoadError(null)
      setOversizedBytes(artifactSizeBytes)
      setIsLoadingContent(false)
      return
    }

    let cancelled = false
    let createdObjectUrl: string | null = null
    const controller = new AbortController()
    setIsLoadingContent(true)
    setLoadError(null)
    setOversizedBytes(null)

    void (async () => {
      try {
        const blob = await api.routines.fetchArtifactBlob(
          runId,
          artifactRelPath,
          controller.signal
        )
        if (cancelled || controller.signal.aborted) return

        if (blob.size > maxBytes) {
          setTextContent('')
          setImageObjectUrl(null)
          setOversizedBytes(blob.size)
          return
        }

        if (artifactPreviewKind === 'image') {
          const isSvg =
            artifactMimeType?.toLowerCase() === 'image/svg+xml' ||
            artifactRelPath.toLowerCase().endsWith('.svg')
          if (isSvg) {
            const svgText = await blob.text()
            if (cancelled || controller.signal.aborted) return
            const dataUri = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(
              svgText
            )}`
            setImageObjectUrl(dataUri)
            setTextContent(svgText)
          } else {
            const typedBlob = new Blob([blob], {
              type: artifactMimeType || 'image/png',
            })
            createdObjectUrl = URL.createObjectURL(typedBlob)
            setImageObjectUrl(createdObjectUrl)
            setTextContent('')
          }
        } else {
          const rawText = await blob.text()
          if (cancelled || controller.signal.aborted) return
          if (artifactPreviewKind === 'json') {
            try {
              setTextContent(JSON.stringify(JSON.parse(rawText), null, 2))
            } catch {
              setTextContent(rawText)
            }
          } else {
            setTextContent(rawText)
          }
          setImageObjectUrl(null)
        }
      } catch (err) {
        if (
          cancelled ||
          controller.signal.aborted ||
          (err instanceof Error && err.name === 'AbortError')
        ) {
          return
        }
        setLoadError(
          err instanceof Error ? err.message : 'Unable to load artifact preview'
        )
      } finally {
        if (!cancelled && !controller.signal.aborted) {
          setIsLoadingContent(false)
        }
      }
    })()

    return () => {
      cancelled = true
      controller.abort()
      if (createdObjectUrl) {
        URL.revokeObjectURL(createdObjectUrl)
      }
    }
  }, [
    runId,
    artifactRelPath,
    artifactPreviewKind,
    artifactMimeType,
    artifactSizeBytes,
  ])

  const sandboxedSrcDoc = useMemo(
    () =>
      artifactPreviewKind === 'html' && textContent
        ? buildSandboxedArtifactSrcDoc(textContent)
        : '',
    [artifactPreviewKind, textContent]
  )

  const parsedCsv = useMemo(
    () =>
      artifactPreviewKind === 'csv' && textContent
        ? parseCsvPreview(textContent, 100)
        : null,
    [artifactPreviewKind, textContent]
  )

  if (!selectedArtifact) return null

  const downloadUrl = api.routines.getArtifactDownloadUrl(
    runId,
    selectedArtifact.rel_path
  )
  const supportsSourceToggle =
    selectedArtifact.preview_kind === 'html' ||
    selectedArtifact.preview_kind === 'markdown' ||
    selectedArtifact.preview_kind === 'csv'
  const maxInlineBytes =
    selectedArtifact.preview_kind !== 'download'
      ? MAX_INLINE_PREVIEW_BYTES[selectedArtifact.preview_kind]
      : 0

  const renderPreviewBody = (heightClass: string, isModal = false) => {
    if (selectedArtifact.preview_kind === 'download') {
      return (
        <div className="p-6 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div className="flex items-center gap-3 min-w-0">
            <div className="w-10 h-10 rounded-xl bg-zinc-100 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700 flex items-center justify-center shrink-0">
              {renderArtifactIcon(selectedArtifact)}
            </div>
            <div className="min-w-0">
              <p className="text-sm font-semibold text-zinc-900 dark:text-zinc-100 truncate">
                {selectedArtifact.rel_path}
              </p>
              <p className="text-xs text-zinc-500 dark:text-zinc-400 tabular-nums">
                {selectedArtifact.mime_type} ·{' '}
                {formatFileSize(selectedArtifact.size_bytes)}
              </p>
            </div>
          </div>
          <a
            href={downloadUrl}
            download={selectedArtifact.name}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-teal-600 hover:bg-teal-500 text-white text-xs font-semibold transition shrink-0 shadow-sm shadow-teal-600/20"
          >
            <Download size={13} />
            <span>Download File</span>
          </a>
        </div>
      )
    }

    if (oversizedBytes !== null) {
      return (
        <div className="p-6 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div className="min-w-0 space-y-1">
            <p className="text-sm font-semibold text-zinc-900 dark:text-zinc-100">
              Artifact too large for inline preview ({formatFileSize(oversizedBytes)})
            </p>
            <p className="text-xs text-zinc-500 dark:text-zinc-400">
              Inline {selectedArtifact.preview_kind.toUpperCase()} previews are capped at{' '}
              {formatFileSize(maxInlineBytes)} to keep the browser responsive. Download the
              file to inspect it locally.
            </p>
          </div>
          <a
            href={downloadUrl}
            download={selectedArtifact.name}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-teal-600 hover:bg-teal-500 text-white text-xs font-semibold transition shrink-0 shadow-sm shadow-teal-600/20"
          >
            <Download size={13} />
            <span>Download File</span>
          </a>
        </div>
      )
    }

    if (isLoadingContent) {
      return (
        <div className="py-12 flex items-center justify-center gap-2 text-xs sm:text-sm text-zinc-500 dark:text-zinc-400">
          <Loader2 size={15} className="animate-spin text-teal-500" />
          <span>Loading artifact preview…</span>
        </div>
      )
    }

    if (loadError) {
      return (
        <div className="p-5 flex items-center justify-between gap-3 text-xs sm:text-sm text-rose-600 dark:text-rose-400">
          <span>{loadError}</span>
          <a
            href={downloadUrl}
            download={selectedArtifact.name}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-zinc-100 dark:bg-zinc-800 text-zinc-800 dark:text-zinc-200 text-xs font-semibold hover:underline shrink-0"
          >
            <Download size={13} />
            <span>Download directly</span>
          </a>
        </div>
      )
    }

    if (viewMode === 'source' && supportsSourceToggle) {
      return (
        <pre
          className={`p-4 ${heightClass} overflow-auto bg-zinc-950 text-zinc-200 font-mono text-xs leading-relaxed whitespace-pre-wrap break-words`}
        >
          {textContent}
        </pre>
      )
    }

    if (selectedArtifact.preview_kind === 'html') {
      if (!isModal && expandedModalOpen) {
        return (
          <div
            className={`w-full ${heightClass} flex items-center justify-center bg-zinc-50 dark:bg-zinc-950/60 text-xs text-zinc-500 dark:text-zinc-400`}
          >
            Preview open in expanded view
          </div>
        )
      }
      // Strictly sandboxed (opaque `null` origin + offline Content-Security-Policy)
      return (
        <iframe
          sandbox="allow-scripts"
          srcDoc={sandboxedSrcDoc}
          title={selectedArtifact.name}
          className={`w-full ${heightClass} bg-white border-0 block`}
        />
      )
    }

    if (selectedArtifact.preview_kind === 'markdown') {
      return (
        <div
          className={`p-4 sm:p-5 ${
            isModal ? `${heightClass} overflow-auto` : ''
          } text-sm`}
        >
          <MarkdownContent content={textContent} />
        </div>
      )
    }

    if (selectedArtifact.preview_kind === 'csv') {
      if (!parsedCsv || parsedCsv.headers.length === 0) {
        return (
          <p className="p-4 text-xs text-zinc-500 dark:text-zinc-400">
            Empty CSV file.
          </p>
        )
      }
      return (
        <div className={`${heightClass} overflow-auto`}>
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="bg-zinc-100/80 dark:bg-zinc-800/70 border-b border-zinc-200 dark:border-zinc-700 text-zinc-600 dark:text-zinc-300 font-semibold sticky top-0">
                {parsedCsv.headers.map((h, i) => (
                  <th key={i} className="py-2 px-3 whitespace-nowrap">
                    {h || `Column ${i + 1}`}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-200/60 dark:divide-zinc-800/70">
              {parsedCsv.rows.map((row, rIdx) => (
                <tr
                  key={rIdx}
                  className="hover:bg-zinc-50 dark:hover:bg-zinc-800/40"
                >
                  {parsedCsv.headers.map((_, cIdx) => (
                    <td
                      key={cIdx}
                      className="py-2 px-3 text-zinc-700 dark:text-zinc-200 max-w-[280px] truncate"
                      title={row[cIdx] || ''}
                    >
                      {row[cIdx] ?? ''}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
          {parsedCsv.totalRows > parsedCsv.rows.length && (
            <div className="px-3 py-2 border-t border-zinc-200/70 dark:border-zinc-800 text-xs text-zinc-500 dark:text-zinc-400">
              Showing first {parsedCsv.rows.length} of {parsedCsv.totalRows} rows —
              download CSV for full dataset.
            </div>
          )}
        </div>
      )
    }

    if (selectedArtifact.preview_kind === 'image' && imageObjectUrl) {
      return (
        <div className="p-4 flex items-center justify-center bg-zinc-50 dark:bg-zinc-950/60">
          <img
            src={imageObjectUrl}
            alt={selectedArtifact.name}
            className="max-h-[460px] max-w-full rounded-lg object-contain"
          />
        </div>
      )
    }

    return (
      <pre
        className={`p-4 ${heightClass} overflow-auto bg-zinc-950 text-zinc-200 font-mono text-xs leading-relaxed whitespace-pre-wrap break-words`}
      >
        {textContent}
      </pre>
    )
  }

  return (
    <div className="flex flex-col gap-2.5">
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <h4 className="text-xs font-bold uppercase tracking-wider text-zinc-500 dark:text-zinc-400">
          Artifacts ({artifacts.length})
        </h4>
      </div>

      {artifacts.length > 1 && (
        <div className="flex items-center gap-1.5 flex-wrap">
          {artifacts.map((art) => {
            const active = art.rel_path === selectedArtifact.rel_path
            return (
              <button
                key={art.rel_path}
                type="button"
                onClick={() => {
                  setSelectedRelPath(art.rel_path)
                  setViewMode('preview')
                }}
                className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl text-xs font-medium border transition cursor-pointer ${
                  active
                    ? 'bg-teal-500/12 text-teal-700 dark:text-teal-300 border-teal-500/35 font-semibold'
                    : 'bg-zinc-50 dark:bg-zinc-800/60 text-zinc-600 dark:text-zinc-300 border-zinc-200 dark:border-zinc-700/80 hover:border-zinc-300 dark:hover:border-zinc-600'
                }`}
              >
                {renderArtifactIcon(art)}
                <span className="truncate max-w-[200px]">{art.rel_path}</span>
                <span className="text-zinc-400 dark:text-zinc-500 tabular-nums">
                  {formatFileSize(art.size_bytes)}
                </span>
              </button>
            )
          })}
        </div>
      )}

      <div className="rounded-xl border border-zinc-200/80 dark:border-zinc-700/80 bg-zinc-50/70 dark:bg-zinc-900/60 overflow-hidden">
        {/* Artifact Header Bar */}
        <div className="px-3.5 py-2.5 border-b border-zinc-200/80 dark:border-zinc-800 flex items-center justify-between gap-3 flex-wrap bg-white/70 dark:bg-zinc-900/80">
          <div className="flex items-center gap-2 min-w-0 text-xs flex-wrap">
            {renderArtifactIcon(selectedArtifact)}
            <span className="font-mono font-semibold text-zinc-800 dark:text-zinc-200 truncate">
              {selectedArtifact.rel_path}
            </span>
            <span className="text-zinc-400 dark:text-zinc-500 tabular-nums shrink-0">
              · {formatFileSize(selectedArtifact.size_bytes)}
            </span>
            {selectedArtifact.preview_kind === 'html' && (
              <Tooltip content="Isolated in a null-origin sandboxed iframe with an offline Content-Security-Policy (no access to app origin, cookies, or network).">
                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 border border-emerald-500/25 text-[11px] font-semibold">
                  <ShieldCheck size={11} />
                  <span>Sandboxed preview</span>
                </span>
              </Tooltip>
            )}
          </div>

          <div className="flex items-center gap-1.5 shrink-0">
            {supportsSourceToggle && !loadError && oversizedBytes === null && (
              <button
                type="button"
                onClick={() =>
                  setViewMode((prev) =>
                    prev === 'preview' ? 'source' : 'preview'
                  )
                }
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-zinc-100 hover:bg-zinc-200/80 dark:bg-zinc-800 dark:hover:bg-zinc-700/80 text-zinc-700 dark:text-zinc-300 text-xs font-medium transition cursor-pointer"
              >
                {viewMode === 'preview' ? (
                  <>
                    <Code2 size={12} />
                    <span>Source</span>
                  </>
                ) : (
                  <>
                    <Eye size={12} />
                    <span>Preview</span>
                  </>
                )}
              </button>
            )}

            {selectedArtifact.preview_kind !== 'download' &&
              !loadError &&
              oversizedBytes === null && (
                <button
                  type="button"
                  onClick={() => setExpandedModalOpen(true)}
                  aria-label={`Expand ${selectedArtifact.name}`}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-zinc-100 hover:bg-zinc-200/80 dark:bg-zinc-800 dark:hover:bg-zinc-700/80 text-zinc-700 dark:text-zinc-300 text-xs font-medium transition cursor-pointer"
                >
                  <Maximize2 size={12} />
                  <span>Expand</span>
                </button>
              )}

            <a
              href={downloadUrl}
              download={selectedArtifact.name}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-teal-600/12 hover:bg-teal-600 text-teal-700 dark:text-teal-300 hover:text-white border border-teal-500/30 text-xs font-semibold transition"
            >
              <Download size={12} />
              <span>Download</span>
            </a>
          </div>
        </div>

        {/* Artifact Preview Body */}
        {renderPreviewBody(
          selectedArtifact.preview_kind === 'html'
            ? 'h-[70vh] min-h-[540px]'
            : 'max-h-[520px]',
          false
        )}
      </div>

      <Modal
        isOpen={expandedModalOpen}
        onClose={() => setExpandedModalOpen(false)}
        size="5xl"
        title={
          <span className="inline-flex items-center gap-2 font-mono text-sm">
            {renderArtifactIcon(selectedArtifact)}
            <span>{selectedArtifact.rel_path}</span>
          </span>
        }
      >
        <div className="flex flex-col gap-3">
          <div className="flex items-center justify-between gap-2 text-xs text-zinc-500 dark:text-zinc-400">
            <span>
              {selectedArtifact.mime_type} ·{' '}
              {formatFileSize(selectedArtifact.size_bytes)}
            </span>
            <a
              href={downloadUrl}
              download={selectedArtifact.name}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-teal-600 hover:bg-teal-500 text-white text-xs font-semibold transition"
            >
              <Download size={13} />
              <span>Download {selectedArtifact.name}</span>
            </a>
          </div>
          <div className="rounded-xl border border-zinc-200 dark:border-zinc-800 overflow-hidden">
            {renderPreviewBody('h-[72vh]', true)}
          </div>
        </div>
      </Modal>
    </div>
  )
}
