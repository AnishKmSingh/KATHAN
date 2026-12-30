import {
  ArrowLeftRight,
  CircleAlert,
  Cpu,
  ExternalLink,
  FileSearch,
  Info,
  Link2,
  Play,
  Quote,
  Scale,
  ShieldAlert,
} from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { toast } from 'sonner'
import {
  CategoryIcon,
  FindingStatusBadge,
  HighlightedText,
  MethodBadge,
  ProvenanceBadge,
  ReviewBadge,
  Spinner,
  SyntheticBadge,
} from '@/components/common'
import { Button } from '@/components/ui/button'
import { Tooltip } from '@/components/ui/menu'
import { Badge, Card, Textarea } from '@/components/ui/primitives'
import { ClaimTime } from '@/features/claims/ClaimsTab'
import { EvidenceSheet, RecordSheet, RecordSummary } from '@/features/evidence/components'
import { api, errorMessage } from '@/lib/api'
import { formatDateTime, humanizeSeconds } from '@/lib/format'
import { lastSeenStart } from '@/lib/videoIntel'
import { CATEGORY_LABEL, EVENT_TYPE_LABEL, FINDING_STATUS } from '@/lib/labels'
import { cn } from '@/lib/utils'
import type { Finding } from '@/types/api'

const RESULT_TONE: Record<string, string> = {
  match: 'bg-ok-soft text-ok',
  mismatch: 'bg-warn-soft text-warn',
  partial: 'bg-info-soft text-info',
  info: 'bg-subtle text-muted',
}
const ROLE_TONE: Record<string, string> = {
  primary: 'bg-ink text-white',
  supporting: 'bg-brand-soft text-brand-strong',
  context: 'bg-subtle text-ink-2',
}
const CONFIDENCE_HELP =
  'How closely the record matches the claim under the analysis rules (time window, identifiers, distance). It is NOT a probability that anyone is lying.'

const REVIEW_ACTIONS = [
  { action: 'reviewed', label: 'Mark reviewed' },
  { action: 'accepted', label: 'Accept for further investigation' },
  { action: 'needs_more_evidence', label: 'Requires additional evidence' },
  { action: 'dismissed', label: 'Dismiss' },
] as const

function SectionLabel({ icon: Icon, children }: { icon: typeof Info; children: ReactNode }) {
  return (
    <p className="flex items-center gap-1.5 text-[13px] font-semibold text-ink-2">
      <Icon className="size-3.5" /> {children}
    </p>
  )
}

