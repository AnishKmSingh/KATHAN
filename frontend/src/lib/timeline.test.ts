import { describe, expect, it } from 'vitest'
import { axisStep, axisTicks, ICON, placeLane, SLOT } from './timeline'

const at = (iso: string) => new Date(iso).getTime()
const clock = (t: number, tz: string) => new Intl.DateTimeFormat('en-GB', { timeZone: tz, hour: '2-digit', minute: '2-digit', second: '2-digit' }).format(t)
const place = (xs: number[], width = 2000) => placeLane(xs, (v) => v, width)

describe('timeline axis', () => {
  it('goes from hours down to seconds as the timeline is zoomed in', () => {
    expect(axisStep(1000 / (6 * 3600_000))).toBe(3600_000)
    expect(axisStep(1000 / 3600_000)).toBe(10 * 60_000)
    expect(axisStep(1000 / 60_000)).toBe(10_000)
    expect(axisStep(1000 / 5_000)).toBe(1000)
  })

  it('puts marks on round times of the case timezone, across midnight', () => {
    const t = axisTicks(at('2026-12-10T17:10:00Z'), at('2026-12-10T20:00:00Z'), 3600_000, 'Asia/Kolkata')
    expect(t.map((x) => clock(x, 'Asia/Kolkata'))).toEqual(['23:00:00', '00:00:00', '01:00:00'])
  })

  it('keeps round times when the clocks change', () => {
    const t = axisTicks(at('2026-03-28T22:30:00Z'), at('2026-03-29T12:00:00Z'), 6 * 3600_000, 'Europe/Berlin')
    expect(t.map((x) => clock(x, 'Europe/Berlin'))).toEqual(['00:00:00', '06:00:00', '12:00:00'])
  })
})

describe('placing events in a lane', () => {
  it('never lets two icons or labels overlap, and loses no event', () => {
    for (let seed = 1; seed < 60; seed++) {
      let s = seed
      const random = () => (s = (s * 16807) % 2147483647) / 2147483647
      const width = 400 + random() * 3000
      const xs = Array.from({ length: 90 }, () => 20 + random() ** 2 * (width - 40)).sort((a, b) => a - b)
      const placed = place(xs, width)
      expect(placed.flatMap((p) => p.events)).toEqual(xs)
      const boxes = placed.map((p) => ({ row: p.row, from: p.flip ? p.x + ICON / 2 - SLOT : p.x - ICON / 2 }))
      for (const a of boxes) for (const b of boxes) if (a !== b && a.row === b.row) expect(Math.abs(a.from - b.from)).toBeGreaterThanOrEqual(SLOT)
      for (const p of placed) if (!p.flip) expect(p.x - ICON / 2 + SLOT).toBeLessThanOrEqual(width)
    }
  })

  it('uses both levels before it groups', () => {
    expect(place([100, 120]).map((p) => p.row)).toEqual([0, 1])
    expect(place([100, 120, 140]).map((p) => p.events.length)).toEqual([1, 2])
    expect(place([100, 100, 100]).map((p) => p.events.length)).toEqual([3])
  })

  it('turns the label to the left near the right edge', () => {
    expect(place([100, 1950]).map((p) => p.flip)).toEqual([false, true])
  })
})
