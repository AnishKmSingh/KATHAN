import { Bike, Box, Bus, Car, CarFront, RectangleHorizontal, ScanFace, Shapes, Truck, UserRound, type LucideIcon } from 'lucide-react'
import type { PlateEvidence, PlateStatus, TargetKind, TargetMatch, TargetReviewStatus, VideoDetection, VideoJob, VideoReviewStatus } from '@/types/api'

/** Ways to search one analysed video. Face and object search are later stages and say so honestly. */
export const SEARCH_MODES: { id: string; label: string; icon: LucideIcon; available: boolean; note?: string; onPersonCard?: boolean }[] = [
  { id: 'person', label: 'Person', icon: UserRound, available: true },
  { id: 'vehicle', label: 'Vehicle', icon: CarFront, available: true },
  { id: 'plate', label: 'Registration number', icon: RectangleHorizontal, available: true },
  {
    id: 'face', label: 'Reference face', icon: ScanFace, available: false, onPersonCard: true,
    note: 'Face search by reference photo is on each person\'s card: Case → Overview → People → Find in CCTV',
  },
  {
    id: 'object', label: 'Object', icon: Shapes, available: true,
    note: 'Chairs, laptops, bags, phones and a few other everyday objects. Videos analysed before objects were added must be analysed again.',
  },
]

export const VEHICLE_TYPES: { id: string; label: string; icon: LucideIcon }[] = [
  { id: 'car', label: 'Car', icon: Car },
  { id: 'motorcycle', label: 'Motorcycle', icon: Bike },
  { id: 'bicycle', label: 'Bicycle', icon: Bike },
  { id: 'bus', label: 'Bus', icon: Bus },
  { id: 'truck', label: 'Truck', icon: Truck },
]

/** Everyday objects the detector looks for. It cannot tell an object's brand or owner. */
export const OBJECT_TYPES: { id: string; label: string }[] = [
  { id: 'laptop', label: 'Laptop' },
  { id: 'backpack', label: 'Backpack' },
  { id: 'handbag', label: 'Handbag' },
  { id: 'suitcase', label: 'Suitcase' },
  { id: 'cell phone', label: 'Phone' },
  { id: 'chair', label: 'Chair' },
  { id: 'keyboard', label: 'Keyboard' },
  { id: 'mouse', label: 'Mouse' },
  { id: 'bottle', label: 'Bottle' },
  { id: 'book', label: 'Book' },
]

export const LABEL_NAME: Record<string, string> = {
  person: 'Person', car: 'Car', motorcycle: 'Motorcycle', bicycle: 'Bicycle', bus: 'Bus', truck: 'Truck',
  ...Object.fromEntries(OBJECT_TYPES.map((o) => [o.id, o.label])),
}

/** The worker's real stages, in order. Detection and tracking happen together, frame by frame. */
export const ANALYSIS_STAGES: { id: string; label: string }[] = [
  { id: 'queued', label: 'Waiting for the video worker' },
  { id: 'checking_integrity', label: 'Checking the original (SHA-256)' },
  { id: 'reading_video', label: 'Reading video metadata' },
  { id: 'loading_model', label: 'Loading the detection model' },
  { id: 'detecting', label: 'Extracting frames, detecting and tracking' },
  { id: 'saving_results', label: 'Generating timestamps and thumbnails' },
  { id: 'preparing_playback', label: 'Preparing a browser-playable copy' },
  { id: 'verifying_original', label: 'Confirming the original is unchanged' },
]

export function stageState(job: Pick<VideoJob, 'stage' | 'status'>, stage: string): 'done' | 'current' | 'todo' | 'skipped' {
  const order = ANALYSIS_STAGES.map((s) => s.id)
  if (job.status === 'completed') return stage === 'preparing_playback' ? 'skipped' : 'done'
  const at = order.indexOf(job.stage)
  const i = order.indexOf(stage)
  if (at < 0) return 'todo'
  if (i < at) return stage === 'preparing_playback' && job.stage === 'verifying_original' ? 'skipped' : 'done'
  return i === at ? 'current' : 'todo'
}

export const REVIEW: Record<VideoReviewStatus, { label: string; tone: string }> = {
  unreviewed: { label: 'Not reviewed', tone: 'bg-subtle text-ink-2' },
  needs_review: { label: 'Requires review', tone: 'bg-warn-soft text-warn' },
  confirmed: { label: 'Investigator confirmed', tone: 'bg-ok-soft text-ok' },
  rejected: { label: 'Rejected', tone: 'bg-danger-soft text-danger' },
}

