import { Ban, Check, ListChecks, Pencil, RotateCcw } from 'lucide-react'
import { useMemo, useState, type FormEvent } from 'react'
import { Link } from 'react-router'
import { toast } from 'sonner'
import { EmptyState, ErrorState, LoadingBlock, MethodBadge, Spinner } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogFooter } from '@/components/ui/dialog'
import { Tooltip } from '@/components/ui/menu'
import { Badge, Card, Field, Input, NativeSelect, Textarea } from '@/components/ui/primitives'
import { useCase } from '@/features/cases/CaseLayout'
import { useAction, useApi } from '@/hooks/useApi'
import { atLeast } from '@/lib/access'
import { api, errorMessage } from '@/lib/api'
import { formatDateTime, isoToLocalInput, localInputToIso } from '@/lib/format'
import { EVENT_TYPE_LABEL, PRECISION_LABEL } from '@/lib/labels'
import { cn } from '@/lib/utils'
import type { CaseDetail, Claim, StatementSummary } from '@/types/api'

const REVIEW_TONE: Record<string, string> = {
  pending: 'bg-subtle text-muted',
  accepted: 'bg-brand-soft text-brand-strong',
  edited: 'bg-info-soft text-info',
  rejected: 'bg-danger-soft text-danger',
}

export function ClaimTime({ claim, tz }: { claim: Claim; tz: string }) {
  const inferred = claim.inferred_fields.includes('time_start')
  if (!claim.time_start) return <span className="text-faint">No time stated</span>
  const prefix = { approximate: '≈ ', after: 'after ', before: 'before ' }[claim.time_precision] ?? ''
  return (
    <span className="tabular">
      <span className={cn(inferred && 'border-b border-dashed border-ai')}>
        {prefix}
        {formatDateTime(claim.time_start, tz)}
        {claim.time_end && ` – ${formatDateTime(claim.time_end, tz, { date: false })}`}
      </span>
      <span className="ml-1.5 text-[11px] text-muted">{PRECISION_LABEL[claim.time_precision]}</span>
      {inferred && (
        <Tooltip content="This time was inferred from another part of the statement (e.g. “after reaching home”). It was not stated explicitly.">
          <Badge className="ml-1.5 bg-ai-soft text-ai">inferred</Badge>
        </Tooltip>
      )}
    </span>
  )
}

