import type { NetworkData, NetworkEdge, NetworkNode } from '@/types/api'

export type Basis = NetworkEdge['basis']

/**
 * A relationship as the map shows it. It never adds anything: `edges` are the stored relationships it stands for.
 * Two edges are joined when the step between them is not a card of its own, for example
 * person → statement → claim is shown as "Said by".
 */
export interface MapLink {
  a: string
  b: string
  label: string
  /** The weaker of the joined edges, so an AI-suggested step is never shown as something firmer. */
  basis: Basis
  status: string | null
  edges: NetworkEdge[]
}

const WEAKEST: Basis[] = ['ai_suggested', 'system_derived', 'investigator_confirmed', 'recorded']

function link(a: string, b: string, label: string, edges: NetworkEdge[]): MapLink {
  const basis = WEAKEST.find((w) => edges.some((e) => e.basis === w)) ?? edges[0].basis
  return { a, b, label, basis, status: edges.find((e) => e.status)?.status ?? null, edges }
}

export interface EvidenceMap {
  nodes: Map<string, NetworkNode>
  people: NetworkNode[]
  claims: NetworkNode[]
  /** person → claim: made the statement it comes from, or is mentioned in it. */
  personClaim: MapLink[]
  /** claim → statement or record. */
  claimItem: MapLink[]
  /** person → statement they made, or record that contains their number or device. */
  personItem: MapLink[]
  /** Every stored relationship, by the items it joins. */
  edgesOf: Map<string, NetworkEdge[]>
}

const byLabel = (a: NetworkNode, b: NetworkNode) => a.label.localeCompare(b.label, undefined, { numeric: true })

/** Arrange the stored relationships for the map. Relationships whose basis is hidden are left out. */
export function buildMap(data: NetworkData, shown: ReadonlySet<Basis>): EvidenceMap {
  const nodes = new Map(data.nodes.map((n) => [n.id, n]))
  const edges = data.edges.filter((e) => shown.has(e.basis) && nodes.has(e.source) && nodes.has(e.target))
  const type = (id: string) => nodes.get(id)?.type
  const edgesOf = new Map<string, NetworkEdge[]>()
  for (const e of edges) for (const id of [e.source, e.target]) edgesOf.set(id, [...(edgesOf.get(id) ?? []), e])

  const personClaim: MapLink[] = []
  const claimItem: MapLink[] = []
  const personItem: MapLink[] = []
  for (const e of edges) {
    const [s, t] = [type(e.source), type(e.target)]
    if (s === 'statement' && t === 'claim') claimItem.push(link(e.target, e.source, 'Original statement', [e]))
    if (s === 'claim' && t === 'evidence') claimItem.push(link(e.source, e.target, e.label, [e]))
    if (s === 'claim' && t === 'person') personClaim.push(link(e.target, e.source, 'Mentioned in the claim', [e]))
    if (s === 'person' && t === 'statement') {
      personItem.push(link(e.source, e.target, 'Made this statement', [e]))
      for (const c of edgesOf.get(e.target) ?? []) if (type(c.target) === 'claim') personClaim.push(link(e.source, c.target, 'Said in their statement', [e, c]))
    }
    if (s === 'person' && (t === 'phone' || t === 'device')) {
      for (const r of edgesOf.get(e.target) ?? [])
        if (type(r.source) === 'evidence') personItem.push(link(e.source, r.source, t === 'phone' ? 'Their number is in this record' : 'Their device is in this record', [r, e]))
    }
  }
  return {
    nodes,
    people: data.nodes.filter((n) => n.type === 'person'),
    claims: data.nodes.filter((n) => n.type === 'claim').sort(byLabel),
    personClaim,
    claimItem,
    personItem,
    edgesOf,
  }
}

const STATUS_ORDER = ['potential_contradiction', 'consistent', 'insufficient_evidence', 'unverifiable', 'context']

