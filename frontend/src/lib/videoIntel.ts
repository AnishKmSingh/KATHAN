import { Bike, Bus, Car, CarFront, RectangleHorizontal, ScanFace, Shapes, Truck, UserRound, type LucideIcon } from 'lucide-react'
import type { VideoDetection, VideoJob, VideoReviewStatus } from '@/types/api'

/** The five search targets. Only the first two are available in this stage; the others say so honestly. */
export const SEARCH_MODES: { id: string; label: string; icon: LucideIcon; available: boolean; note?: string }[] = [
  { id: 'person', label: 'Person', icon: UserRound, available: true },
  { id: 'vehicle', label: 'Vehicle', icon: CarFront, available: true },
  {
    id: 'plate', label: 'Registration number', icon: RectangleHorizontal, available: false,
    note: 'Number-plate reading (RapidOCR) is the next stage. It is not built yet, so no plate is read or guessed.',
  },
  {
    id: 'face', label: 'Reference face', icon: ScanFace, available: false,
    note: 'Search by an authorised reference photograph (OpenCV YuNet + SFace) comes after number plates. Nobody is identified until then.',
  },
  {
    id: 'object', label: 'Object', icon: Shapes, available: false,
    note: 'Only people and vehicles are analysed so far. Other object types the model knows (bags, phones…) can be added; arbitrary objects cannot be recognised without a suitable model.',
  },
]

export const VEHICLE_TYPES: { id: string; label: string; icon: LucideIcon }[] = [
  { id: 'car', label: 'Car', icon: Car },
  { id: 'motorcycle', label: 'Motorcycle', icon: Bike },
  { id: 'bicycle', label: 'Bicycle', icon: Bike },
  { id: 'bus', label: 'Bus', icon: Bus },
  { id: 'truck', label: 'Truck', icon: Truck },
]

export const LABEL_NAME: Record<string, string> = {
  person: 'Person', car: 'Car', motorcycle: 'Motorcycle', bicycle: 'Bicycle', bus: 'Bus', truck: 'Truck',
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
