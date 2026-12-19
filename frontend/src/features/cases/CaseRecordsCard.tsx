import { ChevronRight, LockKeyhole, ShieldAlert } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router'
import { toast } from 'sonner'
import { ErrorState, HoldBadge, LoadingBlock, Spinner } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogFooter } from '@/components/ui/dialog'
import { Card, CardHeader, Field, Input, NativeSelect } from '@/components/ui/primitives'
import { useAction, useApi } from '@/hooks/useApi'
import { hasRole } from '@/lib/access'
import { api, errorMessage } from '@/lib/api'
import { formatDate } from '@/lib/format'
import { HOLD } from '@/lib/labels'
import type { CaseDetail, DeletionCheck, HoldType } from '@/types/api'
import { DeleteCaseDialog } from './CaseDeletion'
import { PasswordConfirmDialog } from './PasswordConfirmDialog'

/** Holds and permanent deletion: at the end of the overview, deliberately out of the way. */
export function CaseRecordsCard({ c, onChanged }: { c: CaseDetail; onChanged: () => void }) {
  const [placing, setPlacing] = useState(false)
  const [releasing, setReleasing] = useState(false)
  if (c.is_synthetic || !hasRole(c, 'editor')) return null
  const owner = hasRole(c, 'owner')
  const changed = () => {
    setPlacing(false)
    setReleasing(false)
    onChanged()
  }

  return (
    <Card>
      <CardHeader title="Record keeping" description="A hold stops the case from being permanently deleted, whatever its status." />
      <div className="flex flex-wrap items-center justify-between gap-4 p-4">
        {c.hold_type ? (
          <div className="min-w-0 flex-1 basis-72">
            <HoldBadge type={c.hold_type} />
            <p className="mt-2 break-words text-[13.5px] text-ink-2">{c.hold_reason}</p>
            <p className="mt-1 text-xs text-muted">
              Placed {formatDate(c.hold_placed_at, c.timezone)}
              {c.hold_placed_by_name && ` by ${c.hold_placed_by_name}`}
              {!owner && '. Only the owner can release it.'}
            </p>
          </div>
        ) : (
          <p className="text-[13.5px] text-ink-2">No hold on this case.</p>
        )}
        {!c.hold_type && (
          <Button size="sm" variant="secondary" onClick={() => setPlacing(true)}>
            <LockKeyhole /> Place hold
          </Button>
        )}
        {c.hold_type && owner && (
          <Button size="sm" variant="secondary" onClick={() => setReleasing(true)}>
            Release hold
          </Button>
        )}
      </div>
      {owner && <PermanentDeletion c={c} />}

      <Dialog open={placing} onOpenChange={setPlacing}>
        <DialogContent title="Place a hold" description={`${c.title} · ${c.case_number}`}>
          {placing && <HoldForm c={c} onCancel={() => setPlacing(false)} onDone={changed} />}
        </DialogContent>
      </Dialog>
      <PasswordConfirmDialog
        open={releasing}
        onOpenChange={setReleasing}
        title="Release the hold?"
        description={`${c.title} · ${c.case_number}`}
        confirmLabel="Release hold"
        onConfirm={async (password) => {
          await api.post(`/cases/${c.id}/hold/release`, { password })
          toast.success('Hold released')
          changed()
        }}
      >
        <p className="text-[13.5px] leading-relaxed text-ink-2">
          Without the hold, the case can be permanently deleted once it is solved or archived and its retention period is over. Release it only if the reason no longer applies: “{c.hold_reason}”.
        </p>
      </PasswordConfirmDialog>
    </Card>
  )
}

