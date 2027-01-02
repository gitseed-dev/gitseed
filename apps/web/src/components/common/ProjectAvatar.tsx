import React, { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import {
  FolderGit2,
  ImagePlus,
  Loader2,
  Move,
  RotateCcw,
  X,
  ZoomIn,
  ZoomOut,
} from 'lucide-react'
import { getProjectInitials } from '../../utils/projects'
import type { Project, ProjectRepository } from '../../types'

export type ProjectAvatarColor =
  | 'teal'
  | 'sky'
  | 'indigo'
  | 'violet'
  | 'emerald'
  | 'amber'
  | 'rose'
  | 'slate'

export const PROJECT_AVATAR_COLORS: Array<{
  id: ProjectAvatarColor
  label: string
  surface: string
  swatch: string
}> = [
  {
    id: 'teal',
    label: 'Teal',
    surface:
      'bg-teal-500/12 text-teal-700 dark:text-teal-300 border-teal-500/25',
    swatch: 'bg-teal-500',
  },
  {
    id: 'sky',
    label: 'Sky',
    surface: 'bg-sky-500/12 text-sky-700 dark:text-sky-300 border-sky-500/25',
    swatch: 'bg-sky-500',
  },
  {
    id: 'indigo',
    label: 'Indigo',
    surface:
      'bg-indigo-500/12 text-indigo-700 dark:text-indigo-300 border-indigo-500/25',
    swatch: 'bg-indigo-500',
  },
  {
    id: 'violet',
    label: 'Violet',
    surface:
      'bg-violet-500/12 text-violet-700 dark:text-violet-300 border-violet-500/25',
    swatch: 'bg-violet-500',
  },
  {
    id: 'emerald',
    label: 'Emerald',
    surface:
      'bg-emerald-500/12 text-emerald-700 dark:text-emerald-300 border-emerald-500/25',
    swatch: 'bg-emerald-500',
  },
  {
    id: 'amber',
    label: 'Amber',
    surface:
      'bg-amber-500/12 text-amber-700 dark:text-amber-300 border-amber-500/25',
    swatch: 'bg-amber-500',
  },
  {
    id: 'rose',
    label: 'Rose',
    surface:
      'bg-rose-500/12 text-rose-700 dark:text-rose-300 border-rose-500/25',
    swatch: 'bg-rose-500',
  },
  {
    id: 'slate',
    label: 'Slate',
    surface:
      'bg-zinc-500/12 text-zinc-700 dark:text-zinc-300 border-zinc-400/30',
    swatch: 'bg-zinc-500',
  },
]

const COLOR_MAP = new Map<ProjectAvatarColor, string>(
  PROJECT_AVATAR_COLORS.map((c) => [c.id, c.surface])
)

export function resolveProjectAvatarColor(
  project: Pick<Project, 'name' | 'slug'> & {
    sandbox_config?: { avatar_color?: string | null }
  },
  overrideColor?: string | null
): ProjectAvatarColor {
  const explicit = (
    overrideColor ??
    project.sandbox_config?.avatar_color ??
    ''
  )
    .trim()
    .toLowerCase() as ProjectAvatarColor
  if (explicit && COLOR_MAP.has(explicit)) return explicit
  const key = (project.slug || project.name || 'project').toLowerCase()
  let hash = 0
  for (let i = 0; i < key.length; i += 1) {
    hash = (hash * 31 + key.charCodeAt(i)) >>> 0
  }
  return PROJECT_AVATAR_COLORS[hash % PROJECT_AVATAR_COLORS.length].id
}

export type ProjectAvatarSize = 'xs' | 'sm' | 'md' | 'lg'

const SIZE_CLASSES: Record<ProjectAvatarSize, string> = {
  xs: 'w-5 h-5 rounded-md text-[10px]',
  sm: 'w-7 h-7 rounded-lg text-xs',
  md: 'w-9 h-9 rounded-xl text-xs',
  lg: 'w-11 h-11 rounded-xl text-sm',
}

export interface ProjectAvatarProps {
  project: Pick<Project, 'name' | 'slug'> & {
    sandbox_config?: {
      avatar_color?: string | null
      avatar_data_url?: string | null
    }
  }
  size?: ProjectAvatarSize
  avatarDataUrlOverride?: string | null
  avatarColorOverride?: string | null
  className?: string
}

export const ProjectAvatar: React.FC<ProjectAvatarProps> = ({
  project,
  size = 'md',
  avatarDataUrlOverride,
  avatarColorOverride,
  className = '',
}) => {
  const dataUrl =
    avatarDataUrlOverride !== undefined
      ? avatarDataUrlOverride
      : project.sandbox_config?.avatar_data_url || null
  const [imgFailed, setImgFailed] = useState(false)

  useEffect(() => {
    setImgFailed(false)
  }, [dataUrl])

  const sizeClass = SIZE_CLASSES[size]
  if (dataUrl && !imgFailed) {
    return (
      <img
        src={dataUrl}
        alt={`${project.name} avatar`}
        onError={() => setImgFailed(true)}
        className={`${sizeClass} object-cover border border-zinc-200/80 dark:border-zinc-700/80 bg-white dark:bg-zinc-900 shrink-0 ${className}`}
      />
    )
  }

  const colorId = resolveProjectAvatarColor(project, avatarColorOverride)
  const surfaceClass =
    COLOR_MAP.get(colorId) || PROJECT_AVATAR_COLORS[0].surface

  return (
    <div
      className={`${sizeClass} ${surfaceClass} border font-heading font-bold flex items-center justify-center shrink-0 select-none ${className}`}
      aria-hidden="true"
    >
      {getProjectInitials(project)}
    </div>
  )
}

const CROP_VIEWPORT_PX = 224
const CROP_STAGE_PX = 264

function exportCroppedAvatarCanvas(
  img: HTMLImageElement,
  zoom: number,
  offsetX: number,
  offsetY: number
): string {
  const targetSize = 128
  const canvas = document.createElement('canvas')
  canvas.width = targetSize
  canvas.height = targetSize
  const ctx = canvas.getContext('2d')
  if (!ctx) {
    throw new Error('Browser canvas is unavailable for image resizing.')
  }

  const natW = img.naturalWidth || img.width
  const natH = img.naturalHeight || img.height
  const baseScale = Math.max(CROP_VIEWPORT_PX / natW, CROP_VIEWPORT_PX / natH)
  const dispW = natW * baseScale * zoom
  const dispH = natH * baseScale * zoom
  const ratio = targetSize / CROP_VIEWPORT_PX

  const drawW = dispW * ratio
  const drawH = dispH * ratio
  const drawX = (targetSize - drawW) / 2 + offsetX * ratio
  const drawY = (targetSize - drawH) / 2 + offsetY * ratio

  ctx.imageSmoothingEnabled = true
  ctx.imageSmoothingQuality = 'high'
  ctx.drawImage(img, drawX, drawY, drawW, drawH)

  let dataUrl = canvas.toDataURL('image/webp', 0.88)
  if (!dataUrl.startsWith('data:image/webp;base64,')) {
    dataUrl = canvas.toDataURL('image/png')
  }
  if (dataUrl.length > 120_000) {
    dataUrl = canvas.toDataURL('image/jpeg', 0.82)
  }
  if (dataUrl.length > 120_000) {
    throw new Error('Resized image is still too large; try a simpler image.')
  }
  return dataUrl
}

/**
 * Client-side center-crop & resize an image File to a 128x128 WebP/PNG data URL (<= 90 KB).
 */
export async function resizeAvatarImageFile(file: File): Promise<string> {
  if (!file.type.startsWith('image/')) {
    throw new Error('Please choose an image file (PNG, JPEG, or WebP).')
  }
  if (file.size > 5 * 1024 * 1024) {
    throw new Error('Image file is too large (max 5 MB before resizing).')
  }

  const objectUrl = URL.createObjectURL(file)
  try {
    const img = await new Promise<HTMLImageElement>((resolve, reject) => {
      const el = new Image()
      el.onload = () => resolve(el)
      el.onerror = () => reject(new Error('Could not decode the selected image.'))
      el.src = objectUrl
    })
    return exportCroppedAvatarCanvas(img, 1, 0, 0)
  } finally {
    URL.revokeObjectURL(objectUrl)
  }
}

const AvatarCropModal: React.FC<{
  file: File
  onCancel: () => void
  onApply: (dataUrl: string) => void
  onError: (msg: string) => void
}> = ({ file, onCancel, onApply, onError }) => {
  const [objectUrl, setObjectUrl] = useState<string | null>(null)
  const [naturalSize, setNaturalSize] = useState<{ w: number; h: number } | null>(
    null
  )
  const [zoom, setZoom] = useState(1)
  const [offset, setOffset] = useState<{ x: number; y: number }>({ x: 0, y: 0 })
  const [dragging, setDragging] = useState(false)
  const imgRef = useRef<HTMLImageElement | null>(null)
  const dragStartRef = useRef<{
    clientX: number
    clientY: number
    origX: number
    origY: number
  } | null>(null)

  useEffect(() => {
    const url = URL.createObjectURL(file)
    setObjectUrl(url)
    return () => {
      URL.revokeObjectURL(url)
    }
  }, [file])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault()
        e.stopPropagation()
        onCancel()
      }
    }
    window.addEventListener('keydown', onKey, true)
    return () => window.removeEventListener('keydown', onKey, true)
  }, [onCancel])

  const clampOffset = (
    x: number,
    y: number,
    nextZoom: number,
    nat: { w: number; h: number } | null
  ) => {
    if (!nat) return { x: 0, y: 0 }
    const baseScale = Math.max(
      CROP_VIEWPORT_PX / nat.w,
      CROP_VIEWPORT_PX / nat.h
    )
    const dispW = nat.w * baseScale * nextZoom
    const dispH = nat.h * baseScale * nextZoom
    const maxX = Math.abs(dispW - CROP_VIEWPORT_PX) / 2
    const maxY = Math.abs(dispH - CROP_VIEWPORT_PX) / 2
    return {
      x: Math.max(-maxX, Math.min(maxX, x)),
      y: Math.max(-maxY, Math.min(maxY, y)),
    }
  }

  const updateZoom = (nextRaw: number) => {
    const next = Math.max(0.5, Math.min(3, Math.round(nextRaw * 100) / 100))
    setZoom(next)
    setOffset((prev) => clampOffset(prev.x, prev.y, next, naturalSize))
  }

  const handleApply = () => {
    if (!imgRef.current || !naturalSize) return
    try {
      const dataUrl = exportCroppedAvatarCanvas(
        imgRef.current,
        zoom,
        offset.x,
        offset.y
      )
      onApply(dataUrl)
    } catch (err) {
      onError(err instanceof Error ? err.message : 'Could not crop image.')
      onCancel()
    }
  }

  const baseScale = naturalSize
    ? Math.max(
        CROP_VIEWPORT_PX / naturalSize.w,
        CROP_VIEWPORT_PX / naturalSize.h
      )
    : 1
  const dispW = naturalSize ? naturalSize.w * baseScale * zoom : CROP_VIEWPORT_PX
  const dispH = naturalSize ? naturalSize.h * baseScale * zoom : CROP_VIEWPORT_PX

  const modalNode = (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Crop project avatar"
      onClick={(e) => {
        if (e.target === e.currentTarget) onCancel()
      }}
      className="fixed inset-0 z-[80] bg-black/60 backdrop-blur-sm flex items-center justify-center p-4"
    >
      <div className="w-full max-w-sm rounded-2xl border border-zinc-200 dark:border-zinc-700/80 bg-white dark:bg-zinc-900 shadow-2xl overflow-hidden flex flex-col">
        <div className="px-4 py-3 border-b border-zinc-200 dark:border-zinc-800 flex items-center justify-between">
          <span className="text-sm font-bold text-zinc-900 dark:text-zinc-100">
            Crop &amp; position avatar
          </span>
          <button
            type="button"
            onClick={onCancel}
            aria-label="Close cropper"
            className="p-1 rounded-lg text-zinc-400 hover:text-zinc-700 dark:hover:text-zinc-200 hover:bg-zinc-100 dark:hover:bg-zinc-800 transition cursor-pointer"
          >
            <X size={16} />
          </button>
        </div>

        <div className="p-5 flex flex-col items-center gap-4">
          <div
            style={{
              width: CROP_STAGE_PX,
              height: CROP_STAGE_PX,
              backgroundImage:
                'linear-gradient(45deg, rgba(128,128,128,0.12) 25%, transparent 25%), linear-gradient(-45deg, rgba(128,128,128,0.12) 25%, transparent 25%), linear-gradient(45deg, transparent 75%, rgba(128,128,128,0.12) 75%), linear-gradient(-45deg, transparent 75%, rgba(128,128,128,0.12) 75%)',
              backgroundSize: '16px 16px',
              backgroundPosition: '0 0, 0 8px, 8px -8px, -8px 0px',
            }}
            onPointerDown={(e) => {
              e.currentTarget.setPointerCapture(e.pointerId)
              setDragging(true)
              dragStartRef.current = {
                clientX: e.clientX,
                clientY: e.clientY,
                origX: offset.x,
                origY: offset.y,
              }
            }}
            onPointerMove={(e) => {
              if (!dragStartRef.current) return
              const dx = e.clientX - dragStartRef.current.clientX
              const dy = e.clientY - dragStartRef.current.clientY
              setOffset(
                clampOffset(
                  dragStartRef.current.origX + dx,
                  dragStartRef.current.origY + dy,
                  zoom,
                  naturalSize
                )
              )
            }}
            onPointerUp={(e) => {
              if (e.currentTarget.hasPointerCapture(e.pointerId)) {
                e.currentTarget.releasePointerCapture(e.pointerId)
              }
              dragStartRef.current = null
              setDragging(false)
            }}
            onWheel={(e) => {
              e.preventDefault()
              updateZoom(zoom + (e.deltaY < 0 ? 0.12 : -0.12))
            }}
            className={`relative rounded-xl overflow-hidden select-none touch-none border border-zinc-200 dark:border-zinc-700/80 bg-zinc-100 dark:bg-zinc-950 ${
              dragging ? 'cursor-grabbing' : 'cursor-grab'
            }`}
          >
            {objectUrl && (
              <img
                ref={imgRef}
                src={objectUrl}
                alt="Avatar preview"
                draggable={false}
                onLoad={(e) => {
                  const el = e.currentTarget
                  setNaturalSize({
                    w: el.naturalWidth || el.width,
                    h: el.naturalHeight || el.height,
                  })
                }}
                onError={() => {
                  onError('Could not decode the selected image.')
                  onCancel()
                }}
                style={{
                  position: 'absolute',
                  left: '50%',
                  top: '50%',
                  width: dispW,
                  height: dispH,
                  maxWidth: 'none',
                  transform: `translate(calc(-50% + ${offset.x}px), calc(-50% + ${offset.y}px))`,
                }}
              />
            )}

            {/* Proportional rounded-square icon border & dimmed cutout mask */}
            <div
              style={{
                width: CROP_VIEWPORT_PX,
                height: CROP_VIEWPORT_PX,
                borderRadius: '26%',
                boxShadow: '0 0 0 9999px rgba(0, 0, 0, 0.52)',
              }}
              className="pointer-events-none absolute left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2 ring-2 ring-white/90"
            />
          </div>

          <div className="w-full flex flex-col gap-2">
            <div className="flex items-center gap-2.5">
              <ZoomOut size={14} className="text-zinc-400 shrink-0" />
              <input
                type="range"
                min={0.5}
                max={3}
                step={0.02}
                value={zoom}
                onChange={(e) => updateZoom(Number(e.target.value))}
                aria-label="Zoom avatar"
                className="flex-1 accent-teal-600 cursor-pointer"
              />
              <ZoomIn size={14} className="text-zinc-400 shrink-0" />
              <span className="text-xs tabular-nums text-zinc-500 dark:text-zinc-400 w-10 text-right">
                {Math.round(zoom * 100)}%
              </span>
            </div>
            <div className="flex items-center justify-between text-xs text-zinc-500 dark:text-zinc-400">
              <span className="inline-flex items-center gap-1">
                <Move size={11} />
                Drag to reposition
              </span>
              <div className="inline-flex items-center gap-2.5">
                {naturalSize && (
                  <button
                    type="button"
                    onClick={() => {
                      const fitScale = Math.min(
                        CROP_VIEWPORT_PX / naturalSize.w,
                        CROP_VIEWPORT_PX / naturalSize.h
                      )
                      const fitZoom = Math.max(
                        0.5,
                        Math.min(1, (fitScale / baseScale) * 0.88)
                      )
                      setZoom(Math.round(fitZoom * 100) / 100)
                      setOffset({ x: 0, y: 0 })
                    }}
                    className="text-zinc-600 dark:text-zinc-300 hover:text-teal-600 dark:hover:text-teal-400 font-semibold hover:underline cursor-pointer"
                  >
                    Fit with margin
                  </button>
                )}
                {(zoom !== 1 || offset.x !== 0 || offset.y !== 0) && (
                  <button
                    type="button"
                    onClick={() => {
                      setZoom(1)
                      setOffset({ x: 0, y: 0 })
                    }}
                    className="text-teal-600 dark:text-teal-400 font-semibold hover:underline cursor-pointer"
                  >
                    Reset
                  </button>
                )}
              </div>
            </div>
          </div>
        </div>

        <div className="px-4 py-3 border-t border-zinc-200 dark:border-zinc-800 flex items-center justify-end gap-2">
          <button
            type="button"
            onClick={onCancel}
            className="px-3 py-1.5 rounded-xl text-xs font-semibold border border-zinc-200 dark:border-zinc-700 text-zinc-700 dark:text-zinc-300 hover:bg-zinc-100 dark:hover:bg-zinc-800 transition cursor-pointer"
          >
            Cancel
          </button>
          <button
            type="button"
            disabled={!naturalSize}
            onClick={handleApply}
            className="px-3.5 py-1.5 rounded-xl text-xs font-semibold bg-teal-600 hover:bg-teal-500 text-white shadow-sm transition cursor-pointer disabled:opacity-50"
          >
            Apply avatar
          </button>
        </div>
      </div>
    </div>
  )

  return typeof document !== 'undefined' && document.body
    ? createPortal(modalNode, document.body)
    : modalNode
}

