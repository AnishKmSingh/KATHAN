import type { EvidenceItem } from '@/types/api'

/**
 * How the Evidence Vault groups evidence on screen. Grouping only affects the display: every item keeps
 * its own ID, file, hash and custody history, and the category the server stores does not change.
 */
export const EVIDENCE_GROUPS = [
  { id: 'cctv', label: 'CCTV Footage & Metadata', hint: 'Video footage (MP4, MOV, AVI, MKV) and camera event lists', upload: 'video' },
  { id: 'call', label: 'Call Recordings', hint: 'MP3 recordings and call detail records', upload: 'call' },
  { id: 'gps', label: 'GPS / Location Records', hint: 'Location history and GPS exports', upload: 'gps' },
  { id: 'wifi', label: 'Wi-Fi Connection Logs', hint: 'Network connection and disconnection logs', upload: 'wifi' },
  { id: 'device', label: 'Device Records', hint: 'Device activity logs', upload: 'device' },
  { id: 'audio', label: 'Audio Evidence', hint: 'MP3 audio other than calls', upload: 'audio' },
  { id: 'other', label: 'Other Evidence', hint: 'Documents and any other records', upload: 'other' },
] as const

export type EvidenceGroupId = (typeof EVIDENCE_GROUPS)[number]['id']

/** MP3 audio; WhatsApp and others save it as .mpeg. */
export const isAudioFile = (name: string) => /\.(mp3|mpeg|mpga)$/i.test(name)
export const isVideoFile = (name: string) => /\.(mp4|mov|avi|mkv)$/i.test(name)

type Grouped = Pick<EvidenceItem, 'category' | 'original_filename'>

export function groupOf(item: Grouped): EvidenceGroupId {
  switch (item.category) {
    case 'video':
    case 'cctv':
      return 'cctv'
    case 'call':
    case 'gps':
    case 'wifi':
    case 'device':
      return item.category
    default:
      // The server has no audio category: audio that is not a call is stored under "other".
      return isAudioFile(item.original_filename) ? 'audio' : 'other'
  }
}

export function groupEvidence<T extends Grouped>(items: T[]): Record<EvidenceGroupId, T[]> {
  const out: Record<EvidenceGroupId, T[]> = { cctv: [], call: [], gps: [], wifi: [], device: [], audio: [], other: [] }
  for (const item of items) out[groupOf(item)].push(item)
  return out
}

/** One status for a whole group. A problem in any file is shown before anything else. */
export function groupStatus(items: Pick<EvidenceItem, 'processing_status'>[]): { label: string; tone: string } | null {
  if (items.length === 0) return null
  const count = (status: string) => items.filter((i) => i.processing_status === status).length
  const failed = count('failed')
  if (failed) return { label: `${failed} failed`, tone: 'bg-danger-soft text-danger' }
  const partial = count('partially_processed')
  if (partial) return { label: `${partial} partially parsed`, tone: 'bg-warn-soft text-warn' }
  const pending = count('pending')
  if (pending) return { label: `${pending} pending`, tone: 'bg-subtle text-muted' }
  const stored = count('stored_only')
  if (stored === items.length) return { label: 'Stored', tone: 'bg-subtle text-ink-2' }
  return { label: stored ? 'Parsed and stored' : 'Parsed', tone: 'bg-ok-soft text-ok' }
}

/** Only CSV and JSON files are read into records; a count of 0 for a video or a recording would mislead. */
export const hasRecords = (item: Pick<EvidenceItem, 'record_count' | 'file_type'>) => item.record_count > 0 || item.file_type === 'csv' || item.file_type === 'json'

/** The upload category after a file is picked, starting from the one the investigator chose. */
export function categoryForFile(name: string, chosen: string): string {
  if (isVideoFile(name)) return 'video' // a video file can only be video evidence
  if (isAudioFile(name)) return chosen === 'call' ? 'call' : 'audio' // audio holds no records: a call, or plain audio
  if (chosen === 'video') return 'cctv'
  return chosen === 'audio' ? 'other' : chosen
}

/** Why this file cannot be uploaded under this category, or null. The server checks again. */
export function categoryProblem(name: string, category: string): string | null {
  if (category === 'audio' && !isAudioFile(name)) return 'Audio evidence must be an MP3 file. Choose another category for this file.'
  if (category === 'video' && !isVideoFile(name)) return 'CCTV / video must be a video file (MP4, MOV, AVI or MKV). Use CCTV metadata for event lists.'
  if (category !== 'video' && isVideoFile(name)) return 'Video files (MP4, MOV, AVI, MKV) belong under CCTV / video.'
  return null
}

/** The category name the server knows. */
export const serverCategory = (category: string) => (category === 'audio' ? 'other' : category)
