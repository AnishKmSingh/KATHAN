// The result card, the cases it appears in, and the cross-case profile with its connection map.
import { Briefcase, CalendarDays, CircleAlert, ChevronRight, FileText, FolderOpen, Link2, Phone, Smartphone, UserRound, Waypoints } from 'lucide-react'
import { useNavigate } from 'react-router'
import { CaseStatusBadge, CategoryIcon } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/primitives'
import { mapPositions, SEARCH_KINDS } from '@/lib/crossCase'
import { formatDate } from '@/lib/format'
import { PERSON_ROLE } from '@/lib/labels'
import { initials, usePersonPhoto } from '@/lib/personPhoto'
import { cn } from '@/lib/utils'
import type { CaseMatch, CrossCaseEntity } from '@/types/api'
import { ClassBadge, Decision } from './parts'

const EVIDENCE_LABEL: Record<string, [string, string]> = {
  call: ['Call Records', 'Call Records'],
  gps: ['GPS Logs', 'GPS Logs'],
  wifi: ['Wi-Fi Logs', 'Wi-Fi Logs'],
  device: ['Device Logs', 'Device Logs'],
  cctv: ['CCTV Metadata', 'CCTV Metadata'],
  video: ['CCTV Footage', 'CCTV Footages'],
  other: ['Other Record', 'Other Records'],
}
/** Two looks for case cards, as in the design: teal and violet in turn. */
const TONES = [
  { tile: 'bg-brand-soft text-brand', card: 'border-brand/25 bg-brand-soft/60' },
  { tile: 'bg-ai-soft text-ai', card: 'border-ai/25 bg-ai-soft/70' },
]

function evidenceCounts(occurrences: CaseMatch['occurrences']) {
  const files: Record<string, number> = {}
  for (const o of occurrences) if (o.source_type === 'evidence') files[o.category ?? 'other'] = (files[o.category ?? 'other'] ?? 0) + 1
  return files
}

/** What was matched in one case: the person's recorded role, statements and evidence by kind. */
function matchedIn(c: CaseMatch) {
  const statements = new Set(c.occurrences.filter((o) => o.source_type === 'statement').map((o) => o.source_id)).size
  const chips: { key: string; icon: React.ReactNode; text: string; tone?: string }[] = c.people.map((p) => ({
    key: p.id,
    icon: <UserRound />,
    text: PERSON_ROLE[p.role]?.label ?? p.role,
    tone: PERSON_ROLE[p.role]?.tone,
  }))
  if (statements) chips.push({ key: 'st', icon: <FileText />, text: `${statements} ${statements === 1 ? 'Statement' : 'Statements'}` })
  for (const [cat, n] of Object.entries(evidenceCounts(c.occurrences))) {
    const [one, many] = EVIDENCE_LABEL[cat] ?? EVIDENCE_LABEL.other
    chips.push({ key: cat, icon: <CategoryIcon category={cat} />, text: n > 1 ? `${n} ${many}` : one })
  }
  return chips
}

/** A square photograph, the initials, or the icon of the identifier. */
export function EntityPhoto({ entity, className }: { entity: CrossCaseEntity; className?: string }) {
  const url = usePersonPhoto(entity.photo_person_id ?? '', entity.photo_person_id ? entity.photo_updated_at : null)
  const Icon = SEARCH_KINDS.find((k) => k.id === entity.kind)?.icon ?? UserRound
  return (
    <span className={cn('inline-flex shrink-0 select-none items-center justify-center overflow-hidden rounded-xl bg-brand-soft font-semibold text-brand-strong ring-1 ring-brand/15', className)} aria-hidden="true">
      {url ? (
        <img src={url} alt="" className="size-full object-cover" draggable={false} />
      ) : entity.kind === 'person' || entity.kind === 'face' ? (
        <span className="text-2xl">{initials(entity.label)}</span>
      ) : (
        <Icon className="size-1/3" />
      )}
    </span>
  )
}