function EditClaimDialog({ claim, c, onSaved }: { claim: Claim; c: CaseDetail; onSaved: () => void }) {
  const [open, setOpen] = useState(false)
  const [form, setForm] = useState({
    normalized_claim: claim.normalized_claim,
    subject: claim.subject,
    event_type: claim.event_type,
    polarity: claim.polarity,
    counterpart_person_id: claim.counterpart_person_id ?? '',
    location_id: claim.location_id ?? '',
    time_precision: claim.time_precision,
    time_start: isoToLocalInput(claim.time_start, c.timezone),
    time_end: isoToLocalInput(claim.time_end, c.timezone),
  })
  const { busy, run } = useAction()
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [k]: e.target.value }))
  const submit = (e: FormEvent) => {
    e.preventDefault()
    void run(async () => {
      try {
        await api.patch(`/claims/${claim.id}`, {
          normalized_claim: form.normalized_claim,
          subject: form.subject,
          event_type: form.event_type,
          polarity: form.polarity,
          counterpart_person_id: form.counterpart_person_id || null,
          location_id: form.location_id || null,
          time_precision: form.time_precision,
          time_start: localInputToIso(form.time_start, c.timezone),
          time_end: localInputToIso(form.time_end, c.timezone),
        })
        toast.success(`${claim.claim_code} updated (marked as edited by investigator)`)
        setOpen(false)
        onSaved()
      } catch (err) {
        toast.error(errorMessage(err))
      }
    })
  }
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <Tooltip content="Edit claim">
        <Button size="icon-sm" variant="ghost" onClick={() => setOpen(true)} aria-label={`Edit ${claim.claim_code}`}>
          <Pencil />
        </Button>
      </Tooltip>
      <DialogContent wide title={`Edit claim ${claim.claim_code}`} description="The original sentence is kept unchanged. Your edits are recorded in the audit log.">
        <form onSubmit={submit} className="grid gap-4 sm:grid-cols-2">
          <div className="rounded-md bg-canvas px-3 py-2 text-[13px] italic text-ink-2 sm:col-span-2">“{claim.original_sentence}”</div>
          <Field label="Normalised claim" className="sm:col-span-2">
            <Textarea rows={2} value={form.normalized_claim} onChange={set('normalized_claim')} />
          </Field>
          <Field label="Event type">
            <NativeSelect value={form.event_type} onChange={set('event_type')}>
              {Object.entries(EVENT_TYPE_LABEL).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </NativeSelect>
          </Field>
          <Field label="Polarity">
            <NativeSelect value={form.polarity} onChange={set('polarity')}>
              <option value="affirmed">Affirmed (it happened)</option>
              <option value="negated">Negated (it did not happen)</option>
            </NativeSelect>
          </Field>
          <Field label="Other person involved">
            <NativeSelect value={form.counterpart_person_id} onChange={set('counterpart_person_id')}>
              <option value="">None</option>
              {c.persons.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </NativeSelect>
          </Field>
          <Field label="Place">
            <NativeSelect value={form.location_id} onChange={set('location_id')}>
              <option value="">None</option>
              {c.locations.map((l) => (
                <option key={l.id} value={l.id}>
                  {l.name}
                </option>
              ))}
            </NativeSelect>
          </Field>
          <Field label="Time precision">
            <NativeSelect value={form.time_precision} onChange={set('time_precision')}>
              {Object.entries(PRECISION_LABEL).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </NativeSelect>
          </Field>
          <Field label="Who or what it is about" hint="Only claims about the speaker are compared with their records.">
            <Input required maxLength={200} value={form.subject} onChange={set('subject')} />
          </Field>
          <Field label={`Time start (${c.timezone})`}>
            <Input type="datetime-local" value={form.time_start} onChange={set('time_start')} />
          </Field>
          <Field label={`Time end (${c.timezone})`} hint="For ranges only">
            <Input type="datetime-local" value={form.time_end} onChange={set('time_end')} />
          </Field>
          <div className="sm:col-span-2">
            <DialogFooter>
              <Button type="submit" disabled={busy}>
                {busy && <Spinner />} Save claim
              </Button>
            </DialogFooter>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  )
}

export function ClaimsTab() {
  const { caseData: c, reloadCase } = useCase()
  const canEdit = atLeast(c, 'editor')
  const claims = useApi(() => api.get<Claim[]>(`/cases/${c.id}/claims`).then((r) => r.data), [c.id])
  const statements = useApi(() => api.get<StatementSummary[]>(`/cases/${c.id}/statements`).then((r) => r.data), [c.id])
  const [filter, setFilter] = useState('')
  const [busyId, setBusyId] = useState<string | null>(null)

  const grouped = useMemo(() => {
    const by = new Map<string, Claim[]>()
    for (const cl of claims.data ?? []) {
      if (filter && cl.review_status !== filter) continue
      by.set(cl.statement_id, [...(by.get(cl.statement_id) ?? []), cl])
    }
    return by
  }, [claims.data, filter])

  const review = async (cl: Claim, decision: 'accept' | 'reject' | 'reset') => {
    setBusyId(cl.id)
    try {
      await api.post(`/claims/${cl.id}/review`, { decision })
      await claims.reload()
      void reloadCase()
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusyId(null)
    }
  }

  const persons = Object.fromEntries(c.persons.map((p) => [p.id, p.name]))
  const places = Object.fromEntries(c.locations.map((l) => [l.id, l.name]))

  return (
    <div>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <p className="max-w-3xl text-[13px] text-muted">
          Each claim links back to its exact wording in the statement. Review every claim — rejected claims are excluded from analysis.
          Dashed underlines mark values that were <span className="text-ai">inferred</span>, not stated.
        </p>
        <NativeSelect className="w-48" value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Filter by review status">
          <option value="">All review states</option>
          <option value="pending">Pending review</option>
          <option value="accepted">Accepted</option>
          <option value="edited">Edited</option>
          <option value="rejected">Rejected</option>
        </NativeSelect>
      </div>
      {(claims.error || statements.error) && <ErrorState message={claims.error ?? statements.error ?? ''} onRetry={claims.reload} />}
      {claims.loading && !claims.data && <LoadingBlock rows={6} />}
      {claims.data && claims.data.length === 0 && (
        <EmptyState icon={ListChecks} title="No claims yet" action={<Button asChild size="sm"><Link to="../statements">Go to statements</Link></Button>}>
          Open a statement and run claim extraction.
        </EmptyState>
      )}
      <div className="space-y-5">
        {[...grouped.entries()].map(([sid, list]) => {
          const st = statements.data?.find((s) => s.id === sid)
          return (
            <Card key={sid} className="scroll-thin overflow-x-auto">
              <div className="flex items-center justify-between border-b border-line bg-canvas px-4 py-2.5">
                <Link to={`../statements?id=${sid}`} className="text-[13px] font-semibold text-ink hover:text-brand">
                  {st?.title ?? 'Statement'} <span className="font-normal text-muted">· {st?.person_name ?? 'Unattributed'}</span>
                </Link>
                <span className="text-xs text-muted">{list.length} claims</span>
              </div>
              <table className="w-full min-w-[760px] text-left text-[13px]">
                <thead className="text-xs text-muted">
                  <tr className="border-b border-line">
                    <th className="w-16 px-4 py-2 font-medium">ID</th>
                    <th className="px-2 py-2 font-medium">Claim</th>
                    <th className="px-2 py-2 font-medium">Type</th>
                    <th className="px-2 py-2 font-medium">Time</th>
                    <th className="px-2 py-2 font-medium">Entities</th>
                    <th className="px-2 py-2 font-medium">Source</th>
                    <th className="px-4 py-2 text-right font-medium">Review</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line">
                  {list.map((cl) => (
                    <tr key={cl.id} className={cn('align-top', cl.review_status === 'rejected' && 'opacity-55')}>
                      <td className="px-4 py-3 font-mono text-xs font-semibold text-brand">{cl.claim_code}</td>
                      <td className="max-w-md px-2 py-3">
                        <p className="font-medium text-ink">{cl.normalized_claim}</p>
                        <p className="mt-1 text-xs italic text-muted">“{cl.original_sentence}”</p>
                        {cl.char_start !== null && <p className="mt-0.5 text-[11px] text-faint">chars {cl.char_start}–{cl.char_end}</p>}
                      </td>
                      <td className="px-2 py-3">
                        <Badge className={cl.polarity === 'negated' ? 'bg-warn-soft text-warn' : 'bg-subtle text-ink-2'}>{EVENT_TYPE_LABEL[cl.event_type] ?? cl.event_type}</Badge>
                      </td>
                      <td className="px-2 py-3 text-ink-2">
                        <ClaimTime claim={cl} tz={c.timezone} />
                        {cl.time_text && <p className="mt-0.5 text-xs text-muted">stated: “{cl.time_text}”</p>}
                      </td>
                      <td className="px-2 py-3 text-xs text-ink-2">
                        {cl.counterpart_person_id && <div>Person: {persons[cl.counterpart_person_id]}</div>}
                        {cl.location_id && <div>Place: {places[cl.location_id]}</div>}
                        {!cl.counterpart_person_id && !cl.location_id && <span className="text-faint">—</span>}
                      </td>
                      <td className="px-2 py-3">
                        <MethodBadge method={cl.extraction_method} />
                        {cl.extraction_confidence !== null && <p className="mt-1 text-[11px] text-muted">model confidence {Math.round(cl.extraction_confidence * 100)}%</p>}
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex items-center justify-end gap-1">
                          <Badge className={cn('mr-1', REVIEW_TONE[cl.review_status])}>{cl.review_status}</Badge>
                          {!canEdit ? null : busyId === cl.id ? (
                            <Spinner />
                          ) : (
                            <>
                              {cl.review_status !== 'accepted' && cl.review_status !== 'rejected' && (
                                <Tooltip content="Accept claim">
                                  <Button size="icon-sm" variant="ghost" onClick={() => void review(cl, 'accept')} aria-label="Accept">
                                    <Check className="text-ok" />
                                  </Button>
                                </Tooltip>
                              )}
                              {cl.review_status !== 'rejected' ? (
                                <Tooltip content="Reject claim (excluded from analysis)">
                                  <Button size="icon-sm" variant="ghost" onClick={() => void review(cl, 'reject')} aria-label="Reject">
                                    <Ban className="text-danger" />
                                  </Button>
                                </Tooltip>
                              ) : (
                                <Tooltip content="Reset to pending">
                                  <Button size="icon-sm" variant="ghost" onClick={() => void review(cl, 'reset')} aria-label="Reset">
                                    <RotateCcw />
                                  </Button>
                                </Tooltip>
                              )}
                              <EditClaimDialog claim={cl} c={c} onSaved={() => void claims.reload()} />
                            </>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Card>
          )
        })}
      </div>
    </div>
  )
}
