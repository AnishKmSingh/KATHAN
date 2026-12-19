import { FileText, UserRoundCheck } from 'lucide-react'
import type { ReactNode } from 'react'
import { CategoryIcon } from '@/components/common'
import { PersonAvatar } from '@/components/PersonAvatar'
import { Badge } from '@/components/ui/primitives'
import type { Basis, MapLink } from '@/lib/evidenceMap'
import { needsReview } from '@/lib/evidenceMap'
import { CATEGORY_LABEL, FINDING_STATUS } from '@/lib/labels'
import { cn } from '@/lib/utils'
import type { FindingStatus, NetworkNode } from '@/types/api'
import { BASIS, RELATION } from './basis'

export function BasisSwatch({ basis }: { basis: Basis }) {
  return (
    <svg width="20" height="6" aria-hidden="true" className="shrink-0">
      <line x1="0" y1="3" x2="20" y2="3" stroke={BASIS[basis].color} strokeWidth="2" strokeDasharray={BASIS[basis].dash} />
    </svg>
  )
}

export function BasisTag({ basis }: { basis: Basis }) {
  return (
    <span className={cn('inline-flex items-center gap-1.5 text-xs font-medium', BASIS[basis].tone)}>
      <BasisSwatch basis={basis} /> {BASIS[basis].label}
    </span>
  )
}

export function RelationBadge({ status }: { status: string | null }) {
  const r = status ? RELATION[status] : undefined
  return r ? <Badge className={r.tone}>{r.label}</Badge> : null
}

export type CardState = 'selected' | 'related' | 'dim' | 'plain'

function MapCard({ id, state, onSelect, children, className }: { id: string; state: CardState; onSelect: () => void; children: ReactNode; className?: string }) {
  return (
    <button
      type="button"
      data-card={id}
      aria-pressed={state === 'selected'}
      onClick={onSelect}
      className={cn(
        'block w-full rounded-lg border bg-surface px-3 py-2.5 text-left hover:border-brand focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-ring',
        state === 'selected' && 'border-brand shadow-card ring-2 ring-brand/25',
        state === 'related' && 'border-brand/50',
        (state === 'plain' || state === 'dim') && 'border-line',
        state === 'dim' && 'opacity-60 hover:opacity-100 focus-visible:opacity-100',
        className,
      )}
    >
      {children}
    </button>
  )
}

interface CardProps {
  node: NetworkNode
  state: CardState
  onSelect: () => void
}

export function PersonCard({ node, state, onSelect, note }: CardProps & { note?: string }) {
  return (
    <MapCard id={node.id} state={state} onSelect={onSelect}>
      <span className="flex items-center gap-2.5">
        <PersonAvatar personId={node.data.person_id} name={node.label} version={node.data.photo_version} size="sm" />
        <span className="min-w-0">
          <span className="block break-words text-[13.5px] font-semibold leading-snug text-ink">{node.label}</span>
          <span className="block text-xs text-muted">{node.data.role || node.sublabel}</span>
        </span>
      </span>
      {note && <span className="mt-2 block text-xs text-ink-2">{note}</span>}
    </MapCard>
  )
}

export function ClaimCard({ node, state, onSelect, source, basis }: CardProps & { source?: string; basis?: Basis }) {
  const finding = node.data.finding_status as FindingStatus | undefined
  return (
    <MapCard id={node.id} state={state} onSelect={onSelect} className="px-3.5 py-3">
      <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <span className="font-mono text-xs font-medium text-muted">{node.label}</span>
        {finding && <Badge className={FINDING_STATUS[finding]?.tone}>{FINDING_STATUS[finding]?.short}</Badge>}
        {needsReview(node) && (
          <span className="ml-auto inline-flex items-center gap-1 text-xs font-medium text-warn">
            <UserRoundCheck className="size-3.5" /> Needs review
          </span>
        )}
      </span>
      <span className="mt-1.5 line-clamp-3 text-[13.5px] font-medium leading-snug text-ink">{node.sublabel}</span>
      <span className="mt-2 flex flex-wrap items-center justify-between gap-x-3 gap-y-1 text-xs text-muted">
        {source && (
          <span className="flex min-w-0 items-center gap-1">
            <FileText className="size-3 shrink-0" /> <span className="truncate">{source}</span>
          </span>
        )}
        {basis && <BasisTag basis={basis} />}
      </span>
    </MapCard>
  )
}

/** A statement file or an evidence record. `links` says how it relates to what is in focus. */
export function ItemCard({ node, state, onSelect, links, claimCodes }: CardProps & { links: MapLink[]; claimCodes: string[] }) {
  const statement = node.type === 'statement'
  const first = links[0]
  return (
    <MapCard id={node.id} state={state} onSelect={onSelect}>
      <span className="flex items-start gap-2.5">
        <span className={cn('mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-md', statement ? 'bg-subtle text-ink-2' : 'bg-brand-soft text-brand-strong')}>
          {statement ? <FileText className="size-4" /> : <CategoryIcon category={node.data.category ?? 'other'} className="size-4" />}
        </span>
        <span className="min-w-0 flex-1">
          <span className="block text-xs text-muted">
            {statement ? 'Statement' : (CATEGORY_LABEL[node.data.category] ?? 'Record')}
            {!statement && node.data.timestamp && <> · <span className="tabular">{node.data.timestamp}</span></>}
          </span>
          <span className="mt-0.5 line-clamp-2 break-words text-[13px] font-medium leading-snug text-ink">{statement ? node.label : node.sublabel}</span>
          {!statement && <span className="mt-0.5 block font-mono text-[11.5px] text-muted">{node.label}</span>}
        </span>
      </span>
      {(first || claimCodes.length > 0) && (
        <span className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-1">
          {claimCodes.length === 0 && first?.status && <RelationBadge status={first.status} />}
          {first && <BasisTag basis={first.basis} />}
          {claimCodes.length > 0 && <span className="text-xs text-muted">For {claimCodes.slice(0, 4).join(', ')}{claimCodes.length > 4 && ` and ${claimCodes.length - 4} more`}</span>}
        </span>
      )}
    </MapCard>
  )
}
