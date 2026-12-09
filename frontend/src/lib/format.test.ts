import { describe, expect, it } from 'vitest'
import { humanizeSeconds, isoToLocalInput, localInputToIso } from './format'

describe('format helpers', () => {
  it('converts a case-local input to UTC ISO and back', () => {
    const iso = localInputToIso('2026-11-14T23:30', 'Asia/Kolkata')
    expect(iso).toBe('2026-11-14T18:00:00.000Z')
    expect(isoToLocalInput(iso!, 'Asia/Kolkata')).toBe('2026-11-14T23:30')
  })

  it('humanizes durations', () => {
    expect(humanizeSeconds(94)).toMatch(/1 min/)
    expect(humanizeSeconds(30)).toMatch(/30 s/)
  })
})