export interface ProjectAvatarEditorProps {
  project: Pick<Project, 'name' | 'slug'> & {
    sandbox_config?: {
      avatar_color?: string | null
      avatar_data_url?: string | null
    }
  }
  avatarDataUrl: string | null
  avatarColor: string | null
  onChangeAvatarDataUrl: (next: string | null) => void
  onChangeAvatarColor: (next: ProjectAvatarColor | null) => void
  /** Optional connected remote repositories for 1-click Git host avatar import */
  remoteRepos?: ProjectRepository[]
  onImportFromRepo?: (repoId: number) => Promise<void>
  disabled?: boolean
}

export const ProjectAvatarEditor: React.FC<ProjectAvatarEditorProps> = ({
  project,
  avatarDataUrl,
  avatarColor,
  onChangeAvatarDataUrl,
  onChangeAvatarColor,
  remoteRepos = [],
  onImportFromRepo,
  disabled = false,
}) => {
  const fileInputRef = useRef<HTMLInputElement | null>(null)
  const validRemoteRepos = remoteRepos.filter(
    (r): r is ProjectRepository & { id: number } => typeof r.id === 'number'
  )
  const [selectedRepoId, setSelectedRepoId] = useState<number | ''>(
    validRemoteRepos[0]?.id ?? ''
  )
  const [importing, setImporting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [cropFile, setCropFile] = useState<File | null>(null)

  useEffect(() => {
    if (
      validRemoteRepos.length > 0 &&
      !validRemoteRepos.some((r) => r.id === selectedRepoId)
    ) {
      setSelectedRepoId(validRemoteRepos[0].id)
    }
  }, [validRemoteRepos, selectedRepoId])

  const effectiveColor = resolveProjectAvatarColor(project, avatarColor)

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (!file) return
    setError(null)
    if (!file.type.startsWith('image/')) {
      setError('Please choose an image file (PNG, JPEG, or WebP).')
      return
    }
    if (file.size > 5 * 1024 * 1024) {
      setError('Image file is too large (max 5 MB before resizing).')
      return
    }
    setCropFile(file)
  }

  const handleImport = async () => {
    if (!onImportFromRepo || !selectedRepoId || importing) return
    setImporting(true)
    setError(null)
    try {
      await onImportFromRepo(Number(selectedRepoId))
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : 'Could not import repository avatar.'
      )
    } finally {
      setImporting(false)
    }
  }

  return (
    <div className="flex flex-col gap-2.5">
      <div className="flex items-center gap-3.5 flex-wrap">
        <ProjectAvatar
          project={project}
          size="lg"
          avatarDataUrlOverride={avatarDataUrl}
          avatarColorOverride={avatarColor}
        />

        <div className="flex flex-col gap-2 min-w-0 flex-1">
          <div className="flex items-center gap-2 flex-wrap">
            <input
              ref={fileInputRef}
              type="file"
              accept="image/png,image/jpeg,image/webp"
              onChange={handleFileChange}
              className="hidden"
            />
            <button
              type="button"
              disabled={disabled || importing}
              onClick={() => fileInputRef.current?.click()}
              className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-semibold bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700/80 text-zinc-700 dark:text-zinc-200 hover:border-teal-500/60 hover:text-teal-700 dark:hover:text-teal-300 transition cursor-pointer disabled:opacity-50"
            >
              <ImagePlus size={13} />
              <span>{avatarDataUrl ? 'Replace image' : 'Upload image'}</span>
            </button>

            {onImportFromRepo && validRemoteRepos.length > 0 && (
              <div className="inline-flex items-center gap-1.5 flex-wrap">
                {validRemoteRepos.length > 1 && (
                  <select
                    value={selectedRepoId}
                    onChange={(e) => setSelectedRepoId(Number(e.target.value))}
                    disabled={disabled || importing}
                    aria-label="Choose repository for avatar import"
                    className="h-7 px-2 text-xs rounded-lg bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700/80 text-zinc-700 dark:text-zinc-200 focus:outline-none focus:border-teal-500 cursor-pointer max-w-[180px]"
                  >
                    {validRemoteRepos.map((r) => (
                      <option key={r.id} value={r.id}>
                        {r.full_name}
                      </option>
                    ))}
                  </select>
                )}
                <button
                  type="button"
                  disabled={disabled || importing || !selectedRepoId}
                  onClick={() => void handleImport()}
                  className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-semibold bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700/80 text-zinc-700 dark:text-zinc-200 hover:border-teal-500/60 hover:text-teal-700 dark:hover:text-teal-300 transition cursor-pointer disabled:opacity-50"
                >
                  {importing ? (
                    <Loader2 size={13} className="animate-spin" />
                  ) : (
                    <FolderGit2 size={13} />
                  )}
                  <span>
                    {importing ? 'Importing…' : 'Use repo avatar'}
                  </span>
                </button>
              </div>
            )}

            {avatarDataUrl && (
              <button
                type="button"
                disabled={disabled || importing}
                onClick={() => {
                  setError(null)
                  onChangeAvatarDataUrl(null)
                }}
                className="inline-flex items-center gap-1 px-2 py-1.5 rounded-lg text-xs font-medium text-zinc-500 hover:text-rose-600 dark:hover:text-rose-400 hover:bg-rose-500/10 transition cursor-pointer disabled:opacity-50"
              >
                <RotateCcw size={12} />
                <span>Remove image</span>
              </button>
            )}
          </div>

          {!avatarDataUrl && (
            <div className="flex items-center gap-1.5 flex-wrap">
              <span className="text-xs text-zinc-500 dark:text-zinc-400 mr-1">
                Accent:
              </span>
              {PROJECT_AVATAR_COLORS.map((c) => {
                const active = effectiveColor === c.id
                return (
                  <button
                    key={c.id}
                    type="button"
                    disabled={disabled}
                    title={c.label}
                    aria-label={`Avatar color ${c.label}`}
                    aria-pressed={active}
                    onClick={() => onChangeAvatarColor(c.id)}
                    className={`w-5 h-5 rounded-full ${c.swatch} transition cursor-pointer ${
                      active
                        ? 'ring-2 ring-offset-2 ring-teal-500 dark:ring-offset-zinc-900 scale-105'
                        : 'opacity-70 hover:opacity-100'
                    }`}
                  />
                )
              })}
            </div>
          )}
        </div>
      </div>

      {error && (
        <p className="text-xs text-rose-600 dark:text-rose-400 font-medium">
          {error}
        </p>
      )}

      {cropFile && (
        <AvatarCropModal
          file={cropFile}
          onCancel={() => setCropFile(null)}
          onApply={(dataUrl) => {
            setCropFile(null)
            setError(null)
            onChangeAvatarDataUrl(dataUrl)
          }}
          onError={setError}
        />
      )}
    </div>
  )
}
