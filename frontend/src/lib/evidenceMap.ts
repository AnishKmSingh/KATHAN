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

/** The statement and records connected to one claim, in the order they are listed. */
export function itemsFor(m: EvidenceMap, claim: string | null): NetworkNode[] {
  const rank = (l: MapLink) => (l.status ? STATUS_ORDER.indexOf(l.status) : -1) // the statement has no status: first
  const links = m.claimItem.filter((l) => l.a === claim).sort((x, y) => rank(x) - rank(y))
  return [...new Set(links.map((l) => l.b))].map((id) => m.nodes.get(id)).filter((n): n is NetworkNode => !!n)
}

/** The items worth showing first: not those that only serve as background, unless there is nothing else. */
export function mainItems(m: EvidenceMap, claim: string | null): NetworkNode[] {
  const items = itemsFor(m, claim)
  const main = items.filter((i) => i.type === 'statement' || m.claimItem.some((l) => l.a === claim && l.b === i.id && l.status !== 'context'))
  return main.some((i) => i.type === 'evidence') ? main : items
}

/** Claims that say the most come first: possible conflicts, then matches, then other claims with records. The rest follow by number. */
function claimRank(m: EvidenceMap, claim: NetworkNode): number {
  const i = ['potential_contradiction', 'consistent'].indexOf(claim.data.finding_status)
  if (i >= 0) return i
  return m.claimItem.some((l) => l.a === claim.id && m.nodes.get(l.b)?.type === 'evidence') ? 2 : 3
}

export interface ClaimFilter {
  person?: string | null
  query?: string
  /** A finding status, or 'none' for claims that have not been analysed. */
  status?: string
  reviewOnly?: boolean
}

/** The claims that match every filter, the most relevant first. */
export function claimsFor(m: EvidenceMap, { person, query, status, reviewOnly }: ClaimFilter = {}): NetworkNode[] {
  const own = person ? new Set(m.personClaim.filter((l) => l.a === person).map((l) => l.b)) : null
  const words = (query ?? '').toLowerCase().split(/\s+/).filter(Boolean)
  const rank = new Map(m.claims.map((c) => [c.id, claimRank(m, c)]))
  return m.claims
    .filter((c) => {
      const text = `${c.label} ${c.sublabel ?? ''} ${c.data.original_sentence ?? ''}`.toLowerCase()
      return (!own || own.has(c.id)) && words.every((w) => text.includes(w)) && (!status || (c.data.finding_status ?? 'none') === status) && (!reviewOnly || needsReview(c))
    })
    .sort((a, b) => rank.get(a.id)! - rank.get(b.id)!)
}

/** The people who made the claim's statement or are named in it. */
export const peopleOf = (m: EvidenceMap, claim: string | null) => new Set(m.personClaim.filter((l) => l.b === claim).map((l) => l.a))

/**
 * The connector lines: only those of the selected claim, never the whole case.
 * With `item`, only the path through that statement or record is left.
 */
export function linesFor(m: EvidenceMap, claim: string | null, item?: string | null): MapLink[] {
  const right = m.claimItem.filter((l) => l.a === claim && (!item || l.b === item))
  const seen = new Set<string>() // one line per pair, even if a person both made and is named in a claim
  return [...m.personClaim.filter((l) => l.b === claim), ...right].filter((l) => !seen.has(l.a + l.b) && seen.add(l.a + l.b))
}

/** True while an investigator still has to look at the claim, or at what the analysis found about it. */
export const needsReview = (claim: NetworkNode) => claim.data.review_status === 'pending' || claim.data.finding_review_status === 'pending'
