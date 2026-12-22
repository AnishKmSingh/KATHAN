// Formatting helpers. All times are shown in the CASE timezone, never the browser's.

export function formatDateTime(iso: string | null | undefined, tz: string, opts: { seconds?: boolean; date?: boolean } = {}) {
  if (!iso) return '—'
  const { seconds = false, date = true } = opts
  return new Intl.DateTimeFormat('en-GB', {
    timeZone: tz,
    day: date ? '2-digit' : undefined,
    month: date ? 'short' : undefined,
    year: date ? 'numeric' : undefined,
    hour: '2-digit',
    minute: '2-digit',
    second: seconds ? '2-digit' : undefined,
    hour12: false,
  }).format(new Date(iso))
}

export function formatTime(iso: string | null | undefined, tz: string, seconds = false) {
  return formatDateTime(iso, tz, { seconds, date: false })
}

export function formatDate(iso: string | null | undefined, tz?: string) {
  if (!iso) return '—'
  const d = iso.length === 10 ? new Date(`${iso}T12:00:00Z`) : new Date(iso)
  return new Intl.DateTimeFormat('en-GB', { timeZone: tz ?? 'UTC', day: '2-digit', month: 'short', year: 'numeric' }).format(d)
}

export function tzAbbrev(tz: string, at = new Date()) {
  const part = new Intl.DateTimeFormat('en-GB', { timeZone: tz, timeZoneName: 'short' })
    .formatToParts(at)
    .find((p) => p.type === 'timeZoneName')
  return part?.value ?? tz
}

export function relativeTime(iso: string | null | undefined) {
  if (!iso) return '—'
  const diff = (Date.now() - new Date(iso).getTime()) / 1000
  const rtf = new Intl.RelativeTimeFormat('en', { numeric: 'auto' })
  if (Math.abs(diff) < 60) return 'just now'
  if (Math.abs(diff) < 3600) return rtf.format(-Math.round(diff / 60), 'minute')
  if (Math.abs(diff) < 86400) return rtf.format(-Math.round(diff / 3600), 'hour')
  return rtf.format(-Math.round(diff / 86400), 'day')
}

export function humanizeSeconds(seconds: number | null | undefined) {
  if (seconds === null || seconds === undefined) return '—'
  const s = Math.abs(Math.round(seconds))
  if (s < 60) return `${s} s`
  const m = Math.floor(s / 60)
  if (m < 60) return `${m} min${s % 60 && m < 10 ? ` ${s % 60} s` : ''}`
  const h = Math.floor(m / 60)
  return `${h} h ${m % 60} min`
}

export function formatBytes(bytes: number | null | undefined) {
  if (!bytes && bytes !== 0) return '—'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`
}

/** Offset (minutes) of `tz` at the given instant. */
export function tzOffsetMinutes(tz: string, instant: Date) {
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat('en-US', {
      timeZone: tz,
      hourCycle: 'h23',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
    })
      .formatToParts(instant)
      .map((p) => [p.type, p.value]),
  )
  const asUtc = Date.UTC(+parts.year, +parts.month - 1, +parts.day, +parts.hour, +parts.minute, +parts.second)
  return (asUtc - instant.getTime()) / 60000
}

/** "2026-03-14T23:00" or "2026-03-14T23:00:15" typed in the case timezone -> ISO string with UTC instant. */
export function localInputToIso(value: string, tz: string): string | null {
  if (!value) return null
  const [d, t] = value.split('T')
  const [y, mo, da] = d.split('-').map(Number)
  const [h, mi, sec = 0] = t.split(':').map(Number)
  const guess = Date.UTC(y, mo - 1, da, h, mi, sec)
  const offset = tzOffsetMinutes(tz, new Date(guess))
  return new Date(guess - offset * 60000).toISOString()
}

/** ISO instant -> "YYYY-MM-DDTHH:mm" (":ss" too with `seconds`) in the case timezone, for date-time inputs. */
export function isoToLocalInput(iso: string | null | undefined, tz: string, seconds = false): string {
  if (!iso) return ''
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat('en-CA', {
      timeZone: tz,
      hourCycle: 'h23',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
    })
      .formatToParts(new Date(iso))
      .map((p) => [p.type, p.value]),
  )
  return `${parts.year}-${parts.month}-${parts.day}T${parts.hour}:${parts.minute}${seconds ? `:${parts.second}` : ''}`
}

/** "1 claim", "2 claims" */
export function count(n: number, noun: string) {
  return `${n} ${noun}${n === 1 ? '' : 's'}`
}

/** "mm:ss" or "h:mm:ss" for a position in a video. */
export function videoTime(seconds: number) {
  const s = Math.floor(seconds)
  const h = Math.floor(s / 3600)
  const mm = String(Math.floor((s % 3600) / 60)).padStart(h ? 2 : 1, '0')
  const ss = String(s % 60).padStart(2, '0')
  return h ? `${h}:${mm}:${ss}` : `${mm}:${ss}`
}
