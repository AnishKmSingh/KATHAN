import axios, { AxiosError } from 'axios'

const TOKEN_KEY = 'kathan.token'

export const api = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL ?? '/api',
  timeout: 120_000,
})

/** A large video (up to 2 GB) can take a long time to upload on a slow connection. */
export const VIDEO_UPLOAD_TIMEOUT = 30 * 60_000

/** Transcribing a long recording can take minutes; the server itself gives up after five. */
export const TRANSCRIPTION_TIMEOUT = 330_000

/** Extracting many claims can take minutes; the server itself gives up after four. */
export const EXTRACTION_TIMEOUT = 270_000

/** Gap analysis: a correlation run, then one AI call per new policy document and one for the gaps. */
export const GAP_ANALYSIS_TIMEOUT = 10 * 60_000

export const tokenStore = {
  get: () => localStorage.getItem(TOKEN_KEY),
  set: (token: string) => localStorage.setItem(TOKEN_KEY, token),
  clear: () => localStorage.removeItem(TOKEN_KEY),
}

api.interceptors.request.use((config) => {
  const token = tokenStore.get()
  if (token) config.headers.Authorization = `Bearer ${token}`
  return config
})

let onUnauthorized: (() => void) | null = null
export function setUnauthorizedHandler(handler: () => void) {
  onUnauthorized = handler
}

api.interceptors.response.use(
  (response) => response,
  (error: AxiosError) => {
    if (error.response?.status === 401 && !error.config?.url?.startsWith('/auth/')) {
      onUnauthorized?.()
    }
    return Promise.reject(error)
  },
)

/** Turn any API error into a readable message. */
export function errorMessage(error: unknown): string {
  if (axios.isAxiosError(error)) {
    const detail = (error.response?.data as { detail?: unknown } | undefined)?.detail
    if (typeof detail === 'string') return detail
    if (Array.isArray(detail) && detail.length) {
      return detail
        .map((d: { loc?: (string | number)[]; msg?: string }) => `${(d.loc ?? []).slice(-1).join('')}: ${d.msg}`)
        .join('; ')
    }
    if (error.code === 'ECONNABORTED') return 'The request timed out.'
    if (!error.response) return 'Cannot reach the KATHAN backend. Is it running?'
    return `Request failed (HTTP ${error.response.status}).`
  }
  return error instanceof Error ? error.message : 'Unexpected error.'
}

/** Download a protected file (sends the session token) and save it with its filename. */
export async function downloadFile(url: string, fallbackName: string) {
  const response = await api.get<Blob>(url, { responseType: 'blob' })
  const disposition = String(response.headers['content-disposition'] ?? '')
  const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(disposition)
  const name = match ? decodeURIComponent(match[1]) : fallbackName
  const href = URL.createObjectURL(response.data)
  const a = document.createElement('a')
  a.href = href
  a.download = name
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(href), 10_000)
}