export function FindingView({ finding: f, canReview, onChanged }: { finding: Finding; canReview: boolean; onChanged: (f: Finding) => void }) {
  const tz = f.case_timezone
  const [recordId, setRecordId] = useState<string | null>(null)
  const [playAt, setPlayAt] = useState<number | null>(null)
  const moment = f.matching_attributes.find((a) => a.video_moment)?.video_moment
  const lastSeenAt = lastSeenStart(moment)
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState<string | null>(null)
  const primary = f.evidence.find((e) => e.role === 'primary')
  const others = f.evidence.filter((e) => e !== primary)
  const status = FINDING_STATUS[f.status]
  const diff = f.time_difference_seconds

  const review = async (action: string) => {
    setBusy(action)
    try {
      const { data } = await api.post<Finding>(`/findings/${f.id}/review`, { action, note: note || null })
      setNote('')
      toast.success('Review decision recorded')
      onChanged(data)
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(null)
    }
  }

  return (
    <div className="space-y-5">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-mono text-xs text-muted">{f.finding_code}</span>
            <FindingStatusBadge status={f.status} size="lg" />
            <ReviewBadge status={f.review_status} />
          </div>
          <h2 className="mt-2 text-lg font-semibold leading-snug tracking-tight text-ink">{f.title}</h2>
          <p className="mt-1 text-[13px] text-muted">{status.description}</p>
        </div>
        <div className="flex items-center gap-2">
          <Tooltip content={CONFIDENCE_HELP}>
            <Badge className="bg-subtle text-ink-2 ring-1 ring-inset ring-line-strong">Match strength: {f.confidence}</Badge>
          </Tooltip>
          <Tooltip content="This finding was produced by a deterministic rule, not by an AI model.">
            <Badge className="bg-subtle text-ink-2">
              <Cpu /> Rule {f.rule_id}
            </Badge>
          </Tooltip>
        </div>
      </div>

      {/* Side-by-side comparison */}
      <div className="grid grid-cols-[minmax(0,1fr)] gap-0 lg:grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)]">
        <Card className="flex flex-col">
          <div className="flex min-h-12 flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-2.5">
            <SectionLabel icon={Quote}>Statement claim</SectionLabel>
            <MethodBadge method={f.claim.extraction_method} />
          </div>
          <div className="flex-1 space-y-4 p-4">
            <div>
              <p className="mb-1.5 text-xs text-muted">
                Original statement · {f.statement_title}
                {f.statement_person && ` · ${f.statement_person}`}
              </p>
              <div className="rounded-md border border-line bg-canvas px-3 py-2.5 text-sm">
                <HighlightedText
                  text={f.statement_text}
                  spans={[{ id: f.claim.id, start: f.claim.char_start, end: f.claim.char_end, label: f.claim.claim_code }]}
                  activeId={f.claim.id}
                />
              </div>
            </div>
            <div>
              <p className="mb-1 text-xs text-muted">Extracted claim {f.claim.claim_code}</p>
              <p className="text-[15px] font-medium leading-snug text-ink">{f.claim.normalized_claim}</p>
            </div>
            <dl className="grid grid-cols-[96px_1fr] gap-y-1.5 text-[13px]">
              <dt className="text-muted">Claimed time</dt>
              <dd className="text-ink">
                <ClaimTime claim={f.claim} tz={tz} />
                {f.claim.time_text && <span className="block text-xs text-muted">stated as “{f.claim.time_text}”</span>}
              </dd>
              <dt className="text-muted">Event</dt>
              <dd className="text-ink">
                {EVENT_TYPE_LABEL[f.claim.event_type]}
                {f.claim.polarity === 'negated' && <Badge className="ml-1.5 bg-warn-soft text-warn">negative claim</Badge>}
              </dd>
              <dt className="text-muted">Subject</dt>
              <dd className="text-ink">{f.claim.subject}</dd>
            </dl>
          </div>
        </Card>

        <div className="flex items-center justify-center py-3 lg:px-3 lg:py-0">
          <div className="flex flex-col items-center gap-1.5">
            <div className="hidden h-10 w-px bg-line-strong lg:block" />
            <div className={cn('flex flex-col items-center rounded-full border bg-surface px-3 py-2 text-center shadow-card', f.status === 'potential_contradiction' ? 'border-warn/40' : 'border-line')}>
              <ArrowLeftRight className={cn('size-4', f.status === 'potential_contradiction' ? 'text-warn' : 'text-brand')} />
              {diff !== null && (
                <span className="mt-1 text-[11px] font-semibold tabular text-ink">
                  Δ {humanizeSeconds(diff)}
                  <span className="block font-normal text-muted">{diff >= 0 ? 'after claim' : 'before claim'}</span>
                </span>
              )}
            </div>
            <div className="hidden h-10 w-px bg-line-strong lg:block" />
          </div>
        </div>

        <Card className="flex flex-col">
          <div className="flex min-h-12 flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-2.5">
            <SectionLabel icon={FileSearch}>Digital record</SectionLabel>
            <div className="flex gap-1.5">
              {primary?.record.is_synthetic && <SyntheticBadge />}
              <ProvenanceBadge kind="source" />
            </div>
          </div>
          {primary ? (
            <div className="flex-1 space-y-4 p-4">
              <div className="flex items-center gap-2 text-[13px] text-ink-2">
                <span className="rounded-md bg-brand-soft p-1.5 text-brand">
                  <CategoryIcon category={primary.record.evidence_category} />
                </span>
                {CATEGORY_LABEL[primary.record.evidence_category]}
              </div>
              <div>
                <p className="text-xs text-muted">Record timestamp</p>
                <p className="text-xl font-semibold tabular tracking-tight text-ink">{formatDateTime(primary.record.timestamp, tz, { seconds: true })}</p>
                <p className="text-xs text-muted">as written in source: <span className="font-mono">{primary.record.timestamp_text}</span></p>
              </div>
              <p className="text-[14px] font-medium text-ink">
                <RecordSummary r={primary.record} />
              </p>
              <div className="rounded-md border border-line bg-canvas px-3 py-2 text-xs text-ink-2">
                <p className="flex items-center gap-1.5 font-medium text-ink">
                  <Link2 className="size-3.5" /> Source reference
                </p>
                <p className="mt-1 font-mono">
                  {primary.record.evidence_code} · {primary.record.original_filename} · row {primary.record.row_index}
                </p>
                <p className="mt-0.5">{primary.record.evidence_title}</p>
              </div>
              <Button size="sm" variant="secondary" onClick={() => setRecordId(primary.record.id)}>
                <ExternalLink /> Inspect original record
              </Button>
              {moment && (
                <div className="space-y-1.5 rounded-md border border-brand/30 bg-brand-soft/40 px-3 py-2.5">
                  <div className="flex flex-wrap gap-1.5">
                    <Button size="sm" onClick={() => setPlayAt(moment.play_from_seconds)}>
                      <Play /> Play from {moment.play_from_label}
                    </Button>
                    {lastSeenAt !== null && moment.last_seen_label && (
                      <Button size="sm" variant="secondary" onClick={() => setPlayAt(lastSeenAt)} title="Opens 5 seconds before the person is last seen in this sighting">
                        <Play /> Last seen {moment.last_seen_label}
                      </Button>
                    )}
                  </div>
                  <p className="text-xs text-ink-2">{moment.summary}</p>
                  <p className="text-xs text-muted">A confirmed sighting is an investigator's review of a possible face match, not an automatic identification.</p>
                </div>
              )}
            </div>
          ) : (
            <div className="flex flex-1 flex-col items-center justify-center p-6 text-center">
              <CircleAlert className="size-6 text-faint" />
              <p className="mt-2 text-sm font-medium text-ink">No directly comparable record</p>
              <p className="mt-1 max-w-xs text-[13px] text-muted">
                {f.status === 'unverifiable' ? 'No rule could compare this claim with the records.' : 'No records fell inside the analysis window for this claim.'}
              </p>
            </div>
          )}
        </Card>
      </div>

      {/* Explanation */}
      <Card className="scroll-thin overflow-x-auto">
        <div className="p-4">
          <div className="mb-2">
            <SectionLabel icon={Scale}>Why KATHAN flagged this relationship</SectionLabel>
          </div>
          <p className="text-[14px] leading-relaxed text-ink">{f.explanation}</p>
        </div>
        {f.matching_attributes.length > 0 && (
          <table className="w-full min-w-[560px] border-t border-line text-left text-[13px]">
            <thead className="bg-canvas text-xs text-muted">
              <tr>
                <th className="px-4 py-2 font-medium">Compared</th>
                <th className="px-3 py-2 font-medium">Claim</th>
                <th className="px-3 py-2 font-medium">Record</th>
                <th className="px-4 py-2 font-medium">Result</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {f.matching_attributes.map((a, i) => (
                <tr key={i} className="align-top">
                  <td className="px-4 py-2.5 font-medium text-ink">{a.attribute}</td>
                  <td className="px-3 py-2.5 text-ink-2">{a.claim_value}</td>
                  <td className="px-3 py-2.5 text-ink-2">
                    <span className="tabular">{a.evidence_value}</span>
                    {a.detail && <span className="mt-0.5 block text-xs text-muted">{a.detail}</span>}
                  </td>
                  <td className="px-4 py-2.5">
                    <Badge className={RESULT_TONE[a.result] ?? RESULT_TONE.info}>{a.result}</Badge>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>

      <div className="grid gap-5 lg:grid-cols-2">
        <Card className="p-4">
          <div className="mb-2">
            <SectionLabel icon={Info}>Uncertainty</SectionLabel>
          </div>
          <p className="text-[13.5px] leading-relaxed text-ink-2">{f.uncertainty || '—'}</p>
          <p className="mt-3 text-xs text-muted">
            Match strength <strong className="text-ink">{f.confidence}</strong> — {CONFIDENCE_HELP}
          </p>
        </Card>
        <Card className="p-4">
          <div className="mb-2">
            <SectionLabel icon={ShieldAlert}>Limitations</SectionLabel>
          </div>
          <ul className="space-y-1.5">
            {f.limitations.map((l, i) => (
              <li key={i} className="flex gap-2 text-[13px] leading-snug text-ink-2">
                <span className="mt-1.5 size-1.5 shrink-0 rounded-full bg-warn" />
                {l}
              </li>
            ))}
          </ul>
        </Card>
      </div>

      {others.length > 0 && (
        <Card>
          <div className="border-b border-line px-4 py-2.5">
            <SectionLabel icon={Link2}>Related records ({others.length})</SectionLabel>
          </div>
          <ul className="divide-y divide-line">
            {others.map((e) => (
              <li key={e.record.id}>
                <button onClick={() => setRecordId(e.record.id)} className="flex w-full items-start gap-3 px-4 py-2.5 text-left hover:bg-canvas">
                  <CategoryIcon category={e.record.evidence_category} className="mt-0.5 text-muted" />
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2 text-[13px]">
                      <Badge className={ROLE_TONE[e.role]}>{e.role}</Badge>
                      <span className="tabular font-medium text-ink">{formatDateTime(e.record.timestamp, tz, { seconds: true })}</span>
                      <span className="text-ink-2">
                        <RecordSummary r={e.record} />
                      </span>
                    </div>
                    <p className="mt-0.5 text-xs text-muted">{e.note}</p>
                  </div>
                  <span className="shrink-0 font-mono text-[11px] text-faint">
                    {e.record.evidence_code}:{e.record.row_index}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </Card>
      )}

      {/* Review */}
      <Card>
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-2.5">
          <SectionLabel icon={ShieldAlert}>Investigator review</SectionLabel>
          <ReviewBadge status={f.review_status} />
        </div>
        <div className="space-y-3 p-4">
          {canReview && (<>
          <Textarea rows={2} placeholder="Add a review note (recommended): what was checked, what is still needed…" value={note} onChange={(e) => setNote(e.target.value)} />
          <div className="flex flex-wrap gap-2">
            {REVIEW_ACTIONS.map(({ action, label }) => (
              <Button
                key={action}
                size="sm"
                variant={action === 'accepted' ? 'default' : action === 'dismissed' ? 'outline' : 'secondary'}
                disabled={busy !== null}
                onClick={() => void review(action)}
              >
                {busy === action && <Spinner />} {label}
              </Button>
            ))}
            {f.review_status !== 'pending' && (
              <Button size="sm" variant="ghost" disabled={busy !== null} onClick={() => void review('reopened')}>
                Reopen
              </Button>
            )}
          </div>
          </>)}
          {!canReview && f.review_actions.length === 0 && <p className="text-[13px] text-muted">Not reviewed yet.</p>}
          {f.review_actions.length > 0 && (
            <ol className="space-y-2 border-t border-line pt-3">
              {f.review_actions
                .slice()
                .reverse()
                .map((a) => (
                  <li key={a.id} className="text-[13px]">
                    <span className="font-medium text-ink">{a.action.replaceAll('_', ' ')}</span>
                    <span className="text-muted">
                      {' '}
                      · {a.user_name ?? 'system'} · {formatDateTime(a.created_at, tz)}
                    </span>
                    {a.note && <p className="mt-0.5 text-ink-2">{a.note}</p>}
                  </li>
                ))}
            </ol>
          )}
        </div>
      </Card>

      <RecordSheet recordId={recordId} tz={tz} onClose={() => setRecordId(null)} />
      {moment && playAt !== null && (
        <EvidenceSheet key={`${moment.evidence_item_id}@${playAt}`} itemId={moment.evidence_item_id} startAt={playAt} tz={tz} onClose={() => setPlayAt(null)} />
      )}
    </div>
  )
}
