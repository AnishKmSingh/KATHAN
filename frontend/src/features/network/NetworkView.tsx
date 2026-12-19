import { Network } from 'lucide-react'
import { useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { Link } from 'react-router'
import { EmptyState, ErrorState, LoadingBlock } from '@/components/common'
import { Button } from '@/components/ui/button'
import { RecordSheet } from '@/features/evidence/components'
import { useApi } from '@/hooks/useApi'
import { api } from '@/lib/api'
import { buildMap, claimLinks, firstFocus, itemsFor, linesFor, mainItems, needsReview, relatedTo, type Basis, type MapLink } from '@/lib/evidenceMap'
import { count } from '@/lib/format'
import { cn } from '@/lib/utils'
import type { NetworkData } from '@/types/api'
import { BASES, BASIS } from './basis'
import { DetailPanel } from './DetailPanel'
import { BasisSwatch, ClaimCard, ItemCard, PersonCard, type CardState } from './parts'

const FIRST_ITEMS = 8

interface Line {
  key: string
  d: string
  basis: Basis
}

/**
 * Connector lines run in the empty gutters between the columns: out of one card, along the gutter, into the other.
 * Each shared card gets its own track, and so does each basis.
 */
function route(root: HTMLElement, links: MapLink[]): Line[] {
  const box = root.getBoundingClientRect()
  const rect = (id: string) => {
    const r = root.querySelector(`[data-card="${CSS.escape(id)}"]`)?.getBoundingClientRect()
    return r && r.width > 0 ? { left: r.left - box.left, right: r.right - box.left, y: r.top - box.top + r.height / 2 } : null
  }
  const tracks: Record<'left' | 'right', string[]> = { left: [], right: [] }
  return links.flatMap((l) => {
    const [a, b] = [rect(l.a), rect(l.b)]
    if (!a || !b || a.right >= b.left) return [] // not on screen, or the columns are stacked on a small screen
    const side = l.a.startsWith('person:') ? 'left' : 'right'
    const same = links.filter((x) => x.a.startsWith('person:') === (side === 'left'))
    const fromA = new Set(same.map((x) => x.a)).size <= new Set(same.map((x) => x.b)).size
    const track = `${fromA ? l.a : l.b} ${l.basis}`
    if (!tracks[side].includes(track)) tracks[side].push(track)
    const gap = b.left - a.right
    const x = a.right + gap / 2 + Math.min(gap / 4, tracks[side].indexOf(track) * 8)
    // Drawn from the shared card outwards: where lines overlap their dashes then match, and never look like a solid line.
    const [from, to, dir] = fromA ? [{ x: a.right, y: a.y }, { x: b.left, y: b.y }, 1] : [{ x: b.left, y: b.y }, { x: a.right, y: a.y }, -1]
    const dy = to.y - from.y
    const r = Math.min(6, Math.abs(dy) / 2)
    const s = Math.sign(dy)
    const bend = `H${x - dir * r}Q${x} ${from.y} ${x} ${from.y + s * r}V${to.y - s * r}Q${x} ${to.y} ${x + dir * r} ${to.y}`
    const d = `M${from.x} ${from.y}${Math.abs(dy) < 1 ? '' : bend}H${to.x}`
    return [{ key: l.a + l.b, d, basis: l.basis }]
  })
}

function Column({ title, total, children, hint }: { title: string; total: number; children: ReactNode; hint?: ReactNode }) {
  return (
    <section className="min-w-0">
      <div className="mb-3 flex min-h-7 items-center gap-2">
        <h3 className="text-sm font-semibold text-ink">{title}</h3>
        <span className="tabular text-[13px] text-muted">{total}</span>
        <span className="ml-auto">{hint}</span>
      </div>
      {children}
    </section>
  )
}

const Note = ({ children }: { children: ReactNode }) => <div className="rounded-lg border border-dashed border-line-strong px-3.5 py-3 text-[13px] leading-relaxed text-muted">{children}</div>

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
  // `selected` is the card the lines belong to. `focus` is the person or claim whose evidence is listed on the right.
  const [focus, setFocus] = useState<string | null>(() => firstFocus(map))
  const [selected, setSelected] = useState<string | null>(focus)
  const [panel, setPanel] = useState(false)
  const [reviewOnly, setReviewOnly] = useState(false)
  const [allItems, setAllItems] = useState(false)
  const [recordId, setRecordId] = useState<string | null>(null)

  const select = (id: string) => {
    const node = map.nodes.get(id)
    if (!node) return
    if (node.type === 'person' || node.type === 'claim') {
      setFocus(id)
      setAllItems(false)
    } else if (!visibleItems.some((i) => i.id === id)) {
      // Opened from the details: bring it into the list, under the claim it belongs to if it is not there already.
      if (!items.some((i) => i.id === id)) setFocus(map.claimItem.find((l) => l.b === id)?.a ?? map.personItem.find((l) => l.b === id)?.a ?? focus)
      setAllItems(true)
    }
    setSelected(id)
    setPanel(true)
  }
  const clear = () => {
    setSelected(null)
    setFocus(null)
    setPanel(false)
  }

  const related = useMemo(() => (selected ? relatedTo(map, selected) : new Set<string>()), [map, selected])
  const state = (id: string): CardState => (!selected ? 'plain' : id === selected ? 'selected' : related.has(id) ? 'related' : 'dim')
  const items = itemsFor(map, focus)
  const visibleItems = allItems ? items : mainItems(map, focus).slice(0, FIRST_ITEMS)
  const toReview = map.claims.filter(needsReview)
  const claims = reviewOnly ? map.claims.filter((c) => needsReview(c) || c.id === selected) : map.claims
  const focusNode = focus ? map.nodes.get(focus) : undefined
  const records = items.filter((i) => i.type === 'evidence').length
  const links = useMemo(() => (selected ? linesFor(map, selected) : []), [map, selected])

  const root = useRef<HTMLDivElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const [lines, setLines] = useState<Line[]>([])
  // Before painting, so a line is never shown in the place where a card used to be.
  useLayoutEffect(() => {
    const el = root.current
    if (!el) return
    const draw = () => {
      // Start the evidence list level with the claim it belongs to, as far as the page allows, to keep lines short.
      const ul = list.current
      if (ul) {
        ul.style.marginTop = '0px'
        const claim = focus?.startsWith('claim:') ? el.querySelector(`[data-card="${CSS.escape(focus)}"]`) : null
        const [c, u, b] = [claim?.getBoundingClientRect(), ul.getBoundingClientRect(), el.getBoundingClientRect()]
        if (c && u.left > c.right) ul.style.marginTop = `${Math.max(0, Math.min(c.top - u.top, b.bottom - u.bottom))}px`
      }
      const next = route(el, links)
      setLines((old) => (JSON.stringify(old) === JSON.stringify(next) ? old : next))
    }
    draw()
    const watch = new ResizeObserver(draw)
    watch.observe(el)
    for (const card of el.querySelectorAll('[data-card]')) watch.observe(card)
    return () => watch.disconnect()
  }, [links, focus, allItems, reviewOnly, panel])

  const toggle = (b: Basis) =>
    setShown((s) => {
      const n = new Set(s)
      if (!n.delete(b)) n.add(b)
      return n
    })
  const selectedNode = selected ? map.nodes.get(selected) : undefined
  const open = panel && selectedNode

  return (
    <div className={cn('grid gap-6', open && 'min-[1400px]:grid-cols-[minmax(0,1fr)_320px]')}>
      <div className="min-w-0">
        <div className="mb-6 flex flex-wrap items-center gap-x-5 gap-y-2" role="group" aria-label="Show relationships by what they are based on">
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
                <BasisSwatch basis={b} /> {BASIS[b].label} <span className="tabular text-xs text-muted">{n}</span>
              </button>
            )
          })}
          {selected && (
            <Button size="sm" variant="ghost" className="ml-auto" onClick={clear}>
              Clear selection
            </Button>
          )}
        </div>

        <div ref={root} className="relative grid gap-8 lg:grid-cols-[minmax(150px,0.62fr)_minmax(0,1.3fr)_minmax(0,1.1fr)] lg:items-start lg:gap-x-12">
          <svg className="pointer-events-none absolute inset-0 hidden size-full overflow-visible lg:block" aria-hidden="true">
            {lines.map((l) => (
              <path key={l.key} d={l.d} fill="none" stroke={BASIS[l.basis].color} strokeWidth="1.6" strokeDasharray={BASIS[l.basis].dash} />
            ))}
          </svg>

          <Column title="People" total={map.people.length}>
            {map.people.length === 0 && <Note>No people added to this case yet.</Note>}
            <div className="space-y-2.5">
              {map.people.map((p) => {
                const own = selected && state(p.id) === 'related' ? map.personItem.find((l) => l.a === p.id && l.b === selected) : undefined
                return <PersonCard key={p.id} node={p} state={state(p.id)} onSelect={() => select(p.id)} note={own?.label} />
              })}
            </div>
          </Column>

          <Column
            title="Claims"
            total={claims.length}
            hint={
              toReview.length > 0 && (
                <label className="flex cursor-pointer items-center gap-1.5 text-[13px] text-ink-2">
                  <input type="checkbox" className="accent-brand" checked={reviewOnly} onChange={(e) => setReviewOnly(e.target.checked)} /> Needs review ({toReview.length})
                </label>
              )
            }
          >
            {map.claims.length === 0 && (
              <Note>
                No claims yet. <Link to={`/cases/${caseId}/statements`} className="font-medium text-brand hover:underline">Open statements</Link> to extract them.
              </Note>
            )}
            <div className="space-y-2.5">
              {claims.map((c) => {
                const source = map.claimItem.find((l) => l.a === c.id && map.nodes.get(l.b)?.type === 'statement')
                return <ClaimCard key={c.id} node={c} state={state(c.id)} onSelect={() => select(c.id)} source={source && map.nodes.get(source.b)?.label} basis={source?.basis} />
              })}
            </div>
          </Column>

          <Column title="Related evidence" total={items.length}>
            <div ref={list} className="space-y-2.5">
              {!focusNode && <Note>Select a person or a claim to see the evidence related to it.</Note>}
              {visibleItems.map((i) => {
                const viaClaims = claimLinks(map, focus, i.id)
                const own = map.personItem.filter((l) => l.a === focus && l.b === i.id)
                const direct = i.type === 'statement' ? [...own, ...viaClaims] : [...viaClaims, ...own]
                const codes = focusNode?.type === 'person' ? viaClaims.map((l) => map.nodes.get(l.a)?.label ?? '') : []
                return <ItemCard key={i.id} node={i} state={state(i.id)} onSelect={() => select(i.id)} links={direct} claimCodes={[...new Set(codes)]} />
              })}
              {items.length > visibleItems.length && (
                <Button size="sm" variant="ghost" onClick={() => setAllItems(true)}>
                  Show {items.length - visibleItems.length} more
                </Button>
              )}
              {focusNode && records === 0 && (
                <Note>
                  {data.analysed ? (
                    `No records are linked to ${focusNode.type === 'claim' ? focusNode.label : focusNode.label + '’s claims'}.`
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
        </div>
        <p className="mt-6 text-[13px] text-muted">
          {map.claims.length > 0 && `${toReview.length} of ${count(map.claims.length, 'claim')} still ${toReview.length === 1 ? 'needs' : 'need'} human review. `}The map shows possible relationships, not conclusions.
        </p>
      </div>

      {open && <DetailPanel map={map} node={selectedNode} caseId={caseId} analysed={data.analysed} onSelect={select} onClose={() => setPanel(false)} onInspect={setRecordId} />}
      <RecordSheet recordId={recordId} tz={timezone} onClose={() => setRecordId(null)} />
    </div>
  )
}
