import { ExternalLink, X } from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Link } from 'react-router'
import { KeyValue, ReviewBadge } from '@/components/common'
import { PersonAvatar } from '@/components/PersonAvatar'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/primitives'
import type { EvidenceMap, MapLink } from '@/lib/evidenceMap'
import { CATEGORY_LABEL, EVENT_TYPE_LABEL, FINDING_STATUS, PERSON_ROLE, methodInfo } from '@/lib/labels'
import type { FindingStatus, NetworkNode, ReviewStatus } from '@/types/api'
import { BASIS, statementKind } from './basis'
import { BasisTag, RelationBadge } from './parts'

const ROLE_TONE = Object.fromEntries(Object.values(PERSON_ROLE).map((r) => [r.label, r.tone]))
const CLAIM_REVIEW: Record<string, string> = { pending: 'Not reviewed yet', accepted: 'Accepted by an investigator', edited: 'Edited by an investigator' }

function title(n: NetworkNode) {
  return n.type === 'claim' ? `${n.label}: ${n.sublabel ?? ''}` : n.type === 'evidence' ? (n.sublabel ?? n.label) : n.label
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="border-t border-line pt-4">
      <h4 className="text-[13px] font-semibold text-ink">{title}</h4>
      <div className="mt-2">{children}</div>
    </section>
  )
}

/** Each relationship with the reason it is shown. The reasons come from the stored relationship, word for word. */
function Relations({ rows, onSelect, source }: { rows: { link: MapLink; other: NetworkNode }[]; onSelect: (id: string) => void; source: (n: NetworkNode) => ReactNode }) {
  const [all, setAll] = useState(false)
  return (
    <ul className="space-y-3">
      {(all ? rows : rows.slice(0, 6)).map(({ link, other }) => (
        <li key={link.edges.map((e) => e.id).join()} className="text-[13px] leading-relaxed">
          <button type="button" onClick={() => onSelect(other.id)} className="text-left font-medium text-ink hover:text-brand hover:underline">
            {title(other)}
          </button>
          <div className="mt-0.5 flex flex-wrap items-center gap-x-2.5 gap-y-1">
            <span className="inline-block text-xs text-muted first-letter:uppercase">{link.label}</span>
            <RelationBadge status={link.status} />
            <BasisTag basis={link.basis} />
          </div>
          {(other.data.timestamp || other.data.filename) && <p className="mt-0.5 break-all text-xs text-muted">{[other.data.timestamp, other.data.filename].filter(Boolean).join(' · ')}</p>}
          {link.edges.map((e) => (
            <p key={e.id} className="mt-1 break-words text-xs text-ink-2">
              <span className="text-muted">Why: </span>
              {e.basis_detail}
            </p>
          ))}
          <div className="mt-1 empty:hidden">{source(other)}</div>
        </li>
      ))}
      {!all && rows.length > 6 && (
        <li>
          <button type="button" className="text-[13px] font-medium text-brand hover:underline" onClick={() => setAll(true)}>
            Show all {rows.length}
          </button>
        </li>
      )}
    </ul>
  )
}

/** Numbers, devices and places joined to the selected card. They have no card of their own on the map. */
function Attributes({ map, node }: { map: EvidenceMap; node: NetworkNode }) {
  const rows = (map.edgesOf.get(node.id) ?? []).flatMap((edge) => {
    const other = map.nodes.get(edge.source === node.id ? edge.target : edge.source)
    return other && ['phone', 'device', 'location'].includes(other.type) ? [{ edge, other }] : []
  })
  if (rows.length === 0) return null
  return (
    <Section title="Numbers, devices and places">
      <ul className="space-y-2.5">
        {rows.map(({ edge, other }) => {
          const owners = (map.edgesOf.get(other.id) ?? []).map((e) => map.nodes.get(e.source)).filter((n) => n?.type === 'person' && n.id !== node.id)
          return (
            <li key={edge.id} className="text-[13px]">
              <span className="font-medium text-ink">{other.label}</span> <span className="text-xs text-muted">{edge.label}</span>
              {owners.length > 0 && <span className="text-xs text-muted"> · associated with {owners.map((o) => o?.label).join(', ')}</span>}
              <div className="mt-0.5">
                <BasisTag basis={edge.basis} />
              </div>
              <p className="mt-0.5 text-xs text-ink-2">{edge.basis_detail}</p>
            </li>
          )
        })}
      </ul>
      {node.type !== 'claim' && <p className="mt-2.5 text-xs text-muted">A number or device linked to a person is an association an investigator entered. It does not prove who used it.</p>}
    </Section>
  )
}