/** The statements and records for one person or claim, in the order they are listed. */
export function itemsFor(m: EvidenceMap, focus: string | null): NetworkNode[] {
  const node = focus ? m.nodes.get(focus) : undefined
  if (!node) return []
  const ids = new Set<string>()
  if (node.type === 'claim') {
    const links = m.claimItem.filter((l) => l.a === node.id)
    const rank = (l: MapLink) => (l.status ? STATUS_ORDER.indexOf(l.status) : -1) // the statement has no status: first
    for (const l of [...links].sort((x, y) => rank(x) - rank(y))) ids.add(l.b)
  } else if (node.type === 'person') {
    for (const l of m.personItem) if (l.a === node.id && m.nodes.get(l.b)?.type === 'statement') ids.add(l.b)
    const claims = new Set(m.personClaim.filter((l) => l.a === node.id).map((l) => l.b))
    for (const c of m.claims) if (claims.has(c.id)) for (const l of m.claimItem) if (l.a === c.id) ids.add(l.b)
    for (const l of m.personItem) if (l.a === node.id) ids.add(l.b)
  }
  const items = [...ids].map((id) => m.nodes.get(id)).filter((n): n is NetworkNode => !!n)
  return [...items.filter((n) => n.type === 'statement'), ...items.filter((n) => n.type !== 'statement')]
}

/** Links between a record or statement and the claims in focus (the claim itself, or every claim of the person). */
export function claimLinks(m: EvidenceMap, focus: string | null, item: string): MapLink[] {
  return m.claimItem.filter((l) => l.b === item && (l.a === focus || m.personClaim.some((p) => p.a === focus && p.b === l.a)))
}

/** The items worth showing first: not those that only serve as background, unless there is nothing else. */
export function mainItems(m: EvidenceMap, focus: string | null): NetworkNode[] {
  const items = itemsFor(m, focus)
  const main = items.filter((i) => {
    const links = claimLinks(m, focus, i.id)
    return i.type === 'statement' || links.some((l) => l.status !== 'context')
  })
  return main.some((i) => i.type === 'evidence') ? main : items
}

/** Everything directly related to the selected card, including the card itself. */
export function relatedTo(m: EvidenceMap, selected: string): Set<string> {
  const ids = new Set([selected])
  for (const l of [...m.personClaim, ...m.claimItem, ...m.personItem]) {
    if (l.a === selected) ids.add(l.b)
    if (l.b === selected) ids.add(l.a)
  }
  const type = m.nodes.get(selected)?.type
  if (type === 'person') for (const i of itemsFor(m, selected)) ids.add(i.id)
  if (type === 'evidence' || type === 'statement')
    for (const l of m.personClaim) if (ids.has(l.b)) ids.add(l.a) // the people behind the claims this record relates to
  return ids
}

/** The connector lines for the selected card: only its own links, never the whole case. */
export function linesFor(m: EvidenceMap, selected: string): MapLink[] {
  const type = m.nodes.get(selected)?.type
  let out: MapLink[]
  if (type === 'person') out = m.personClaim.filter((l) => l.a === selected)
  else if (type === 'claim') out = [...m.personClaim.filter((l) => l.b === selected), ...m.claimItem.filter((l) => l.a === selected)]
  else {
    const right = m.claimItem.filter((l) => l.b === selected)
    const claims = new Set(right.map((l) => l.a))
    out = [...right, ...m.personClaim.filter((l) => claims.has(l.b))]
  }
  const seen = new Set<string>() // one line per pair, even if a person both made and is named in a claim
  return out.filter((l) => !seen.has(l.a + l.b) && seen.add(l.a + l.b))
}

/** True while an investigator still has to look at the claim, or at what the analysis found about it. */
export const needsReview = (claim: NetworkNode) => claim.data.review_status === 'pending' || claim.data.finding_review_status === 'pending'

/** What to show first: a claim with a potential contradiction, else the first claim, else the first person. */
export function firstFocus(m: EvidenceMap): string | null {
  return (m.claims.find((c) => c.data.finding_status === 'potential_contradiction') ?? m.claims[0] ?? m.people[0])?.id ?? null
}
