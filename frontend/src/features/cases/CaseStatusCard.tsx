import { Archive, CircleCheck, Siren, TriangleAlert } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { toast } from 'sonner'
import { CaseStatusBadge, HoldBadge, Spinner, UrgentBadge } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogFooter } from '@/components/ui/dialog'
import { Card, Field, Textarea } from '@/components/ui/primitives'
import { useAction } from '@/hooks/useApi'
import { atLeast, hasRole } from '@/lib/access'
import { api, errorMessage } from '@/lib/api'
import { formatDate, formatDateTime, relativeTime } from '@/lib/format'
import { CASE_STATUS, SETTABLE_STATUSES } from '@/lib/labels'
import { cn } from '@/lib/utils'
import type { CaseDetail, CaseStatus } from '@/types/api'
import { ArchiveCaseDialog, RestoreCaseButton } from './CaseArchive'

/**
 * Case status on the overview. Editors change it; only they mark a case urgent.
 * A solved case can be archived; an archived case is read-only until it is restored.
 * Solved needs an explicit confirmation: no analysis result closes a case by itself.
 */
export function CaseStatusCard({ c, onChanged }: { c: CaseDetail; onChanged: () => void }) {
  const [confirmSolved, setConfirmSolved] = useState(false)
  const [archiving, setArchiving] = useState(false)
  const { busy, run } = useAction()
  const canEdit = atLeast(c, 'editor')
  const canRestore = c.status === 'archived' && hasRole(c, 'editor')
  const s = CASE_STATUS[c.status]

  const change = (status: CaseStatus) =>
    run(async () => {
      try {
        await api.post(`/cases/${c.id}/status`, { status })
        toast.success(`Case marked as ${CASE_STATUS[status].label.toLowerCase()}`)
        onChanged()
      } catch (e) {
        toast.error(errorMessage(e))
      }
    })

  const toggleUrgent = () =>
    run(async () => {
      try {
        await api.post(`/cases/${c.id}/urgent`, { is_urgent: !c.is_urgent })
        toast.success(c.is_urgent ? 'Urgent mark removed' : 'Case marked as urgent')
        onChanged()
      } catch (e) {
        toast.error(errorMessage(e))
      }
    })

  return (
    <Card className={cn('border-l-4 p-5', s?.border)}>
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <p className="text-xs font-medium text-muted">Case status</p>
          <div className="mt-1.5 flex flex-wrap items-center gap-2">
            <CaseStatusBadge status={c.status} className="px-2 py-1 text-[13px] [&_svg]:size-3.5" />
            {c.hold_type && <HoldBadge type={c.hold_type} />}
            {c.is_urgent && <UrgentBadge className="px-2 py-1 text-[13px] [&_svg]:size-3.5" />}
          </div>
          <p className="mt-2 text-[13px] leading-relaxed text-ink-2">{s?.description}</p>
          <p className="mt-1 text-xs text-muted">
            {(c.status === 'solved' || c.status === 'archived') && c.solved_at && <>Solved on {formatDate(c.solved_at, c.timezone)} · </>}
            {c.status_changed_at ? (
              <span title={formatDateTime(c.status_changed_at, c.timezone)}>
                Status last changed {relativeTime(c.status_changed_at)}
                {c.status_changed_by_name && <> by {c.status_changed_by_name}</>}
              </span>
            ) : (
              'Status not changed since the case was created'
            )}
          </p>
        </div>

        {canRestore && <RestoreCaseButton c={c} onDone={onChanged} />}
        {canEdit && (
          <div className="flex flex-col items-start gap-2 sm:items-end">
            <div className="flex flex-wrap gap-1 rounded-lg bg-subtle p-1" role="group" aria-label="Change case status">
              {SETTABLE_STATUSES.map((st) => (
                <button
                  key={st}
                  type="button"
                  disabled={busy || c.status === st}
                  aria-pressed={c.status === st}
                  onClick={() => (st === 'solved' ? setConfirmSolved(true) : void change(st))}
                  className={cn(
                    'flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-[13px] font-medium transition-colors',
                    c.status === st ? 'bg-surface text-ink shadow-card' : 'text-muted hover:text-ink disabled:opacity-60',
                  )}
                >
                  <span className={cn('size-2 rounded-full', CASE_STATUS[st].dot)} />
                  {st === 'solved' && c.status !== 'solved' ? 'Mark as solved' : CASE_STATUS[st].label}
                </button>
              ))}
            </div>
            <div className="flex flex-wrap gap-2">
              <Button size="sm" variant={c.is_urgent ? 'secondary' : 'ghost'} disabled={busy} onClick={() => void toggleUrgent()} className={cn(!c.is_urgent && 'text-danger hover:text-danger')}>
                {busy ? <Spinner /> : <Siren />} {c.is_urgent ? 'Remove urgent mark' : 'Mark as urgent'}
              </Button>
              {c.status === 'solved' && !c.is_synthetic && (
                <Button size="sm" variant="secondary" disabled={busy} onClick={() => setArchiving(true)}>
                  <Archive /> Archive case
                </Button>
              )}
            </div>
          </div>
        )}
      </div>

      <SolvedDialog c={c} open={confirmSolved} onOpenChange={setConfirmSolved} onDone={onChanged} />
      <ArchiveCaseDialog c={c} open={archiving} onOpenChange={setArchiving} onDone={onChanged} />
    </Card>
  )
}

