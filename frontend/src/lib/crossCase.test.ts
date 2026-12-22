import { describe, expect, it } from 'vitest'
import { MATCH_CLASS, mapPositions, SEARCH_KINDS } from './crossCase'

describe('connection map', () => {
  it('puts two cases on either side of the person', () => {
    expect(mapPositions(2)).toEqual([{ x: 16, y: 50 }, { x: 84, y: 50 }])
  })

  it('keeps every case inside the map and apart from the others', () => {
    for (let n = 1; n <= 8; n++) {
      const p = mapPositions(n)
      expect(p).toHaveLength(n)
      expect(p.every(({ x, y }) => x >= 10 && x <= 90 && y >= 10 && y <= 90)).toBe(true)
      expect(new Set(p.map(({ x, y }) => `${x},${y}`)).size).toBe(n)
    }
  })
})

describe('labels', () => {
  it('names every kind of search and every match type', () => {
    expect(SEARCH_KINDS.map((k) => k.id)).toEqual(['person', 'face', 'phone', 'device', 'other'])
    expect(Object.keys(MATCH_CLASS)).toHaveLength(6)
  })
})
