import { Info, Mail, Trash2, TriangleAlert } from 'lucide-react'
import { useEffect, useState, type FormEvent } from 'react'
import { useNavigate } from 'react-router'
import { toast } from 'sonner'
import { Spinner } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogFooter } from '@/components/ui/dialog'
import { Card, Field, Input, NativeSelect, Textarea } from '@/components/ui/primitives'
import { useAction } from '@/hooks/useApi'
import { atLeast } from '@/lib/access'
import { api, errorMessage } from '@/lib/api'
import { count } from '@/lib/format'
import { DELETION_REASON } from '@/lib/labels'
import type { CaseDetail, CaseSummary, OtpChallenge } from '@/types/api'

/**
 * "delete" moves a closed case to Deleted cases (restorable).
 * "erase" permanently removes a case that has been there long enough.
 * Both need the Case ID typed out and a code sent to the investigator's email.
 */
export function DeleteCaseDialog({ c, mode, open, onOpenChange, onDone }: { c: CaseSummary; mode: 'delete' | 'erase'; open: boolean; onOpenChange: (open: boolean) => void; onDone: () => void }) {
  const erase = mode === 'erase'
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title={erase ? `Permanently delete ${c.case_number}?` : `Delete ${c.case_number}?`} description={c.title}>
        {/* Mounted only while open, so every attempt starts from the beginning. */}
        <DeleteCaseForm c={c} erase={erase} onCancel={() => onOpenChange(false)} onDone={onDone} />
      </DialogContent>
    </Dialog>
  )
}

function DeleteCaseForm({ c, erase, onCancel, onDone }: { c: CaseSummary; erase: boolean; onCancel: () => void; onDone: () => void }) {
  const [typed, setTyped] = useState('')
  const [reason, setReason] = useState('')
  const [note, setNote] = useState('')
  const [challenge, setChallenge] = useState<OtpChallenge | null>(null)
  const [code, setCode] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [resendAt, setResendAt] = useState(0)
  const [now, setNow] = useState(() => Date.now())
  const { busy, run } = useAction()

  useEffect(() => {
    if (!challenge) return
    const t = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(t)
  }, [challenge])

  const base = `/cases/${c.id}/${erase ? 'erase' : 'delete'}`
  const attempt = (fn: () => Promise<void>) =>
    run(async () => {
      setError(null)
      try {
        await fn()
      } catch (e) {
        setError(errorMessage(e))
      }
    })

  const sendCode = () =>
    attempt(async () => {
      const ch = (await api.post<OtpChallenge>(`${base}/request-otp`, { case_number: typed })).data
      setChallenge(ch)
      setCode('')
      setNow(Date.now())
      setResendAt(Date.now() + ch.resend_after_seconds * 1000)
    })

  const confirm = () =>
    attempt(async () => {
      const body = { challenge_id: challenge?.challenge_id, code, ...(erase ? {} : { reason, note }) }
      const { message } = (await api.post<{ message: string }>(base, body)).data
      toast.success(message)
      onDone()
    })

  const submit = (e: FormEvent) => {
    e.preventDefault()
    void (challenge ? confirm() : sendCode())
  }

  const idMatches = typed.trim().toUpperCase() === c.case_number.toUpperCase()
  const ready = idMatches && (erase || (reason && (reason !== 'other' || note.trim())))
  const wait = Math.max(0, Math.ceil((resendAt - now) / 1000))
  const s = c.stats
  const contents = [count(s.statements, 'statement'), count(s.claims, 'claim'), count(s.evidence_items, 'evidence item'), count(s.reports, 'report')].join(', ')

  return (
    <form onSubmit={submit} className="space-y-4">
      {challenge ? (
        <>
          <div className="flex gap-3 text-[13.5px] leading-relaxed text-ink-2">
            <Mail className="mt-0.5 size-4 shrink-0 text-brand" />
            {challenge.delivery === 'email' ? (
              <p>
                We sent a 6-digit code to <strong className="font-medium text-ink">{challenge.email_masked}</strong>. Enter it to confirm that it is you. It expires in 5 minutes.
              </p>
            ) : (
              <p>
                Development mode: email is not configured, so <strong>no email was sent</strong>. The code is in the backend log (<code className="font-mono">docker compose logs backend</code>).
              </p>
            )}
          </div>
          <Field label="Verification code">
            <Input
              autoFocus
              value={code}
              onChange={(e) => setCode(e.target.value.replace(/\D/g, '').slice(0, 6))}
              inputMode="numeric"
              autoComplete="one-time-code"
              placeholder="000000"
              className="h-12 pl-[calc(0.75rem+0.4em)] text-center font-mono text-xl tracking-[0.4em]"
            />
          </Field>
          <p className="text-[13px] text-muted">
            Didn’t get it? Check spam, or{' '}
            {wait > 0 ? (
              <span className="tabular">resend in {wait}s</span>
            ) : (
              <button type="button" onClick={() => void sendCode()} disabled={busy} className="font-medium text-brand hover:underline">
                resend the code
              </button>
            )}
          </p>
        </>
      ) : (
        <>
          <div className={erase ? 'flex gap-3 rounded-md bg-danger-soft px-3.5 py-3 text-[13.5px] leading-relaxed text-danger' : 'flex gap-3 rounded-md bg-warn-soft px-3.5 py-3 text-[13.5px] leading-relaxed text-warn'}>
            <TriangleAlert className="mt-0.5 size-4 shrink-0" />
            <div>
              <p className="font-medium">
                {erase ? 'This erases the case and its original files. It cannot be undone.' : 'Are you sure you want to delete this case?'}
              </p>
              <p className="mt-1">Contains {contents}.</p>
            </div>
          </div>
          {!erase && (
            <>
              <p className="flex gap-2 text-[13px] leading-relaxed text-muted">
                <Info className="mt-0.5 size-4 shrink-0" />
                You can restore it from Deleted cases for at least 30 days. {s.reports === 0 && 'No report has been generated yet: consider saving a PDF report first.'}
              </p>
              <Field label="Reason">
                <NativeSelect value={reason} onChange={(e) => setReason(e.target.value)} required>
                  <option value="" disabled>
                    Choose a reason
                  </option>
                  {Object.entries(DELETION_REASON).map(([k, v]) => (
                    <option key={k} value={k}>
                      {v}
                    </option>
                  ))}
                </NativeSelect>
              </Field>
              <Field label={reason === 'other' ? 'Note' : 'Note (optional)'} hint="Kept in the audit log.">
                <Textarea rows={2} maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} required={reason === 'other'} />
              </Field>
            </>
          )}
          <Field label={`Type ${c.case_number} to confirm`}>
            <Input className="font-mono" value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" spellCheck={false} />
          </Field>
        </>
      )}
      {error && (
        <p role="alert" className="rounded-md bg-danger-soft px-3.5 py-2.5 text-[13px] leading-relaxed text-danger">
          {error}
        </p>
      )}
      <DialogFooter>
        <Button type="button" variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
        {challenge ? (
          <Button type="submit" variant="danger" disabled={busy || code.length !== 6}>
            {busy ? <Spinner /> : <Trash2 />} {erase ? 'Delete permanently' : 'Delete case'}
          </Button>
        ) : (
          <Button type="submit" disabled={busy || !ready}>
            {busy && <Spinner />} Send code to my email
          </Button>
        )}
      </DialogFooter>
    </form>
  )
}