function SolvedDialog({ c, open, onOpenChange, onDone }: { c: CaseDetail; open: boolean; onOpenChange: (o: boolean) => void; onDone: () => void }) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title={`Mark ${c.case_number} as solved?`} description={c.title}>
        {/* Mounted only while open, so the confirmation always starts unticked. */}
        {open && <SolvedForm c={c} onCancel={() => onOpenChange(false)} onDone={() => {
              onOpenChange(false)
              onDone()
            }} />}
      </DialogContent>
    </Dialog>
  )
}

function SolvedForm({ c, onCancel, onDone }: { c: CaseDetail; onCancel: () => void; onDone: () => void }) {
  const [sure, setSure] = useState(false)
  const [note, setNote] = useState('')
  const { busy, run } = useAction()
  const pending = c.stats.findings_pending_review

  const submit = (e: FormEvent) => {
    e.preventDefault()
    void run(async () => {
      try {
        await api.post(`/cases/${c.id}/status`, { status: 'solved', confirm_solved: true, note })
        toast.success('Case marked as solved')
        onDone()
      } catch (err) {
        toast.error(errorMessage(err))
      }
    })
  }

  return (
    <form onSubmit={submit} className="space-y-4">
      <p className="text-[13px] leading-relaxed text-ink-2">
        Marking the case as solved formally closes the investigation. It stays in your cases and can be reopened, or archived when you no longer need it. This change is recorded in the audit log.
      </p>
      <div className="flex gap-2.5 rounded-md bg-warn-soft px-3.5 py-3 text-[13px] leading-relaxed text-warn">
        <TriangleAlert className="mt-0.5 size-4 shrink-0" />
        <span>
          Analysis results never close a case. A completed analysis, or the absence of contradictions, does not mean the investigation is complete.
          {pending > 0 && (
            <>
              {' '}
              <b>{pending}</b> {pending === 1 ? 'finding is' : 'findings are'} still awaiting review.
            </>
          )}
        </span>
      </div>
      <Field label="Closing note (optional)" hint="Saved in the audit log, for example the outcome or a reference number.">
        <Textarea rows={2} maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} />
      </Field>
      <label className="flex items-start gap-2 text-[13px] leading-relaxed text-ink-2">
        <input type="checkbox" required className="mt-0.5 accent-brand" checked={sure} onChange={(e) => setSure(e.target.checked)} />
        <span>I am authorised to close this case, and I confirm the investigation is complete.</span>
      </label>
      <DialogFooter>
        <Button type="button" variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
        <Button type="submit" disabled={!sure || busy} className="bg-ok hover:bg-ok/90">
          {busy ? <Spinner /> : <CircleCheck />} Mark as solved
        </Button>
      </DialogFooter>
    </form>
  )
}