export function EntityCard({ entity, selected, onOpen }: { entity: CrossCaseEntity; selected: boolean; onOpen: () => void }) {
  return (
    <article
      onClick={onOpen}
      className={cn(
        'flex cursor-pointer flex-col gap-4 rounded-xl border p-4 transition-colors sm:flex-row sm:items-center',
        selected ? 'border-brand/30 bg-brand-soft/50' : 'border-line bg-surface hover:border-line-strong',
      )}
    >
      <EntityPhoto entity={entity} className="size-24 sm:size-28" />
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="text-lg font-semibold text-ink">{entity.label}</h3>
          {entity.case_count > 1 && (
            <Badge className="bg-brand-soft text-brand-strong ring-1 ring-inset ring-brand/20">
              <Link2 /> Cross-Case Match
            </Badge>
          )}
        </div>
        <ul className="mt-1.5 space-y-1 text-[13px] text-ink-2">
          <li className="flex items-center gap-2">
            <UserRound className="size-4 text-muted" /> {entity.roles.join(' / ') || (entity.kind === 'person' ? 'Mentioned in statements' : 'Identifier')}
          </li>
          {entity.phone_numbers.length > 0 && (
            <li className="flex items-center gap-2">
              <Phone className="size-4 text-muted" /> {entity.phone_numbers.join(', ')}
            </li>
          )}
          {entity.device_ids.length > 0 && (
            <li className="flex items-center gap-2">
              <Smartphone className="size-4 text-muted" /> Device ID: {entity.device_ids.join(', ')}
            </li>
          )}
        </ul>
        <div className="mt-2 flex flex-wrap gap-1">
          {entity.classifications.map((c) => (
            <ClassBadge key={c} value={c} />
          ))}
          {entity.case_count === 1 && <Badge className="bg-subtle text-muted">Only in one case</Badge>}
        </div>
        <Warnings items={entity.warnings} />
      </div>
      <button
        type="button"
        onClick={(e) => {
          e.stopPropagation()
          onOpen()
        }}
        className="shrink-0 rounded-xl border border-line bg-surface px-5 py-3 text-center shadow-card hover:border-brand focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-ring"
        aria-label={`Open the cross-case profile of ${entity.label}`}
      >
        <span className="block text-xs text-muted">Found in</span>
        <span className="block text-lg font-semibold text-ink">
          {entity.case_count} {entity.case_count === 1 ? 'Case' : 'Cases'}
        </span>
      </button>
    </article>
  )
}

export function CaseList({ entity, onDetails }: { entity: CrossCaseEntity; onDetails: (caseId: string) => void }) {
  return (
    <section aria-label={`Cases where ${entity.label} appears`}>
      <h2 className="mb-3 text-base font-semibold text-ink">Cases where {entity.label} appears</h2>
      <ul className="space-y-3">
        {entity.cases.map((c, i) => {
          const tone = TONES[i % 2]
          return (
            <li key={c.case_id} className="rounded-xl border border-line bg-surface p-4 shadow-card">
              <div className="flex items-start gap-3">
                <span className={cn('hidden rounded-lg p-3 sm:block', tone.tile)}>{i % 2 ? <Briefcase className="size-5" /> : <FolderOpen className="size-5" />}</span>
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="text-[15px] font-semibold text-ink">
                      {c.case_number} · {c.title}
                    </h3>
                    <CaseStatusBadge status={c.status} />
                  </div>
                  <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[13px] text-muted">
                    {c.incident_date && (
                      <span className="flex items-center gap-1">
                        <CalendarDays className="size-3.5" /> {formatDate(c.incident_date)}
                      </span>
                    )}
                    <span aria-hidden="true">|</span> {c.category}
                    {c.lead && (
                      <>
                        <span aria-hidden="true">|</span> Lead: {c.lead}
                      </>
                    )}
                  </p>
                </div>
                <Button size="sm" variant="secondary" className="shrink-0" onClick={() => onDetails(c.case_id)}>
                  Match Details <ChevronRight />
                </Button>
              </div>
              <div className="mt-3 flex flex-wrap items-center gap-1.5 text-xs">
                <span className="mr-1 font-medium text-ink-2">Matched in:</span>
                {matchedIn(c).map((chip) => (
                  <span key={chip.key} className={cn('inline-flex items-center gap-1.5 rounded-md border border-line px-2 py-1 text-ink-2 [&_svg]:size-3.5', chip.tone)}>
                    {chip.icon} {chip.text}
                  </span>
                ))}
              </div>
            </li>
          )
        })}
      </ul>
    </section>
  )
}

