import { describe as group, expect, it } from 'vitest'
import type { ClothingPerson } from '@/types/api'
import { describe, itemsSeen, joinColours, splitByMatch, splitColours } from './clothing'

const person = (matched: number, partial: number, compared: number): ClothingPerson => ({
  appearance_id: `${matched}-${partial}`, number: 1, evidence_id: 'e', evidence_code: 'EV-1', video_title: 'v', camera_id: null, camera_location: null,
  start_seconds: 0, end_seconds: 1, best_seconds: 0, recorded_start: null, recorded_end: null, items: [], matched, partial,
  no_match: compared - matched - partial, compared, low_light: false,
})

group('clothing helpers', () => {
  it('splits and joins two colours', () => {
    expect(splitColours('red/white')).toEqual(['red', 'white'])
    expect(splitColours(null)).toEqual(['', ''])
    expect(joinColours('red', 'white')).toBe('red/white')
    expect(joinColours('red', 'red')).toBe('red')
    expect(joinColours('', '')).toBeNull()
  })

  it('describes what was described', () => {
    expect(describe({ top_colour: 'black', bottom_colour: null, headwear_colour: 'white', carried: ['laptop bag'] }))
      .toBe('top black; cap/headwear white; carrying laptop bag')
  })

  it('counts items, never a percentage', () => {
    expect(itemsSeen(person(1, 1, 3))).toBe('1 of 3 described items seen, 1 partly')
    expect(itemsSeen(person(1, 0, 1))).not.toMatch(/%/)
  })

  it('separates people who fit from the rest', () => {
    const r = splitByMatch([person(1, 0, 1), person(0, 1, 1), person(0, 0, 1)])
    expect(r.fitting).toHaveLength(2)
    expect(r.others).toHaveLength(1)
  })
})