function HoldForm({ c, onCancel, onDone }: { c: CaseDetail; onCancel: () => void; onDone: () => void }) {
  const [type, setType] = useState<HoldType>('legal')
  const [reason, setReason] = useState('')
  const { busy, run } = useAction()
  const submit = (e: FormEvent) => {
    e.preventDefault()
    void run(async () => {
      try {
        await api.post(`/cases/${c.id}/hold`, { type, reason })
        toast.success(`${HOLD[type].label} placed`)
        onDone()
      } catch (err) {
        toast.error(errorMessage(err))
      }
    })
  }
  return (
    <form onSubmit={submit} className="space-y-4">
      <Field label="Type" hint={HOLD[type].description}>
        <NativeSelect value={type} onChange={(e) => setType(e.target.value as HoldType)}>
          {Object.entries(HOLD).map(([k, h]) => (
            <option key={k} value={k}>
              {h.label}
            </option>
          ))}
        </NativeSelect>
      </Field>
      <Field label="Reason" hint="Shown on the case and kept in the audit log.">
        <Input required minLength={3} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. Court order number" />
      </Field>
      <DialogFooter>
        <Button type="button" variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
        <Button type="submit" disabled={busy || reason.trim().length < 3}>
          {busy ? <Spinner /> : <LockKeyhole />} Place hold
        </Button>
      </DialogFooter>
    </form>
  )
}

/** Closed by default. The button exists only when the server says that deletion is allowed. */
function PermanentDeletion({ c }: { c: CaseDetail }) {
  const [shown, setShown] = useState(false)
  return (
    <div className="border-t border-line">
      <button
        type="button"
        aria-expanded={shown}
        onClick={() => setShown((s) => !s)}
        className="flex w-full items-center gap-1.5 px-4 py-3 text-left text-[13px] text-muted transition-colors hover:text-ink"
      >
        <ChevronRight className={shown ? 'size-4 rotate-90' : 'size-4'} /> Permanent deletion
      </button>
      {shown && <DeletionPanel key={`${c.status}-${c.hold_type ?? ''}-${c.solved_at ?? ''}`} c={c} />}
    </div>
  )
}

function DeletionPanel({ c }: { c: CaseDetail }) {
  const [deleting, setDeleting] = useState(false)
  const navigate = useNavigate()
  const { data, error, reload } = useApi(() => api.get<DeletionCheck>(`/cases/${c.id}/deletion`).then((r) => r.data), [c.id])
  const byMistake = !!data && !data.can_delete && data.mistake_reasons.length === 0
  return (
    <div className="px-4 pb-4 text-[13.5px] leading-relaxed text-ink-2">
      {error && <ErrorState message={error} onRetry={reload} />}
      {!data && !error && <LoadingBlock rows={1} />}
      {data && !data.can_delete && (
        <div className="flex gap-3 rounded-md bg-subtle px-3.5 py-3">
          <ShieldAlert className="mt-0.5 size-4 shrink-0 text-muted" />
          <div>
            <p className="font-medium text-ink">This case cannot be permanently deleted now.</p>
            <ul className="mt-1 list-disc space-y-1 pl-4 text-[13px]">
              {data.reasons.map((r) => (
                <li key={r}>{r}</li>
              ))}
            </ul>
          </div>
        </div>
      )}
      {data && (data.can_delete || byMistake) && (
        <div className="mt-3 space-y-3 first:mt-0">
          {byMistake ? (
            <p>
              <b className="font-semibold text-ink">Created by mistake, or only for testing?</b> This case was never shared and has no report, so you can delete it now without waiting. It removes the case and its files, and it cannot be undone.
            </p>
          ) : (
            <p>
              Archiving keeps every record and is the recommended way to put a case away. Permanent deletion removes the case, its evidence files and its reports for everyone, and it cannot be undone.
            </p>
          )}
          {data.has_password ? (
            <Button size="sm" variant="ghost" className="-ml-2.5 text-danger hover:text-danger" onClick={() => setDeleting(true)}>
              {byMistake ? 'Delete this unneeded case…' : 'Permanently delete…'}
            </Button>
          ) : (
            <p className="text-[13px] text-muted">
              Your account has no password yet. <Link to="/settings" className="font-medium text-brand hover:underline">Set one in Settings</Link> first: it is needed to confirm that it is you.
            </p>
          )}
          <DeleteCaseDialog c={c} mistake={byMistake} open={deleting} onOpenChange={setDeleting} onDone={() => void navigate(c.status === 'archived' ? '/cases/archived' : '/cases')} />
        </div>
      )}
    </div>
  )
}
