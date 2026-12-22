// Building blocks of Search Across Cases: search tabs, photo picker, decisions, evidence links and activity.
import { CircleAlert, FileText, History, Search, UserRound } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router'
import { toast } from 'sonner'
import { CategoryIcon, EmptyState, ErrorState, LoadingBlock, Spinner } from '@/components/common'
import { PersonAvatar } from '@/components/PersonAvatar'
import { Button } from '@/components/ui/button'
import { Badge, Input, Textarea } from '@/components/ui/primitives'
import { useAction, useApi } from '@/hooks/useApi'
import { api, errorMessage } from '@/lib/api'
import { DECISIONS, MATCH_CLASS, SEARCH_KINDS } from '@/lib/crossCase'
import { formatDateTime, relativeTime } from '@/lib/format'
import { cn } from '@/lib/utils'
import type { CrossCaseActivity, CrossCaseEntity, CrossCaseKind, MatchClass, MatchDecision, MatchOccurrence, PhotoChoice } from '@/types/api'

export function ClassBadge({ value, className }: { value: MatchClass; className?: string }) {
  const c = MATCH_CLASS[value]
  return (
    <Badge className={cn('ring-1 ring-inset', c.tone, className)} title={c.description}>
      {c.label}
    </Badge>
  )
}

/** The picture of a result: the person's photograph, or the icon of what was searched. */
export function EntityPicture({ entity, size = 'md' }: { entity: CrossCaseEntity; size?: 'md' | 'lg' | 'xl' }) {
  if (entity.photo_person_id || entity.kind === 'person' || entity.kind === 'face')
    return <PersonAvatar personId={entity.photo_person_id ?? ''} name={entity.label} version={entity.photo_person_id ? entity.photo_updated_at : null} size={size} />
  const Icon = SEARCH_KINDS.find((k) => k.id === entity.kind)?.icon ?? UserRound
  return (
    <span className={cn('inline-flex shrink-0 items-center justify-center rounded-full bg-brand-soft text-brand ring-1 ring-brand/15', size === 'md' ? 'size-10' : size === 'lg' ? 'size-16' : 'size-24')}>
      <Icon className={size === 'md' ? 'size-4' : 'size-7'} />
    </span>
  )
}

export function MethodTabs({ value, onChange }: { value: CrossCaseKind; onChange: (k: CrossCaseKind) => void }) {
  return (
    <div role="tablist" aria-label="Search by" className="scroll-thin flex gap-1 overflow-x-auto rounded-xl border border-line bg-surface p-1 shadow-card">
      {SEARCH_KINDS.map(({ id, label, icon: Icon }) => (
        <button
          key={id}
          type="button"
          role="tab"
          aria-selected={value === id}
          onClick={() => onChange(id)}
          className={cn(
            'flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg px-3 py-2.5 text-[13px] font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-ring',
            value === id ? 'bg-brand text-white shadow-card' : 'text-ink-2 hover:bg-subtle hover:text-ink',
          )}
        >
          <Icon className="size-4" /> {label}
        </button>
      ))}
    </div>
  )
}