/** The person or identifier in the middle, the cases around it. Clicking a case opens it. */
export function ConnectionMap({ entity }: { entity: CrossCaseEntity }) {
  const navigate = useNavigate()
  const spots = mapPositions(entity.cases.length)
  const caseCard = (c: CaseMatch, i: number) => (
    <button
      type="button"
      onClick={() => navigate(`/cases/${c.case_id}/overview`)}
      className={cn('relative w-full rounded-xl border px-3 pb-2.5 pt-5 text-center transition-shadow hover:shadow-card focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-ring', TONES[i % 2].card)}
      title={`Open ${c.case_number}`}
    >
      <span className={cn('absolute -top-4 left-1/2 -translate-x-1/2 rounded-full p-2 ring-4 ring-surface', TONES[i % 2].tile)}>
        {i % 2 ? <Briefcase className="size-4" /> : <FolderOpen className="size-4" />}
      </span>
      <span className="line-clamp-2 block text-[13px] font-semibold text-ink">{c.title}</span>
      <span className="block truncate text-xs text-ink-2">({c.case_number})</span>
      <span className="mt-0.5 block truncate text-[11px] text-muted">{c.people.map((p) => PERSON_ROLE[p.role]?.label ?? p.role).join(', ') || 'Mentioned'}</span>
    </button>
  )
  return (
    <section aria-label="Connection map">
      <h4 className="mb-3 flex items-center gap-2 text-[15px] font-semibold text-ink">
        <Waypoints className="size-5 text-ink-2" /> Connection Map
      </h4>
      <div className={cn('relative hidden sm:block', entity.cases.length > 2 ? 'h-96' : 'h-56')}>
        <svg className="absolute inset-0 size-full" aria-hidden="true">
          {spots.map((s, i) => (
            <line key={i} x1="50%" y1="50%" x2={`${s.x}%`} y2={`${s.y}%`} stroke={i % 2 ? 'var(--color-ai)' : 'var(--color-brand)'} strokeOpacity="0.55" strokeWidth="1.5" />
          ))}
        </svg>
        <div className="absolute left-1/2 top-1/2 flex -translate-x-1/2 -translate-y-1/2 flex-col items-center gap-2 text-center">
          <EntityPhoto entity={entity} className="size-24 rounded-full ring-4 ring-surface shadow-card" />
          <span className="max-w-40 truncate text-[15px] font-semibold text-ink">{entity.label}</span>
        </div>
        {entity.cases.map((c, i) => (
          <div key={c.case_id} className="absolute w-36 -translate-x-1/2 -translate-y-1/2 lg:w-40" style={{ left: `${spots[i].x}%`, top: `${spots[i].y}%` }}>
            {caseCard(c, i)}
          </div>
        ))}
      </div>
      <ol className="space-y-5 border-l-2 border-brand/30 pl-5 pt-3 sm:hidden">
        {entity.cases.map((c, i) => (
          <li key={c.case_id}>{caseCard(c, i)}</li>
        ))}
      </ol>
    </section>
  )
}

function Warnings({ items }: { items: string[] }) {
  if (!items.length) return null
  return (
    <ul className="mt-2 space-y-1">
      {items.map((w) => (
        <li key={w} className="flex gap-1.5 rounded-md bg-warn-soft px-2 py-1.5 text-xs text-warn">
          <CircleAlert className="mt-px size-3.5 shrink-0" /> {w}
        </li>
      ))}
    </ul>
  )
}

function Tile({ icon, value, label }: { icon: React.ReactNode; value: number; label: string }) {
  return (
    <div className="rounded-xl border border-line px-2 py-3 text-center">
      <p className="flex items-center justify-center gap-1.5 text-xl font-semibold tabular text-ink [&_svg]:size-5 [&_svg]:text-ink-2">
        {icon} {value}
      </p>
      <p className="mt-0.5 text-xs text-ink-2">{label}</p>
    </div>
  )
}

