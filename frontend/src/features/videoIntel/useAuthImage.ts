import { useEffect, useState } from 'react'
import { api } from '@/lib/api'

/*
 * Thumbnails are never public URLs: each is downloaded with the session token and shown from memory.
 */
const imageCache = new Map<string, Promise<string | null>>()

export function useAuthImage(url: string | null): string | null | undefined {
  const [state, setState] = useState<{ url: string; src: string | null } | null>(null)
  useEffect(() => {
    if (!url) return
    let live = true
    let entry = imageCache.get(url)
    if (!entry) {
      entry = api
        .get<Blob>(url, { responseType: 'blob' })
        .then((r) => URL.createObjectURL(r.data))
        .catch(() => {
          imageCache.delete(url)
          return null
        })
      imageCache.set(url, entry)
    }
    void entry.then((src) => live && setState({ url, src }))
    return () => {
      live = false
    }
  }, [url])
  if (!url) return null
  return state?.url === url ? state.src : undefined // undefined: still loading
}
