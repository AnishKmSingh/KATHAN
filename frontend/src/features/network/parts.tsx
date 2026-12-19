import { UserRoundCheck } from 'lucide-react'
import type { ReactNode } from 'react'
import { PersonAvatar } from '@/components/PersonAvatar'
import { Badge } from '@/components/ui/primitives'
import type { Basis, MapLink } from '@/lib/evidenceMap'
import { needsReview } from '@/lib/evidenceMap'
import { CATEGORY_LABEL, FINDING_STATUS } from '@/lib/labels'
import { cn } from '@/lib/utils'
import type { FindingStatus, NetworkNode } from '@/types/api'
import { BASIS, RELATION, statementKind } from './basis'
import { SourceArt } from './SourceArt'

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

const SURFACE: Record<CardState, string> = {
  selected: 'border-brand shadow-pop ring-2 ring-brand/25',
  related: 'border-line-strong shadow-card',
  plain: 'border-line shadow-card',
  dim: 'border-line [&>*]:opacity-50 hover:[&>*]:opacity-100 focus-visible:[&>*]:opacity-100 focus-within:[&>*]:opacity-100',
}

interface CardProps {
  node: NetworkNode
  state: CardState
  onSelect: () => void
}

const FOCUS = 'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-ring'

/** A pinned photo print. The string starts at the pin. */
export function PersonCard({ node, state, onSelect, tilt }: CardProps & { tilt: string }) {
  return (
    <button
      type="button"
      data-card={node.id}
      aria-pressed={state === 'selected'}
      title={state === 'selected' ? 'Show the claims of everyone' : `Show only the claims of ${node.label}`}
      onClick={onSelect}
      className={cn('flex w-32 flex-col items-center rounded-[3px] border bg-surface p-2 pb-2.5 text-center transition-transform duration-200 hover:rotate-0 hover:border-brand motion-reduce:transition-none', state !== 'selected' && tilt, FOCUS, SURFACE[state])}
    >
      <PersonAvatar personId={node.data.person_id} name={node.label} version={node.data.photo_version} size="lg" className="h-[92px] w-full rounded-[2px] bg-linear-to-b from-[#b9c8d6] to-[#8fa3b6] text-[26px] font-semibold text-white ring-0 [&_img]:object-[50%_25%]" />
      <span className="mt-2 block w-full break-words text-[13px] font-semibold leading-tight text-ink">{node.label}</span>
      <span className="mt-0.5 block text-[11.5px] leading-tight text-muted">{node.data.role || node.sublabel}</span>
    </button>
  )
}

export function ClaimCard({ node, state, onSelect }: CardProps) {
  const finding = node.data.finding_status as FindingStatus | undefined
  return (
    <button
      type="button"
      data-card={node.id}
      aria-pressed={state === 'selected'}
      onClick={onSelect}
      className={cn('block w-full rounded-lg border bg-surface px-4 py-3 text-left transition-shadow hover:border-brand hover:shadow-pop motion-reduce:transition-none', FOCUS, SURFACE[state])}
    >
      <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <span className={cn('font-mono text-xs font-semibold', state === 'selected' ? 'text-brand-strong' : 'text-muted')}>{node.label}</span>
        <Badge className={finding ? FINDING_STATUS[finding]?.tone : 'bg-subtle text-muted'}>{finding ? FINDING_STATUS[finding]?.short : 'Not analysed'}</Badge>
        {needsReview(node) && (
          <span className="ml-auto text-warn" title="Needs human review">
            <UserRoundCheck className="size-3.5" /> <span className="sr-only">Needs human review</span>
          </span>
        )}
      </span>
      <span className={cn('mt-1.5 line-clamp-2 text-[13.5px] leading-snug text-ink', state === 'selected' && 'font-medium')}>{node.sublabel}</span>
    </button>
  )
}

/** A statement or an evidence record, as a sheet of paper. `link` says how it relates to the selected claim. */
export function ItemCard({ node, state, onSelect, link, source }: CardProps & { link?: MapLink; source: ReactNode }) {
  const statement = node.type === 'statement'
  const kind = statementKind(node.data.source_type)
  const art = !statement ? (node.data.category ?? 'other') : node.data.source_type === 'audio' || node.data.source_type === 'video' ? node.data.source_type : 'statement'
  return (
    <div data-card={node.id} className={cn('rounded-[3px] border transition-shadow hover:shadow-pop motion-reduce:transition-none bg-surface hover:border-brand', SURFACE[state])}>
      <button type="button" aria-pressed={state === 'selected'} onClick={onSelect} className={cn('flex w-full items-start gap-3 rounded-sm px-3 pt-3 text-left', FOCUS)}>
        <SourceArt kind={art} />
        <span className="min-w-0 flex-1">
          <span className="block text-xs text-muted">{statement ? kind : (CATEGORY_LABEL[node.data.category] ?? 'Record')}</span>
          <span className="mt-0.5 line-clamp-2 break-words text-pretty text-[13px] font-medium leading-snug text-ink">{statement ? node.label : node.sublabel}</span>
          {!statement && node.data.timestamp && <span className="mt-0.5 block text-xs tabular text-ink-2">{node.data.timestamp}</span>}
          {(node.data.filename || !statement) && (
            <span className="mt-0.5 block break-all text-xs text-muted">
              {node.data.filename}
              {!statement && ` · ${node.label}`}
            </span>
          )}
        </span>
      </button>
      <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1 px-3 pb-2.5 pt-2">
        {link && <BasisTag basis={link.basis} />}
        {link?.status && <RelationBadge status={link.status} />}
        <span className="ml-auto">{source}</span>
      </div>
    </div>
  )
}
