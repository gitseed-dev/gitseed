import type { User } from '../types'

export class ApiError extends Error {
  readonly status: number
  readonly detail: string

  constructor(status: number, detail: string) {
    super(detail)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
  }
}

export interface HealthCheckResponse {
  status: 'ok' | 'degraded'
  service: string
  version: string
  environment: string
  database: string
  redis: string
}

let unauthorizedHandler: (() => void) | null = null

export function setOnUnauthorized(handler: (() => void) | null): void {
  unauthorizedHandler = handler
}

export function notifyUnauthorized(): void {
  unauthorizedHandler?.()
}

export interface RequestOptions extends Omit<RequestInit, 'body'> {
  body?: unknown
  timeoutMs?: number
  skipUnauthorizedHook?: boolean
}

export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { body, timeoutMs, skipUnauthorizedHook = false, headers: customHeaders, ...init } = options

  const controller = new AbortController()
  const timeoutId =
    typeof timeoutMs === 'number' && timeoutMs > 0
      ? setTimeout(() => controller.abort(), timeoutMs)
      : null

  const headers: Record<string, string> = {
    Accept: 'application/json',
    'X-GitSeed-CSRF': '1',
    ...(customHeaders as Record<string, string> | undefined),
  }

  let serializedBody: BodyInit | undefined
  if (body !== undefined) {
    headers['Content-Type'] = 'application/json'
    serializedBody = JSON.stringify(body)
  }

  const effectiveSignal =
    init.signal && typeof AbortSignal.any === 'function'
      ? AbortSignal.any([init.signal, controller.signal])
      : (init.signal ?? controller.signal)

  try {
    const res = await fetch(path, {
      ...init,
      credentials: 'include',
      headers,
      body: serializedBody,
      signal: effectiveSignal,
    })

    if (res.status === 204) {
      return undefined as T
    }

    const contentType = res.headers.get('content-type') || ''
    const isJson = contentType.includes('application/json')

    if (!res.ok) {
      let detail = `Request failed (HTTP ${res.status})`
      if (isJson) {
        try {
          const errData = (await res.json()) as { detail?: unknown }
          if (typeof errData?.detail === 'string') {
            detail = errData.detail
          } else if (Array.isArray(errData?.detail) && errData.detail.length > 0) {
            const first = errData.detail[0] as { msg?: string }
            if (first?.msg) detail = first.msg
          }
        } catch {
          // ignore JSON parse failure
        }
      }

      if (res.status === 401 && !skipUnauthorizedHook && unauthorizedHandler) {
        unauthorizedHandler()
      }

      throw new ApiError(res.status, detail)
    }

    if (!isJson) {
      throw new ApiError(res.status, 'Expected JSON response from control plane API.')
    }

    return (await res.json()) as T
  } catch (err) {
    if (err instanceof ApiError) {
      throw err
    }
    if (err instanceof Error && err.name === 'AbortError') {
      throw new ApiError(0, `Connection timed out (${timeoutMs ?? 0}ms)`)
    }
    throw new ApiError(
      0,
      err instanceof Error ? err.message : 'Unable to reach GitSeed Control Plane API.'
    )
  } finally {
    if (timeoutId !== null) {
      clearTimeout(timeoutId)
    }
  }
}

export function isValidUser(data: unknown): data is User {
  if (!data || typeof data !== 'object') return false
  const candidate = data as Record<string, unknown>
  return (
    typeof candidate.id === 'string' &&
    candidate.id.length > 0 &&
    typeof candidate.email === 'string' &&
    candidate.email.includes('@') &&
    (candidate.org_role === 'admin' || candidate.org_role === 'member')
  )
}

export const systemApi = {
  health: (timeoutMs = 4000) =>
    request<HealthCheckResponse>('/healthz', { timeoutMs, skipUnauthorizedHook: true }),
}

