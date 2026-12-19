import { ExternalLink, Network, Search, X } from 'lucide-react'
import { useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { Link } from 'react-router'
import { EmptyState, ErrorState, LoadingBlock } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/primitives'
import { RecordSheet } from '@/features/evidence/components'
import { useApi } from '@/hooks/useApi'
import { api } from '@/lib/api'
import { buildMap, claimsFor, itemsFor, linesFor, mainItems, needsReview, peopleOf, type Basis, type MapLink } from '@/lib/evidenceMap'
import { count } from '@/lib/format'
import { FINDING_STATUS } from '@/lib/labels'
import { cn } from '@/lib/utils'
import type { FindingStatus, NetworkData, NetworkNode } from '@/types/api'
import { BASES, BASIS } from './basis'
import { DetailPanel } from './DetailPanel'
import { BasisSwatch, ClaimCard, ItemCard, PersonCard, type CardState } from './parts'

const CLAIMS = 6
const PEOPLE = 6
const ITEMS = 5
// Prints on a board never hang quite straight.
const TILT = ['-rotate-[1.4deg]', 'rotate-[1.2deg]', '-rotate-[0.8deg]', 'rotate-[1.6deg]']

interface Board {
  strings: { key: string; d: string; basis: Basis }[]
  pins: { x: number; y: number }[]
}

/** Pinned strings, like on an evidence board: from the pin of a photo to the claim, and from the claim to each source. */
function pinUp(root: HTMLElement, links: MapLink[]): Board {
  const box = root.getBoundingClientRect()
  const rect = (id: string) => {
    const r = root.querySelector(`[data-card="${CSS.escape(id)}"]`)?.getBoundingClientRect()
    return r && r.width > 0 ? { left: r.left - box.left, right: r.right - box.left, top: r.top - box.top, middle: r.top - box.top + r.height / 2 } : null
  }
  const pins = new Map<string, { x: number; y: number }>()
  const strings = links.flatMap((l) => {
    const [a, b] = [rect(l.a), rect(l.b)]
    if (!a || !b || a.right >= b.left) return [] // not on screen, or the columns are stacked on a small screen
    const from = l.a.startsWith('person:') ? { x: a.right - 10, y: a.top + 3 } : { x: a.right, y: a.middle }
    const to = { x: b.left, y: b.middle }
    pins.set(`${from.x} ${from.y}`, from)
    pins.set(`${to.x} ${to.y}`, to)
    const [dx, dy] = [to.x - from.x, to.y - from.y]
    const sag = 10 + Math.min(26, Math.abs(dy) * 0.06) // the string hangs a little
    const d = `M${from.x} ${from.y}C${from.x + dx * 0.55} ${from.y + sag} ${to.x - dx * 0.5} ${to.y + sag} ${to.x} ${to.y}`
    return [{ key: l.a + l.b, d, basis: l.basis }]
  })
  return { strings, pins: [...pins.values()] }
}

function Column({ title, total, children }: { title: string; total: ReactNode; children: ReactNode }) {
  return (
    <section className="min-w-0" aria-label={title}>
      <div className="mb-4 flex items-baseline gap-2">
        <h3 className="text-sm font-semibold text-ink">{title}</h3>
        <span className="tabular text-[13px] text-muted">{total}</span>
      </div>
      {children}
    </section>
  )
}

const Note = ({ children }: { children: ReactNode }) => <div className="rounded-lg border border-dashed border-line-strong px-3.5 py-3 text-[13px] leading-relaxed text-muted">{children}</div>

/** The first `n`, plus those that must stay visible although they come later. */
function firstOf(list: NetworkNode[], n: number, keep: (x: NetworkNode) => boolean) {
  return list.filter((x, i) => i < n || keep(x))
}

export function NetworkView({ caseId, timezone }: { caseId: string; timezone: string }) {
  const { data, error, loading, reload } = useApi(() => api.get<NetworkData>(`/cases/${caseId}/network`).then((r) => r.data), [caseId])
  if (error) return <ErrorState message={error} onRetry={reload} />
  if (loading || !data) return <LoadingBlock rows={8} />
  if (data.nodes.length === 0) return <EmptyState icon={Network} title="No relationships yet">Add people, statements and evidence, then run the analysis.</EmptyState>
  return <CaseMap key={caseId} data={data} caseId={caseId} timezone={timezone} />
}

function CaseMap({ data, caseId, timezone }: { data: NetworkData; caseId: string; timezone: string }) {
  const [shown, setShown] = useState<ReadonlySet<Basis>>(() => new Set(BASES))
  const map = useMemo(() => buildMap(data, shown), [data, shown])
  const [person, setPerson] = useState<string | null>(null) // limits the claims
  const [claim, setClaim] = useState<string | null>(() => claimsFor(map)[0]?.id ?? null) // what the strings and the evidence belong to
  const [detail, setDetail] = useState<string | null>(null) // what the side panel shows
  const [query, setQuery] = useState('')
  const [status, setStatus] = useState('')
  const [reviewOnly, setReviewOnly] = useState(false)
  const [claimLimit, setClaimLimit] = useState(CLAIMS)
  const [allPeople, setAllPeople] = useState(false)
  const [allItems, setAllItems] = useState(false)
  const [recordId, setRecordId] = useState<string | null>(null)

  const filter = { person, query, status, reviewOnly }
  const claims = claimsFor(map, filter)
  const visibleClaims = firstOf(claims, claimLimit, (c) => c.id === claim)
  const hiddenClaims = claims.length - visibleClaims.length
  const items = itemsFor(map, claim)
  const visibleItems = allItems ? items : firstOf(mainItems(map, claim), ITEMS, (i) => i.id === detail)
  const claimNode = claim ? map.nodes.get(claim) : undefined
  const involved = peopleOf(map, claim)
  const visiblePeople = allPeople ? map.people : firstOf(map.people, PEOPLE, (p) => p.id === person || involved.has(p.id))
  const item = detail && items.some((i) => i.id === detail) ? detail : null
  const statuses = [...Object.keys(FINDING_STATUS), 'none'].filter((s) => map.claims.some((c) => (c.data.finding_status ?? 'none') === s))

  const showClaim = (id: string | null) => {
    setClaim(id)
    setAllItems(false)
  }
  /** Narrowing the list never leaves the strings on a claim that is no longer in it. */
  const narrow = (next: Partial<typeof filter>) => {
    const merged = { ...filter, ...next }
    setPerson(merged.person)
    setQuery(merged.query)
    setStatus(merged.status)
    setReviewOnly(merged.reviewOnly)
    setClaimLimit(CLAIMS)
    const list = claimsFor(map, merged)
    if (!list.some((c) => c.id === claim)) {
      showClaim(list[0]?.id ?? null)
      setDetail(null)
    }
  }
  /** Open the details of any card, also from inside the panel, where the card may not be on the map yet. */
  const select = (id: string) => {
    const type = map.nodes.get(id)?.type
    if (type === 'claim') {
      if (!claims.some((c) => c.id === id)) narrow({ person: null, query: '', status: '', reviewOnly: false })
      showClaim(id)
    } else if (type === 'evidence' || type === 'statement') {
      if (!items.some((i) => i.id === id)) {
        const other = map.claimItem.find((l) => l.b === id)?.a
        if (other) {
          if (!claims.some((c) => c.id === other)) narrow({ person: null, query: '', status: '', reviewOnly: false })
          showClaim(other)
        }
      }
      setAllItems((all) => all || !mainItems(map, claim).some((i) => i.id === id))
    }
    setDetail(id)
  }

  const links = useMemo(() => linesFor(map, claim, item), [map, claim, item])
  const root = useRef<HTMLDivElement>(null)
  const sources = useRef<HTMLDivElement>(null)
  const [board, setBoard] = useState<Board>({ strings: [], pins: [] })
  const panelNode = detail ? map.nodes.get(detail) : undefined
  const onBoard = [...visiblePeople, ...visibleClaims, ...visibleItems].map((n) => n.id).join()
  const panelOpen = !!panelNode
  // Before painting, so a string is never shown where a card used to be.
  useLayoutEffect(() => {
    const el = root.current
    if (!el) return
    const draw = () => {
      // Start the evidence level with its claim, as far as the page allows, to keep the strings short.
      const list = sources.current
      if (list) {
        list.style.marginTop = '0px'
        const c = claim ? el.querySelector(`[data-card="${CSS.escape(claim)}"]`)?.getBoundingClientRect() : undefined
        const [l, b] = [list.getBoundingClientRect(), el.getBoundingClientRect()]
        if (c && l.left > c.right) list.style.marginTop = `${Math.max(0, Math.min(c.top - l.top, b.bottom - l.bottom))}px`
      }
      const next = pinUp(el, links)
      setBoard((old) => (JSON.stringify(old) === JSON.stringify(next) ? old : next))
    }
    draw()
    const watch = new ResizeObserver(draw)
    watch.observe(el)
    for (const card of el.querySelectorAll('[data-card]')) watch.observe(card)
    return () => watch.disconnect()
  }, [links, claim, onBoard, panelOpen])

  const toggle = (b: Basis) =>
    setShown((s) => {
      const n = new Set(s)
      if (!n.delete(b)) n.add(b)
      return n
    })
  const source = (n: NetworkNode) => {
    const look = 'inline-flex items-center gap-1 rounded text-xs font-medium text-brand hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-ring'
    if (n.type === 'evidence')
      return (
        <button type="button" className={look} onClick={() => setRecordId(n.data.record_id)}>
          <ExternalLink className="size-3" /> View Source
        </button>
      )
    if (n.type === 'statement')
      return (
        <Link className={look} to={`/cases/${caseId}/statements?id=${n.data.statement_id}`}>
          <ExternalLink className="size-3" /> View Source
        </Link>
      )
    return null
  }
  const personState = (id: string): CardState => (id === person ? 'selected' : involved.has(id) ? 'related' : claim ? 'dim' : 'plain')
  const toReview = map.claims.filter(needsReview).length
  const personNode = person ? map.nodes.get(person) : undefined
  const filtered = !!(query || status || reviewOnly)

  return (
    <div className={cn('grid gap-5', panelNode && 'min-[1400px]:grid-cols-[minmax(0,1fr)_330px]')}>
      <div className="min-w-0">
        <div className="mb-3 flex flex-wrap items-center gap-x-5 gap-y-1" role="group" aria-label="Show relationships by what they are based on">
          {BASES.map((b) => {
            const n = data.edges.filter((e) => e.basis === b).length
            return (
              <button
                key={b}
                type="button"
                aria-pressed={shown.has(b)}
                disabled={n === 0}
                title={n === 0 ? 'None in this case' : `${BASIS[b].description} Click to ${shown.has(b) ? 'hide' : 'show'}.`}
                onClick={() => toggle(b)}
                className={cn('flex items-center gap-2 rounded-md py-1 text-[13px] text-ink-2 hover:text-ink disabled:opacity-50', !shown.has(b) && 'text-muted line-through opacity-60')}
              >
                <BasisSwatch basis={b} /> {BASIS[b].label}
              </button>
            )
          })}
        </div>

        <div className="rounded-xl border border-line-strong bg-surface bg-[radial-gradient(#dfe6e3_1px,transparent_1px)] bg-size-[18px_18px] p-6 shadow-card">
          <div ref={root} className="relative grid gap-8 lg:grid-cols-[8rem_minmax(0,1.25fr)_minmax(0,1fr)] lg:items-start lg:gap-x-14">
            <Column title="People" total={map.people.length}>
              {map.people.length === 0 && <Note>No people added yet.</Note>}
              <div className="flex flex-wrap gap-4 lg:flex-col">
                {visiblePeople.map((p, i) => (
                  <PersonCard key={p.id} tilt={TILT[i % TILT.length]} node={p} state={personState(p.id)} onSelect={() => narrow({ person: p.id === person ? null : p.id })} />
                ))}
                {map.people.length > visiblePeople.length && (
                  <Button size="sm" variant="ghost" onClick={() => setAllPeople(true)}>
                    Show {map.people.length - visiblePeople.length} more
                  </Button>
                )}
              </div>
            </Column>

            <Column title="Claims" total={claims.length === map.claims.length ? claims.length : `${claims.length} of ${map.claims.length}`}>
              {map.claims.length === 0 ? (
                <Note>
                  No claims to show. <Link to={`/cases/${caseId}/statements`} className="font-medium text-brand hover:underline">Open statements</Link> to extract them.
                </Note>
              ) : (
                <>
                  <div className="mb-3 space-y-2.5">
                    <div className="flex flex-wrap gap-2">
                      <div className="relative min-w-40 flex-1">
                        <Search className="pointer-events-none absolute left-2.5 top-2.5 size-4 text-faint" />
                        <Input className="pl-8" aria-label="Search claims" placeholder="Search claims" value={query} onChange={(e) => narrow({ query: e.target.value })} />
                      </div>
                    </div>
                    <div className="flex flex-wrap gap-1.5" role="group" aria-label="Show claims by finding">
                      {statuses.map((s) => {
                        const f = FINDING_STATUS[s as FindingStatus]
                        return (
                          <button
                            key={s}
                            type="button"
                            aria-pressed={status === s}
                            title={f?.description}
                            onClick={() => narrow({ status: status === s ? '' : s })}
                            className={cn(
                              'flex items-center gap-1.5 rounded-full border bg-surface px-2.5 py-1 text-xs text-ink-2 hover:border-brand focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-ring',
                              status === s ? 'border-brand bg-brand-soft font-medium text-brand-strong' : 'border-line-strong',
                            )}
                          >
                            <span className={cn('size-2 rounded-full', f?.dot ?? 'bg-faint')} />
                            {f?.short ?? 'Not analysed'}
                            <span className="tabular font-semibold">{map.claims.filter((c) => (c.data.finding_status ?? 'none') === s).length}</span>
                          </button>
                        )
                      })}
                    </div>
                    <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-[13px] text-ink-2">
                      {toReview > 0 && (
                        <label className="flex cursor-pointer items-center gap-1.5">
                          <input type="checkbox" className="accent-brand" checked={reviewOnly} onChange={(e) => narrow({ reviewOnly: e.target.checked })} /> Needs review ({toReview})
                        </label>
                      )}
                      {personNode && (
                        <span className="flex min-w-0 items-center gap-1 rounded-md bg-brand-soft py-0.5 pl-2 pr-0.5 text-brand-strong">
                          <button type="button" className="truncate font-medium hover:underline" title="Open details" onClick={() => setDetail(person)}>
                            {personNode.label}
                          </button>
                          <button type="button" className="rounded p-0.5 hover:bg-brand/10" aria-label="Show the claims of everyone" onClick={() => narrow({ person: null })}>
                            <X className="size-3.5" />
                          </button>
                        </span>
                      )}
                    </div>
                  </div>
                  {claims.length === 0 && (
                    <Note>
                      {filtered ? 'No claims match.' : `No claims are connected to ${personNode?.label ?? 'this person'}.`}{' '}
                      <button type="button" className="font-medium text-brand hover:underline" onClick={() => narrow({ person: null, query: '', status: '', reviewOnly: false })}>
                        Show all claims
                      </button>
                    </Note>
                  )}
                  <div className="space-y-3">
                    {visibleClaims.map((c) => (
                      <ClaimCard key={c.id} node={c} state={c.id === claim ? 'selected' : 'plain'} onSelect={() => select(c.id)} />
                    ))}
                  </div>
                  {hiddenClaims > 0 && (
                    <Button size="sm" variant="ghost" className="mt-2" onClick={() => setClaimLimit((n) => n + 12)}>
                      Show {Math.min(12, hiddenClaims)} more of {hiddenClaims}
                    </Button>
                  )}
                </>
              )}
            </Column>

            <Column title="Related evidence" total={claimNode ? `${items.length} for ${claimNode.label}` : ''}>
              <div ref={sources} className="space-y-3">
                {!claimNode && <Note>Select a claim to see the evidence connected to it.</Note>}
                {visibleItems.map((i) => (
                  <ItemCard
                    key={i.id}
                    node={i}
                    state={item === i.id ? 'selected' : item ? 'dim' : 'related'}
                    onSelect={() => select(i.id)}
                    link={map.claimItem.find((l) => l.a === claim && l.b === i.id)}
                    source={source(i)}
                  />
                ))}
                {items.length > visibleItems.length && (
                  <Button size="sm" variant="ghost" onClick={() => setAllItems(true)}>
                    Show {items.length - visibleItems.length} more
                  </Button>
                )}
                {claimNode?.data.original_sentence && (
                  <blockquote className="rotate-[0.6deg] rounded-[2px] bg-[#fdf6d8] px-4 py-3.5 shadow-card">
                    <p className="text-xs text-[#6f6335]">In their own words</p>
                    <p className="mt-1 text-[13.5px] leading-relaxed text-ink">“{claimNode.data.original_sentence}”</p>
                  </blockquote>
                )}
                {claimNode && !items.some((i) => i.type === 'evidence') && (
                  <Note>
                    {data.analysed ? (
                      `No digital records are linked to ${claimNode.label}.`
                    ) : (
                      <>
                        Claims have not been compared with the case records yet.{' '}
                        <Link to={`/cases/${caseId}/analysis`} className="font-medium text-brand hover:underline">Go to analysis</Link>
                      </>
                    )}
                  </Note>
                )}
              </div>
            </Column>

            <svg className="pointer-events-none absolute inset-0 hidden size-full overflow-visible lg:block" aria-hidden="true">
              {board.strings.map((s) => (
                <g key={s.key} fill="none" strokeLinecap="round" strokeDasharray={BASIS[s.basis].dash}>
                  <path d={s.d} stroke="#202927" strokeWidth="2.4" opacity=".1" transform="translate(1.5 3)" />
                  <path d={s.d} stroke={BASIS[s.basis].color} strokeWidth="2.1" />
                </g>
              ))}
              {board.pins.map((p) => (
                <g key={`${p.x} ${p.y}`} transform={`translate(${p.x} ${p.y})`}>
                  <ellipse cx="2.5" cy="4" rx="6.5" ry="5" fill="#202927" opacity=".16" />
                  <circle r="7" fill="#075b55" />
                  <circle cx="-.6" cy="-1" r="5.4" fill="#0d9488" />
                  <circle cx="-2.2" cy="-2.8" r="1.8" fill="#fff" opacity=".7" />
                </g>
              ))}
            </svg>
          </div>
        </div>
        <p className="mt-3 text-[13px] text-muted">
          {map.claims.length > 0 && `${toReview} of ${count(map.claims.length, 'claim')} still ${toReview === 1 ? 'needs' : 'need'} human review. `}The map shows possible relationships, not conclusions.
        </p>
      </div>

      {panelNode && <DetailPanel map={map} node={panelNode} caseId={caseId} analysed={data.analysed} onSelect={select} onClose={() => setDetail(null)} source={source} />}
      <RecordSheet recordId={recordId} tz={timezone} onClose={() => setRecordId(null)} />
    </div>
  )
}