export function DetailPanel({ map, node, caseId, analysed, onSelect, onClose, source }: {
  map: EvidenceMap
  node: NetworkNode
  caseId: string
  analysed: boolean
  onSelect: (id: string) => void
  onClose: () => void
  /** The View Source action of a statement or record. */
  source: (node: NetworkNode) => ReactNode
}) {
  const ref = useRef<HTMLElement>(null)
  useEffect(() => {
    ref.current?.scrollTo({ top: 0 })
  }, [node.id])
  const rows = (links: MapLink[], type?: NetworkNode['type']) =>
    links.flatMap((link) => {
      const other = map.nodes.get(link.a === node.id ? link.b : link.a)
      return other && (!type || other.type === type) ? [{ link, other }] : []
    })
  const mine = (links: MapLink[]) => links.filter((l) => l.a === node.id || l.b === node.id)
  const group = (heading: string, list: ReturnType<typeof rows>) =>
    list.length > 0 && (
      <Section key={`${node.id}-${heading}`} title={heading}>
        <Relations rows={list} onSelect={onSelect} source={source} />
      </Section>
    )
  const d = node.data
  const basisNote = [...new Set([...mine(map.personClaim), ...mine(map.claimItem)].map((l) => l.basis))].includes('ai_suggested')

  return (
    <aside
      ref={ref}
      aria-label="Details"
      className="scroll-thin fixed inset-y-0 right-0 z-40 w-[360px] max-w-[92vw] overflow-y-auto border-l border-line bg-surface shadow-pop min-[1400px]:sticky min-[1400px]:inset-y-auto min-[1400px]:top-4 min-[1400px]:z-auto min-[1400px]:max-h-[calc(100vh-7rem)] min-[1400px]:w-auto min-[1400px]:self-start min-[1400px]:rounded-lg min-[1400px]:border min-[1400px]:shadow-card"
    >
      <Button size="icon-sm" variant="ghost" className="absolute right-2.5 top-2.5" aria-label="Close details" onClick={onClose}>
        <X />
      </Button>
      <div className="space-y-4 p-4">
        {node.type === 'person' && (
          <>
            <div className="flex items-center gap-3 pr-8">
              <PersonAvatar personId={d.person_id} name={node.label} version={d.photo_version} size="lg" />
              <div className="min-w-0">
                <h3 className="break-words text-base font-semibold text-ink">{node.label}</h3>
                <Badge className={ROLE_TONE[d.role] ?? 'bg-subtle text-ink-2'}>{d.role}</Badge>
              </div>
            </div>
            {d.notes && <p className="text-[13px] leading-relaxed text-ink-2">{d.notes}</p>}
            {group('Statements', rows(mine(map.personItem), 'statement'))}
            {group('Claims', rows(mine(map.personClaim)))}
            {group('Records with their number or device', rows(mine(map.personItem), 'evidence'))}
            <Attributes map={map} node={node} />
            <Link to={`/cases/${caseId}/overview`} className="inline-flex items-center gap-1.5 text-[13px] font-medium text-brand hover:underline">
              <ExternalLink className="size-3.5" /> Open case overview
            </Link>
          </>
        )}

        {node.type === 'claim' && (
          <>
            <div className="pr-8">
              <p className="font-mono text-xs text-muted">{node.label}</p>
              <h3 className="mt-1 text-[15px] font-semibold leading-snug text-ink">{node.sublabel}</h3>
            </div>
            {d.original_sentence && (
              <blockquote className="rounded-md bg-canvas px-3.5 py-3 text-[13px] leading-relaxed text-ink-2">
                <span className="mb-1 block text-xs text-muted">Original words in the statement</span>“{d.original_sentence}”
              </blockquote>
            )}
            <KeyValue
              items={[
                ['Type', EVENT_TYPE_LABEL[d.event_type] ?? d.event_type],
                ['Extracted by', methodInfo(d.method).label],
                ['Investigator review', CLAIM_REVIEW[d.review_status] ?? d.review_status],
              ]}
            />
            <Section title="What the analysis found">
              {d.finding_status ? (
                <div className="space-y-2 text-[13px] leading-relaxed text-ink-2">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <Badge className={FINDING_STATUS[d.finding_status as FindingStatus]?.tone}>{FINDING_STATUS[d.finding_status as FindingStatus]?.label}</Badge>
                    <ReviewBadge status={d.finding_review_status as ReviewStatus} />
                  </div>
                  <p>{d.finding_explanation}</p>
                  <Link to={`/cases/${caseId}/analysis?finding=${d.finding_id}`} className="inline-flex items-center gap-1.5 font-medium text-brand hover:underline">
                    <ExternalLink className="size-3.5" /> Open finding {d.finding_code}
                  </Link>
                </div>
              ) : (
                <p className="text-[13px] text-muted">
                  {analysed ? 'This claim was not part of the latest analysis. Run it again to compare the claim with the records.' : 'No analysis has run yet, so this claim has not been compared with the records.'}
                </p>
              )}
            </Section>
            {(d.finding_uncertainty || d.finding_limitations) && (
              <Section title="Uncertainty and limitations">
                <div className="space-y-1.5 text-[13px] leading-relaxed text-ink-2">
                  {d.finding_uncertainty && <p>{d.finding_uncertainty}</p>}
                  {d.finding_limitations && (
                    <ul className="list-disc space-y-1 pl-4">
                      {d.finding_limitations.split('\n').map((l) => (
                        <li key={l}>{l}</li>
                      ))}
                    </ul>
                  )}
                </div>
              </Section>
            )}
            {group('Related digital evidence', rows(mine(map.claimItem), 'evidence'))}
            {group('Original statement', rows(mine(map.claimItem), 'statement'))}
            {group('People', rows(mine(map.personClaim)))}
            <Attributes map={map} node={node} />
            <Link to={`/cases/${caseId}/claims`} className="inline-flex items-center gap-1.5 text-[13px] font-medium text-brand hover:underline">
              <ExternalLink className="size-3.5" /> Open claims to review
            </Link>
          </>
        )}

        {node.type === 'evidence' && (
          <>
            <div className="pr-8">
              <p className="text-xs text-muted">{CATEGORY_LABEL[d.category] ?? 'Record'}</p>
              <h3 className="mt-1 break-words text-[15px] font-semibold leading-snug text-ink">{node.sublabel}</h3>
            </div>
            <KeyValue items={[['Source', <span key="s" className="font-mono text-xs">{node.label}</span>], ['File', <span key="f" className="break-all">{d.filename}</span>], ['Timestamp', d.timestamp || 'Not recorded']]} />
            {source(node)}
            {group('Claims', rows(mine(map.claimItem)))}
            {group('People', rows(mine(map.personItem)))}
            <Attributes map={map} node={node} />
          </>
        )}

        {node.type === 'statement' && (
          <>
            <div className="pr-8">
              <p className="text-xs text-muted">{statementKind(d.source_type).label}</p>
              <h3 className="mt-1 break-words text-[15px] font-semibold leading-snug text-ink">{node.label}</h3>
            </div>
            {d.filename && <p className="break-all text-[13px] text-muted">{d.filename}</p>}
            {source(node)}
            {group('Made by', rows(mine(map.personItem)))}
            {group('Claims from this statement', rows(mine(map.claimItem)))}
          </>
        )}
        {basisNote && <p className="rounded-md bg-ai-soft px-3.5 py-2.5 text-xs leading-relaxed text-ai">{BASIS.ai_suggested.description}</p>}
      </div>
    </aside>
  )
}