export function ProfileTab({ entity, query, onDecided }: { entity: CrossCaseEntity; query: string; onDecided: (e: CrossCaseEntity) => void }) {
  const files: Record<string, number> = {}
  for (const c of entity.cases) for (const [k, n] of Object.entries(evidenceCounts(c.occurrences))) files[k] = (files[k] ?? 0) + n
  const top = Object.entries(files).sort((a, b) => b[1] - a[1]).slice(0, 2)
  const tiles = [
    { icon: <FolderOpen />, value: entity.case_count, label: entity.case_count === 1 ? 'Case' : 'Cases' },
    { icon: <FileText />, value: entity.statement_count, label: entity.statement_count === 1 ? 'Statement' : 'Statements' },
    ...top.map(([cat, n]) => ({ icon: <CategoryIcon category={cat} />, value: n, label: (EVIDENCE_LABEL[cat] ?? EVIDENCE_LABEL.other)[n === 1 ? 0 : 1] })),
  ]
  if (tiles.length < 4) tiles.push({ icon: <Link2 />, value: entity.evidence_count, label: entity.evidence_count === 1 ? 'Evidence File' : 'Evidence Files' })
  const what = entity.kind === 'person' || entity.kind === 'face' ? entity.roles.join(' / ') || 'Mentioned in statements' : SEARCH_KINDS.find((k) => k.id === entity.kind)?.label
  return (
    <div className="space-y-5">
      <div className="flex items-center gap-4">
        <EntityPhoto entity={entity} className="size-24 sm:size-28" />
        <div className="min-w-0">
          <h3 className="text-lg font-semibold text-ink">{entity.label} – Cross-Case Profile</h3>
          <dl className="mt-1.5 grid grid-cols-[6.5rem_minmax(0,1fr)] gap-y-1 text-[13px]">
            <dt className="text-ink-2">Entity Type:</dt>
            <dd className="text-ink">{what}</dd>
            {entity.phone_numbers.length > 0 && (
              <>
                <dt className="text-ink-2">Phone:</dt>
                <dd className="text-ink">{entity.phone_numbers.join(', ')}</dd>
              </>
            )}
            {entity.device_ids.length > 0 && (
              <>
                <dt className="text-ink-2">Device ID:</dt>
                <dd className="text-ink">{entity.device_ids.join(', ')}</dd>
              </>
            )}
          </dl>
        </div>
      </div>
      <Warnings items={entity.warnings} />
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        {tiles.slice(0, 4).map((t) => (
          <Tile key={t.label} {...t} />
        ))}
      </div>
      <div className="flex gap-3 rounded-xl bg-brand-soft/70 p-4">
        <Link2 className="mt-0.5 size-5 shrink-0 text-brand" />
        <div>
          <p className="text-[14px] font-semibold text-ink">Cross-Case Insight</p>
          <p className="mt-1 text-[13px] leading-relaxed text-ink-2">{entity.insight}</p>
          <p className="mt-1.5 text-[11px] text-muted">Written by KATHAN's matching rules from the records listed under Evidence Links, not by AI.</p>
        </div>
      </div>
      {entity.case_count > 1 && <ConnectionMap entity={entity} />}
      <section>
        <h4 className="mb-2 text-[13px] font-semibold text-ink">Recorded involvement in each case</h4>
        <ul className="divide-y divide-line rounded-xl border border-line text-[13px]">
          {entity.cases.map((c) => (
            <li key={c.case_id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2">
              <span className="min-w-0">
                <span className="font-mono text-xs text-muted">{c.case_number}</span> <span className="text-ink">{c.title}</span>
              </span>
              <span className="flex flex-wrap gap-1">
                {c.people.length ? (
                  c.people.map((p) => (
                    <Badge key={p.id} className={PERSON_ROLE[p.role]?.tone ?? 'bg-subtle text-ink-2'}>
                      {p.name}: {PERSON_ROLE[p.role]?.label ?? p.role}
                    </Badge>
                  ))
                ) : (
                  <Badge className="bg-subtle text-muted">Mentioned in a statement only</Badge>
                )}
              </span>
            </li>
          ))}
        </ul>
      </section>
      {entity.links.length > 0 && (
        <section>
          <h4 className="mb-2 text-[13px] font-semibold text-ink">Why these cases are linked</h4>
          <ul className="space-y-2">
            {entity.links.map((l) => (
              <li key={`${l.case_a}-${l.case_b}`} className="rounded-xl border border-line p-3 text-[13px]">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="flex items-center gap-1.5 font-mono text-xs text-ink-2">
                    {entity.cases.find((c) => c.case_id === l.case_a)?.case_number} <Link2 className="size-3.5 text-brand" /> {entity.cases.find((c) => c.case_id === l.case_b)?.case_number}
                  </span>
                  <ClassBadge value={l.match_type} />
                </div>
                <ul className="mt-1.5 list-disc space-y-0.5 pl-5 text-xs text-ink-2">
                  {l.reasons.map((r) => (
                    <li key={r}>{r}</li>
                  ))}
                </ul>
              </li>
            ))}
          </ul>
        </section>
      )}
      <Decision entity={entity} query={query} onDecided={onDecided} />
    </div>
  )
}
