import { tzOffsetMinutes } from '@/lib/format'

export const ICON = 28 // size of an event's icon
export const SLOT = 160 // width an event needs: icon, gap and label
export const ROWS = 2 // events of one lane can sit on two levels, so fewer have to be grouped

const SEC = 1000
const MIN = 60 * SEC
const HOUR = 60 * MIN
const DAY = 24 * HOUR
const STEPS = [
  SEC, 2 * SEC, 5 * SEC, 10 * SEC, 15 * SEC, 30 * SEC,
  MIN, 2 * MIN, 5 * MIN, 10 * MIN, 15 * MIN, 30 * MIN,
  HOUR, 2 * HOUR, 3 * HOUR, 6 * HOUR, 12 * HOUR,
  DAY, 2 * DAY, 7 * DAY, 30 * DAY, 90 * DAY, 365 * DAY,
]

/** The smallest round interval that leaves at least `gap` pixels between two marks. */
export const axisStep = (pxPerMs: number, gap = 96) => STEPS.find((s) => s * pxPerMs >= gap) ?? STEPS[STEPS.length - 1]

/** Marks between two instants, on round clock times of the case timezone (also across midnight and clock changes). */
export function axisTicks(from: number, to: number, step: number, tz: string): number[] {
  const offset = (t: number) => tzOffsetMinutes(tz, new Date(Math.floor(t / SEC) * SEC)) * MIN
  const out: number[] = []
  for (let local = Math.ceil((from + offset(from)) / step) * step; ; local += step) {
    const t = local - offset(local - offset(from))
    if (t > to) return out
    if (t >= from && t !== out[out.length - 1]) out.push(t)
  }
}

export interface Placed<T> {
  /** One event, or several that are too close together to show separately. */
  events: T[]
  /** Where the (first) event's exact time is. */
  x: number
  row: number
  /** The label is on the left, because there is no room for it on the right. */
  flip: boolean
}

/**
 * Place the events of one lane (in time order) so that no icon or label overlaps another.
 * An event that does not fit on any level joins the group before it.
 */
export function placeLane<T>(events: T[], x: (e: T) => number, width: number): Placed<T>[] {
  const out: Placed<T>[] = []
  const ends: number[] = Array(ROWS).fill(-Infinity)
  for (const e of events) {
    const at = x(e)
    const flip = at - ICON / 2 + SLOT > width
    const start = flip ? at + ICON / 2 - SLOT : at - ICON / 2
    const last = out[out.length - 1]
    const row = ends.findIndex((end) => start >= end)
    // Events at the very same time always belong together, so a group can never hide a lone twin beside it.
    if (last && (row < 0 || at - last.x < 1)) {
      last.events.push(e)
      continue
    }
    ends[Math.max(row, 0)] = start + SLOT
    out.push({ events: [e], x: at, row: Math.max(row, 0), flip })
  }
  return out
}