/** Face search: pick a stored photograph. Nothing is uploaded or sent anywhere. */
export function PhotoPicker({ selected, onPick }: { selected: string; onPick: (personId: string) => void }) {
  const { data, error, loading, reload } = useApi(() => api.get<PhotoChoice[]>('/cross-case/photos').then((r) => r.data))
  const [filter, setFilter] = useState('')
  if (error) return <ErrorState message={error} onRetry={reload} />
  if (loading && !data) return <LoadingBlock rows={2} />
  const shown = (data ?? []).filter((p) => `${p.name} ${p.case_number} ${p.case_title}`.toLowerCase().includes(filter.trim().toLowerCase()))
  return (
    <div>
      {(data?.length ?? 0) > 8 && (
        <div className="relative mb-3 max-w-xs">
          <Search className="pointer-events-none absolute left-3 top-2.5 size-4 text-faint" />
          <Input className="pl-9" placeholder="Filter by name or case" value={filter} onChange={(e) => setFilter(e.target.value)} />
        </div>
      )}
      {data?.length === 0 ? (
        <p className="rounded-md bg-canvas px-3 py-3 text-[13px] text-muted">No person in your cases has a photograph yet. Add one in a case's people list.</p>
      ) : (
        <div className="scroll-thin grid max-h-64 grid-cols-[repeat(auto-fill,minmax(9.5rem,1fr))] gap-2 overflow-y-auto pr-1">
          {shown.map((p) => (
            <button
              key={p.person_id}
              type="button"
              aria-pressed={selected === p.person_id}
              onClick={() => onPick(p.person_id)}
              className={cn(
                'flex items-center gap-2.5 rounded-lg border bg-surface p-2 text-left transition-colors hover:border-brand focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-ring',
                selected === p.person_id ? 'border-brand bg-brand-soft/50' : 'border-line',
              )}
            >
              <PersonAvatar personId={p.person_id} name={p.name} version={p.photo_updated_at} size="md" />
              <span className="min-w-0 text-xs">
                <span className="block truncate font-medium text-ink">{p.name}</span>
                <span className="block truncate font-mono text-[11px] text-muted">{p.case_number}</span>
              </span>
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

export function Decision({ entity, query, onDecided }: { entity: CrossCaseEntity; query: string; onDecided: (e: CrossCaseEntity) => void }) {
  const [note, setNote] = useState('')
  const { busy, run } = useAction()
  const [pending, setPending] = useState<MatchDecision | null>(null)
  const decide = (status: MatchDecision) =>
    run(async () => {
      setPending(status)
      try {
        const { data } = await api.post<CrossCaseEntity>('/cross-case/verifications', { kind: entity.kind, query, key: entity.key, status, note })
        onDecided(data)
        setNote('')
        toast.success('Your decision is recorded in the audit log.')
      } catch (err) {
        toast.error(errorMessage(err))
      } finally {
        setPending(null)
      }
    })
  return (
    <section className="rounded-lg border border-line p-4">
      <h4 className="text-[13px] font-semibold text-ink">Investigator verification</h4>
      {entity.case_count < 2 ? (
        <p className="mt-1 text-xs text-muted">A match needs at least two cases.</p>
      ) : (
        <>
          <p className="mt-1 text-xs text-muted">A match is a lead. Decide only after checking the sources. Needs the Analyst role in every case listed.</p>
          <Textarea className="mt-3" rows={2} maxLength={1000} placeholder="Reason (optional), e.g. phone and device confirmed with the operator" value={note} onChange={(e) => setNote(e.target.value)} />
          <div className="mt-2 flex flex-wrap gap-2">
            {DECISIONS.map((d) => (
              <Button key={d.id} size="sm" variant={d.id === 'confirmed' ? 'default' : d.id === 'rejected' ? 'secondary' : 'outline'} disabled={busy} onClick={() => void decide(d.id)}>
                {pending === d.id && <Spinner />} {d.label}
              </Button>
            ))}
          </div>
        </>
      )}
      {entity.history.length > 0 && (
        <ol className="mt-4 space-y-2 border-t border-line pt-3">
          {entity.history.map((v, i) => (
            <li key={i} className="flex items-start gap-2 text-xs">
              <ClassBadge value={v.status === 'confirmed' ? 'human_verified' : v.status === 'rejected' ? 'rejected' : 'needs_review'} className="shrink-0" />
              <span className="min-w-0 text-ink-2">
                {v.actor_name} · <span title={v.created_at}>{relativeTime(v.created_at)}</span>
                {v.note && <span className="block text-muted">“{v.note}”</span>}
              </span>
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}

const SOURCE_ICON = { person: UserRound, statement: FileText, evidence: null } as const

function OccurrenceRow({ o, tz }: { o: MatchOccurrence; tz: string }) {
  const Icon = SOURCE_ICON[o.source_type]
  return (
    <li className="flex items-start gap-3 px-3 py-2.5 text-[13px]">
      <span className="mt-0.5 rounded-md bg-subtle p-1.5 text-muted">{Icon ? <Icon className="size-3.5" /> : <CategoryIcon category={o.category ?? 'other'} className="size-3.5" />}</span>
      <div className="min-w-0 flex-1">
        <p className="font-medium text-ink">{o.label}</p>
        <p className="text-xs text-ink-2">{o.detail}</p>
        {o.excerpt && <p className="mt-1 rounded bg-canvas px-2 py-1 text-xs italic text-ink-2">{o.excerpt}</p>}
        {(o.first_at || o.last_at) && (
          <p className="mt-0.5 text-[11px] tabular text-muted">
            {formatDateTime(o.first_at, tz, { seconds: true })}
            {o.last_at && o.last_at !== o.first_at && ` → ${formatDateTime(o.last_at, tz, { seconds: true })}`}
          </p>
        )}
      </div>
      <Link to={o.path} className="shrink-0 text-xs font-medium text-brand hover:underline">
        Open
      </Link>
    </li>
  )
}

export function EvidenceLinksTab({ entity }: { entity: CrossCaseEntity }) {
  return (
    <div className="space-y-4">
      <p className="text-xs text-muted">Every place the match was found, in the cases you can open. Rows of replaced evidence files are not used.</p>
      {entity.cases.map((c) => (
        <section key={c.case_id} id={`match-${c.case_id}`} className="scroll-mt-4">
          <h4 className="mb-1.5 flex items-center gap-2 text-[13px] font-semibold text-ink">
            <span className="font-mono text-xs font-normal text-muted">{c.case_number}</span> {c.title}
          </h4>
          <ul className="divide-y divide-line rounded-lg border border-line">
            {c.occurrences.map((o) => (
              <OccurrenceRow key={`${o.source_type}-${o.source_id}-${o.matched_value}`} o={o} tz={c.timezone} />
            ))}
          </ul>
        </section>
      ))}
    </div>
  )
}

export function ActivityTab({ entity, query }: { entity: CrossCaseEntity; query: string }) {
  const { data, error, loading, reload } = useApi(
    () => api.get<CrossCaseActivity[]>('/cross-case/activity', { params: { kind: entity.kind, q: query, key: entity.key } }).then((r) => r.data),
    [entity.key, query, entity.history.length],
  )
  if (error) return <ErrorState message={error} onRetry={reload} />
  if (loading && !data) return <LoadingBlock rows={4} />
  if (!data?.length) return <EmptyState icon={History} title="No activity recorded" />
  return (
    <ol className="relative space-y-3 border-l border-line pl-5">
      {data.map((e) => (
        <li key={e.id} className="relative text-[13px]">
          <span className={cn('absolute -left-[1.6rem] top-1 size-2.5 rounded-full ring-4 ring-surface', e.action.startsWith('cross_case') ? 'bg-brand' : 'bg-line-strong')} />
          <p className="text-ink">{e.summary}</p>
          <p className="text-xs text-muted">
            {e.case_number && <span className="font-mono">{e.case_number} · </span>}
            {e.actor_name} · <span title={e.created_at}>{relativeTime(e.created_at)}</span>
          </p>
        </li>
      ))}
    </ol>
  )
}

export function FaceNotice({ notes }: { notes: string[] }) {
  return (
    <div className="flex gap-2.5 rounded-lg border border-info/20 bg-info-soft px-3.5 py-3 text-[13px] text-info">
      <CircleAlert className="mt-0.5 size-4 shrink-0" />
      <div className="space-y-1">
        {notes.map((n) => (
          <p key={n}>{n}</p>
        ))}
        <p>A match is never proof of identity or of wrongdoing.</p>
      </div>
    </div>
  )
}