/** "m:ss.s" (or "h:mm:ss.s") for a position in a video, to a tenth of a second. */
export function clock(seconds: number): string {
  const tenths = Math.round(seconds * 10)
  const s = Math.floor(tenths / 10)
  const h = Math.floor(s / 3600)
  const mm = String(Math.floor((s % 3600) / 60)).padStart(2, '0')
  const ss = String(s % 60).padStart(2, '0')
  return `${h ? `${h}:` : ''}${mm}:${ss}.${tenths % 10}`
}

/** "1:05" or "75" typed by the investigator -> seconds; null when empty or not a time. */
export function parseClock(text: string): number | null {
  const t = text.trim()
  if (!t) return null
  if (!/^\d+(:\d{1,2}){0,2}(\.\d+)?$/.test(t)) return null
  return t.split(':').reduce((acc, part) => acc * 60 + Number(part), 0)
}

/** Where the picture sits inside a <video> element (object-fit: contain leaves bars on two sides). */
export function pictureRect(elementW: number, elementH: number, videoW: number, videoH: number) {
  if (!elementW || !elementH || !videoW || !videoH) return { x: 0, y: 0, scale: 0 }
  const scale = Math.min(elementW / videoW, elementH / videoH)
  return { x: (elementW - videoW * scale) / 2, y: (elementH - videoH * scale) / 2, scale }
}

/**
 * The boxes to draw at time `t`: for each track, its detection nearest to `t`, if that detection is within
 * `tolerance` seconds (half the sampling interval, so a box never lingers after the object left).
 */
export function boxesAt(detections: VideoDetection[], t: number, tolerance: number): VideoDetection[] {
  const best = new Map<number, VideoDetection>()
  for (const d of detections) {
    const gap = Math.abs(d.seconds - t)
    if (gap > tolerance) continue
    const prev = best.get(d.track_id)
    if (!prev || gap < Math.abs(prev.seconds - t)) best.set(d.track_id, d)
  }
  return [...best.values()]
}

/** 1st, 2nd, 3rd, 4th, 11th, 12th, 22nd... */
export function ordinal(n: number) {
  const tens = n % 100
  const suffix = tens >= 11 && tens <= 13 ? 'th' : ({ 1: 'st', 2: 'nd', 3: 'rd' } as Record<number, string>)[n % 10] ?? 'th'
  return `${n}${suffix}`
}

export function percent(value: number) {
  return `${Math.round(value * 100)}%`
}

