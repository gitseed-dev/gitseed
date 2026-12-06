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
} from 'lucide-react'
import { api } from '../../../api/client'
import { MarkdownContent } from '../../common/MarkdownContent'
import { Modal } from '../../common/Modal'
import type { RoutineArtifactItem } from '../../../types'

export interface RoutineRunArtifactsSectionProps {
  runId: string
  artifacts: RoutineArtifactItem[]
}

function formatArtifactSize(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`
}

function parseCsvPreview(raw: string, maxRows = 100): {
  headers: string[]
  rows: string[][]
  totalRows: number
} {
  const lines = raw
    .replace(/\r\n/g, '\n')
    .split('\n')
    .filter((line) => line.trim().length > 0)
  if (lines.length === 0) return { headers: [], rows: [], totalRows: 0 }

  const delimiter =
    lines[0].includes('\t') && !lines[0].includes(',') ? '\t' : ','

  const splitRow = (line: string): string[] => {
    const cells: string[] = []
    let cur = ''
    let inQuotes = false
    for (let i = 0; i < line.length; i += 1) {
      const ch = line[i]
      if (ch === '"') {
        if (inQuotes && line[i + 1] === '"') {
          cur += '"'
          i += 1
        } else {
          inQuotes = !inQuotes
        }
      } else if (ch === delimiter && !inQuotes) {
        cells.push(cur)
        cur = ''
      } else {
        cur += ch
      }
    }
    cells.push(cur)
    return cells
  }

  const headers = splitRow(lines[0])
  const dataLines = lines.slice(1)
  const rows = dataLines.slice(0, maxRows).map(splitRow)
  return { headers, rows, totalRows: dataLines.length }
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

  useEffect(() => {
    if (!selectedArtifact || selectedArtifact.preview_kind === 'download') {
      setTextContent('')
      setImageObjectUrl(null)
      setLoadError(null)
      setIsLoadingContent(false)
      return
    }

    let cancelled = false
    let createdObjectUrl: string | null = null
    setIsLoadingContent(true)
    setLoadError(null)

    void (async () => {
      try {
        const blob = await api.routines.fetchArtifactBlob(
          runId,
          selectedArtifact.rel_path
        )
        if (cancelled) return

        if (selectedArtifact.preview_kind === 'image') {
          const isSvg = selectedArtifact.rel_path.toLowerCase().endsWith('.svg')
          if (isSvg) {
            const svgText = await blob.text()
            if (cancelled) return
            const dataUri = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(
              svgText
            )}`
            setImageObjectUrl(dataUri)
            setTextContent(svgText)
          } else {
            const typedBlob = new Blob([blob], {
              type: selectedArtifact.mime_type || 'image/png',
            })
            createdObjectUrl = URL.createObjectURL(typedBlob)
            setImageObjectUrl(createdObjectUrl)
            setTextContent('')
          }
        } else {
          const rawText = await blob.text()
          if (cancelled) return
          if (selectedArtifact.preview_kind === 'json') {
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
        if (!cancelled) {
          setLoadError(
            err instanceof Error ? err.message : 'Unable to load artifact preview'
          )
        }
      } finally {
        if (!cancelled) {
          setIsLoadingContent(false)
        }
      }
    })()

    return () => {
      cancelled = true
      if (createdObjectUrl) {
        URL.revokeObjectURL(createdObjectUrl)
      }
    }
  }, [runId, selectedArtifact])

  if (!selectedArtifact) return null

  const downloadUrl = api.routines.getArtifactDownloadUrl(
    runId,
    selectedArtifact.rel_path
  )
  const supportsSourceToggle =
    selectedArtifact.preview_kind === 'html' ||
    selectedArtifact.preview_kind === 'markdown' ||
    selectedArtifact.preview_kind === 'csv'

  const renderPreviewBody = (heightClass: string) => {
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
                {formatArtifactSize(selectedArtifact.size_bytes)}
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
      // Strictly sandboxed (opaque `null` origin — `allow-same-origin` omitted)
      return (
        <iframe
          sandbox="allow-scripts"
          srcDoc={textContent}
          title={selectedArtifact.name}
          className={`w-full ${heightClass} bg-white border-0 block`}
        />
      )
    }

    if (selectedArtifact.preview_kind === 'markdown') {
      return (
        <div className={`p-4 sm:p-5 ${heightClass} overflow-auto text-sm`}>
          <MarkdownContent content={textContent} />
        </div>
      )
    }

    if (selectedArtifact.preview_kind === 'csv') {
      const parsed = parseCsvPreview(textContent, 100)
      if (parsed.headers.length === 0) {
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
                {parsed.headers.map((h, i) => (
                  <th key={i} className="py-2 px-3 whitespace-nowrap">
                    {h || `Column ${i + 1}`}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-200/60 dark:divide-zinc-800/70">
              {parsed.rows.map((row, rIdx) => (
                <tr
                  key={rIdx}
                  className="hover:bg-zinc-50 dark:hover:bg-zinc-800/40"
                >
                  {parsed.headers.map((_, cIdx) => (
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
          {parsed.totalRows > parsed.rows.length && (
            <div className="px-3 py-2 border-t border-zinc-200/70 dark:border-zinc-800 text-xs text-zinc-500 dark:text-zinc-400">
              Showing first {parsed.rows.length} of {parsed.totalRows} rows —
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
                  {formatArtifactSize(art.size_bytes)}
                </span>
              </button>
            )
          })}
        </div>
      )}

      <div className="rounded-xl border border-zinc-200/80 dark:border-zinc-700/80 bg-zinc-50/70 dark:bg-zinc-900/60 overflow-hidden">
        {/* Artifact Header Bar */}
        <div className="px-3.5 py-2.5 border-b border-zinc-200/80 dark:border-zinc-800 flex items-center justify-between gap-3 flex-wrap bg-white/70 dark:bg-zinc-900/80">
          <div className="flex items-center gap-2 min-w-0 text-xs">
            {renderArtifactIcon(selectedArtifact)}
            <span className="font-mono font-semibold text-zinc-800 dark:text-zinc-200 truncate">
              {selectedArtifact.rel_path}
            </span>
            <span className="text-zinc-400 dark:text-zinc-500 tabular-nums shrink-0">
              · {formatArtifactSize(selectedArtifact.size_bytes)}
            </span>
          </div>

          <div className="flex items-center gap-1.5 shrink-0">
            {supportsSourceToggle && !loadError && (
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

            {selectedArtifact.preview_kind !== 'download' && !loadError && (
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
          selectedArtifact.preview_kind === 'html' ? 'h-[440px]' : 'max-h-[400px]'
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
              {formatArtifactSize(selectedArtifact.size_bytes)}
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
            {renderPreviewBody('h-[72vh]')}
          </div>
        </div>
      </Modal>
    </div>
  )
}