/** Shown on the case overview: close the finished case first, then delete it. */
export function CloseAndDeleteCard({ c, onChanged }: { c: CaseDetail; onChanged: () => void }) {
  const [open, setOpen] = useState(false)
  const { busy, run } = useAction()
  const navigate = useNavigate()
  if (c.is_synthetic || !atLeast(c, 'editor')) return null
  const owner = atLeast(c, 'owner')
  const closed = c.status === 'closed'

  const setStatus = (status: 'closed' | 'active') =>
    run(async () => {
      try {
        await api.patch(`/cases/${c.id}`, { status })
        toast.success(status === 'closed' ? 'Case closed' : 'Case reopened')
        onChanged()
      } catch (e) {
        toast.error(errorMessage(e))
      }
    })

  return (
    <Card className="flex flex-wrap items-center justify-between gap-4 p-4">
      <div className="min-w-0 max-w-2xl">
        <h2 className="text-sm font-semibold text-ink">{closed ? 'This case is closed' : 'Finished with this case?'}</h2>
        <p className="mt-1 text-[13px] leading-relaxed text-muted">
          {closed ? 'Everything stays available to read.' : 'Close the case when the investigation is complete. You can reopen it at any time.'}{' '}
          {owner
            ? closed
              ? 'You can also delete it, with a code sent to your email.'
              : 'A case must be closed before it can be deleted.'
            : 'Only the owner of the case can delete it.'}
        </p>
      </div>
      <div className="flex gap-2">
        <Button size="sm" variant="secondary" disabled={busy} onClick={() => void setStatus(closed ? 'active' : 'closed')}>
          {busy && <Spinner />} {closed ? 'Reopen case' : 'Close case'}
        </Button>
        {closed && owner && (
          <Button size="sm" variant="danger" onClick={() => setOpen(true)}>
            <Trash2 /> Delete case
          </Button>
        )}
      </div>
      <DeleteCaseDialog c={c} mode="delete" open={open} onOpenChange={setOpen} onDone={() => void navigate('/cases/deleted')} />
    </Card>
  )
}
