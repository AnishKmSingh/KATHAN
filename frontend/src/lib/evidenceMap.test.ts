import { describe, expect, it } from 'vitest'
import type { NetworkData, NetworkEdge, NetworkNode } from '@/types/api'
import { buildMap, claimsFor, itemsFor, linesFor, mainItems, needsReview, peopleOf, type Basis } from './evidenceMap'

const ALL: Basis[] = ['recorded', 'investigator_confirmed', 'system_derived', 'ai_suggested']
const node = (id: string, type: NetworkNode['type'], data: Record<string, string> = {}): NetworkNode => ({ id, type, label: id, sublabel: null, data })
const edge = (source: string, target: string, basis: Basis, status: string | null = null): NetworkEdge => ({
  id: `${source}->${target}`, source, target, label: 'x', basis, basis_detail: 'why', status, data: {},
})

// A said C1 and C2 in S1; C2 mentions B; R1 contradicts C2 and holds B's number; C10 comes from B's statement S2.
const data: NetworkData = {
  analysed: true,
  nodes: [
    node('A', 'person'), node('B', 'person'), node('Lonely', 'person'), node('S1', 'statement'), node('S2', 'statement'),
    node('C10', 'claim', { review_status: 'accepted' }), node('C1', 'claim', { review_status: 'pending' }),
    node('C2', 'claim', { review_status: 'accepted', finding_status: 'potential_contradiction', finding_review_status: 'pending' }),
    node('R1', 'evidence'), node('R2', 'evidence'), node('P', 'phone'),
  ],
  edges: [
    edge('A', 'S1', 'investigator_confirmed'), edge('B', 'S2', 'investigator_confirmed'),
    edge('S1', 'C1', 'ai_suggested'), edge('S1', 'C2', 'investigator_confirmed'), edge('S2', 'C10', 'ai_suggested'),
    edge('C2', 'B', 'ai_suggested'), edge('C2', 'R2', 'system_derived', 'context'), edge('C2', 'R1', 'system_derived', 'potential_contradiction'),
    edge('R1', 'P', 'recorded'), edge('B', 'P', 'investigator_confirmed'),
  ],
}
const map = buildMap(data, new Set(ALL))
const ids = (list: { id: string }[]) => list.map((n) => n.id)

describe('evidence map', () => {
  it('uses only stored relationships', () => {
    const stored = new Set(data.edges)
    for (const l of [...map.personClaim, ...map.claimItem, ...map.personItem]) {
      expect(l.edges.length).toBeGreaterThan(0)
      expect(l.edges.every((e) => stored.has(e))).toBe(true)
    }
  })

  it('never shows an AI-suggested step as something firmer', () => {
    expect(map.personClaim.find((l) => l.a === 'A' && l.b === 'C1')?.basis).toBe('ai_suggested')
    expect(map.personClaim.find((l) => l.a === 'A' && l.b === 'C2')?.basis).toBe('investigator_confirmed')
  })

  it('lists a claim’s statement first, then conflicts, then context', () => {
    expect(ids(itemsFor(map, 'C2'))).toEqual(['S1', 'R1', 'R2'])
    expect(ids(itemsFor(map, 'C1'))).toEqual(['S1'])
  })

  it('keeps background records back while there is something more relevant', () => {
    expect(ids(mainItems(map, 'C2'))).toEqual(['S1', 'R1'])
    const only = buildMap({ ...data, edges: data.edges.filter((e) => e.target !== 'R1') }, new Set(ALL))
    expect(ids(mainItems(only, 'C2'))).toEqual(['S1', 'R2'])
  })

  it('shows only the claims a person made or is named in', () => {
    expect(ids(claimsFor(map, { person: 'A' }))).toEqual(['C2', 'C1'])
    expect(ids(claimsFor(map, { person: 'B' }))).toEqual(['C2', 'C10'])
    expect(claimsFor(map, { person: 'Lonely' })).toEqual([])
    expect(peopleOf(map, 'C2')).toEqual(new Set(['A', 'B']))
    expect(map.personItem.some((l) => l.a === 'B' && l.b === 'R1')).toBe(true)
  })

  it('searches claims by every word, and filters by finding and review', () => {
    const m = buildMap({ ...data, nodes: data.nodes.map((n) => (n.id === 'C1' ? { ...n, sublabel: 'Left the Laptop at 16:30' } : n)) }, new Set(ALL))
    expect(ids(claimsFor(m, { query: ' laptop  16:30 ' }))).toEqual(['C1'])
    expect(ids(claimsFor(m, { query: 'laptop 17:00' }))).toEqual([])
    expect(ids(claimsFor(m, { query: 'c10' }))).toEqual(['C10'])
    expect(ids(claimsFor(m, { status: 'potential_contradiction' }))).toEqual(['C2'])
    expect(ids(claimsFor(m, { status: 'none' }))).toEqual(['C1', 'C10'])
    expect(ids(claimsFor(m, { reviewOnly: true, person: 'B' }))).toEqual(['C2'])
  })

  it('draws only the selected claim’s lines, or one path through it', () => {
    const drawn = (claim: string | null, item?: string) => linesFor(map, claim, item).map((l) => l.a + l.b)
    expect(drawn('C1')).toEqual(['AC1', 'C1S1'])
    expect(drawn('C2', 'R1')).toEqual(['AC2', 'BC2', 'C2R1'])
    expect(drawn(null)).toEqual([])
  })

  it('leaves out relationships whose basis is hidden', () => {
    const m = buildMap(data, new Set<Basis>(['recorded', 'investigator_confirmed']))
    expect(m.personClaim.map((l) => l.a + l.b)).toEqual(['AC2'])
    expect(ids(itemsFor(m, 'C2'))).toEqual(['S1'])
  })

  it('lists conflicts first, then by number, and knows what needs review', () => {
    expect(ids(claimsFor(map))).toEqual(['C2', 'C1', 'C10'])
    expect(map.claims.map(needsReview)).toEqual([true, true, false])
    expect(claimsFor(buildMap({ nodes: [], edges: [], analysed: false }, new Set(ALL)))).toEqual([])
  })
})
