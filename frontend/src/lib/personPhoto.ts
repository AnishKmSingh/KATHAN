import { useEffect, useState } from 'react'
import { api } from '@/lib/api'

/*
 * Person photographs are never public URLs: they are downloaded with the session token
 * and shown from an in-memory object URL. Each version is fetched once per page load.
 */
const cache = new Map<string, Promise<string | null>>()
const latest = new Map<string, string>() // person id -> cache key in use

function loadPhoto(personId: string, version: string): Promise<string | null> {
  const key = `${personId}:${version}`
  const old = latest.get(personId)
  if (old && old !== key) {
    // A replaced or removed photo: free the old copy.
    void cache.get(old)?.then((url) => url && URL.revokeObjectURL(url))
    cache.delete(old)
  }
  latest.set(personId, key)
  let entry = cache.get(key)
  if (!entry) {
    entry = api
      .get<Blob>(`/persons/${personId}/photo`, { responseType: 'blob' })
      .then((r) => URL.createObjectURL(r.data))
      .catch(() => {
        cache.delete(key) // try again next time
        return null
      })
    cache.set(key, entry)
  }
  return entry
}

/** Object URL of the person's photograph, or null while loading / when there is none. */
export function usePersonPhoto(personId: string, version: string | null | undefined): string | null {
  const [loaded, setLoaded] = useState<{ key: string; url: string | null } | null>(null)
  const key = version ? `${personId}:${version}` : null
  useEffect(() => {
    if (!version) return
    let live = true
    void loadPhoto(personId, version).then((url) => live && setLoaded({ key: `${personId}:${version}`, url }))
    return () => {
      live = false
    }
  }, [personId, version])
  return key && loaded?.key === key ? loaded.url : null
}

export function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean)
  if (parts.length === 0) return '?'
  const first = parts[0][0] ?? ''
  const last = parts.length > 1 ? parts[parts.length - 1][0] : ''
  return (first + last).toUpperCase()
}