export function duration(seconds: number | null | undefined) {
  if (seconds == null) return '—'
  if (seconds < 60) return `${seconds.toFixed(1)} s`
  const m = Math.floor(seconds / 60)
  const s = Math.round(seconds % 60)
  return m >= 60 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${m} min ${s} s`
}

// ---- number plates and target search (stage 2) ----

/** DL8CAF1234 -> "DL 8 CAF 1234" (the same rule as the backend's plates.display). */
export function plateDisplay(text: string | null | undefined): string {
  if (!text) return ''
  const std = /^([A-Z]{2})(\d{1,2})([A-Z]{0,3})(\d{4})$/.exec(text)
  if (std) return std.slice(1).filter(Boolean).join(' ')
  const bh = /^(\d{2})(BH)(\d{4})([A-Z]{1,2})$/.exec(text)
  return bh ? bh.slice(1).join(' ') : text
}

/** What an investigator types, as plate characters ('?' = unknown character). */
export function normalisePlate(text: string): string {
  return text.toUpperCase().replace(/[^A-Z0-9?]/g, '')
}

export const PLATE_STATUS: Record<PlateStatus, { label: string; tone: string; hint: string }> = {
  read: { label: 'Plate read', tone: 'bg-ok-soft text-ok', hint: 'Every character agreed across at least two frames, or one clean read.' },
  uncertain: { label: 'Uncertain reading', tone: 'bg-warn-soft text-warn', hint: 'Frames disagreed on some characters, or only one weak read. Check the plate image.' },
  partial: { label: 'Partly legible', tone: 'bg-warn-soft text-warn', hint: 'Only some characters could be read.' },
  none: { label: 'Plate not legible', tone: 'bg-subtle text-muted', hint: 'No plate found, or too small or blurred to read.' },
}

export const PLATE_MATCH: Record<'exact' | 'close' | 'partial', { label: string; tone: string; hint: string }> = {
  exact: { label: 'Exact registration match', tone: 'bg-ok-soft text-ok', hint: 'Every character agrees and the plate was read clearly.' },
  close: { label: 'Close reading', tone: 'bg-warn-soft text-warn', hint: 'Differs by a character or two, often an OCR mix-up such as O/0 or B/8. Check the plate image.' },
  partial: { label: 'Partial plate', tone: 'bg-info-soft text-info', hint: 'Only part of the plate was legible, and that part occurs in the registration.' },
}

/** Multi-frame plate evidence. Rules over the frames' readings, not calibrated probabilities. */
export const PLATE_EVIDENCE: Record<PlateEvidence, { label: string; tone: string; hint: string }> = {
  high: {
    label: 'High-confidence candidate',
    tone: 'bg-ok-soft text-ok',
    hint: 'Every character agreed in at least three frames, and at least two frames read the whole number. Still needs an investigator to confirm.',
  },
  possible: { label: 'Possible match', tone: 'bg-brand-soft text-brand-strong', hint: 'Every character agreed in at least two frames, or one clean read. Check the plate images.' },
  uncertain: { label: 'Uncertain reading', tone: 'bg-warn-soft text-warn', hint: 'Frames disagreed on some characters. Unknown characters are shown as ?.' },
  insufficient: { label: 'Insufficient visual evidence', tone: 'bg-subtle text-muted', hint: 'No frame gave a valid registration. The vehicle can neither be matched nor ruled out by its plate.' },
}

export const MATCH_LABEL_TONE: Record<string, string> = {
  'High-confidence candidate': 'bg-ok-soft text-ok',
  'Possible match': 'bg-brand-soft text-brand-strong',
  'Uncertain reading': 'bg-warn-soft text-warn',
  'Insufficient visual evidence': 'bg-subtle text-muted',
}

export const OCR_VARIANT: Record<string, string> = {
  plain: 'as recorded',
  rec_only: 'single-line read',
  enhanced: 'contrast enhanced',
  enhanced_rec_only: 'contrast enhanced, single-line read',
}

export const SIMILARITY_BAND: Record<'high' | 'medium' | 'low', { label: string; tone: string }> = {
  high: { label: 'High visual similarity', tone: 'bg-brand-soft text-brand-strong' },
  medium: { label: 'Medium visual similarity', tone: 'bg-subtle text-ink-2' },
  low: { label: 'Low visual similarity', tone: 'bg-subtle text-muted' },
}

export const TARGET_REVIEW: Record<TargetReviewStatus, { label: string; tone: string }> = {
  confirmed: { label: 'Confirmed as the target', tone: 'bg-ok-soft text-ok' },
  rejected: { label: 'Not the target', tone: 'bg-danger-soft text-danger' },
  needs_review: { label: 'Needs further review', tone: 'bg-warn-soft text-warn' },
}

export const TARGET_KINDS: { id: TargetKind; label: string; icon: LucideIcon; available: boolean; note?: string }[] = [
  { id: 'vehicle', label: 'Vehicle', icon: CarFront, available: true },
  { id: 'person', label: 'Person', icon: UserRound, available: false, note: 'Reference-face search is the next stage.' },
  { id: 'object', label: 'Object', icon: Box, available: false, note: 'Reference-object search comes after person search.' },
]

export const VEHICLE_COLOURS = ['white', 'silver/grey', 'black/dark', 'red', 'orange', 'yellow', 'green', 'blue', 'brown']

/** Order of a match list as the investigator reads it: confirmed first, then undecided, rejected last. */
export function reviewRank(m: Pick<TargetMatch, 'review'>): number {
  return m.review?.status === 'confirmed' ? 0 : m.review?.status === 'rejected' ? 2 : 1
}

export const LAST_SEEN_LEAD = 5 // seconds shown before the person is last seen, so the investigator sees them leave

/** Where "Last seen" opens the video: a few seconds before the last sighting, never before the start; null if unknown. */
export function lastSeenStart(moment: { last_seen_seconds?: number | null } | null | undefined): number | null {
  const at = moment?.last_seen_seconds
  return typeof at === 'number' && Number.isFinite(at) ? Math.max(0, at - LAST_SEEN_LEAD) : null
}
