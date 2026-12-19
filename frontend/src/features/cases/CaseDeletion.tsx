import { Trash2, TriangleAlert } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { toast } from 'sonner'
import { CaseStatusBadge, KeyValue, Spinner } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogFooter } from '@/components/ui/dialog'
import { Field, Input, Textarea } from '@/components/ui/primitives'
import { useAction } from '@/hooks/useApi'
import { api, errorMessage } from '@/lib/api'
import type { CaseDetail, DeletionVerified } from '@/types/api'
import { PasswordConfirmForm } from './PasswordConfirmDialog'

/**
 * Permanent deletion in two separate screens: the account password first, then the final confirmation.
 * `mistake` is for a case that should never have existed: it needs a reason, but no waiting period.
 * The server checks every rule at both steps; the password alone deletes nothing.
 */
export function DeleteCaseDialog({ c, mistake = false, open, onOpenChange, onDone }: { c: CaseDetail; mistake?: boolean; open: boolean; onOpenChange: (o: boolean) => void; onDone: () => void }) {
  const [verified, setVerified] = useState<DeletionVerified | null>(null)
  const [note, setNote] = useState('')
  const change = (o: boolean) => {
    if (!o) {
      setVerified(null) // closing always starts again from the password
      setNote('')
    }
    onOpenChange(o)
  }
  return (
    <Dialog open={open} onOpenChange={change}>
      <DialogContent
        title={verified ? 'Final confirmation' : 'Confirm that it is you'}
        description={verified ? 'Step 2 of 2. Nothing has been deleted yet.' : 'Step 1 of 2. This step does not delete anything.'}
      >
        {open && !verified && (
          <PasswordConfirmForm
            confirmLabel="Verify and continue"
            ready={!mistake || note.trim().length >= 5}
            onCancel={() => change(false)}
            onConfirm={async (password) => setVerified((await api.post<DeletionVerified>(`/cases/${c.id}/deletion/verify`, { password, mistake_note: mistake ? note : '' })).data)}
          >
            <p className="text-[13.5px] leading-relaxed text-ink-2">
              You are asking to permanently delete <b className="font-semibold text-ink">{c.title}</b> (<span className="font-mono text-[13px]">{c.case_number}</span>). Enter your password to continue to the final confirmation.
            </p>
            {mistake && (
              <Field label="Why is this case not needed?" hint="Kept in the audit log.">
                <Textarea rows={2} required minLength={5} maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} placeholder="e.g. Created only to try out KATHAN" />
              </Field>
            )}
          </PasswordConfirmForm>
        )}
        {open && verified && <FinalConfirmation c={c} v={verified} onCancel={() => change(false)} onRestart={() => setVerified(null)} onDone={onDone} />}
      </DialogContent>
    </Dialog>
  )
}

function FinalConfirmation({ c, v, onCancel, onRestart, onDone }: { c: CaseDetail; v: DeletionVerified; onCancel: () => void; onRestart: () => void; onDone: () => void }) {
  const [typed, setTyped] = useState('')
  const [sure, setSure] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const { busy, run } = useAction()
  const matches = typed.trim().toUpperCase() === v.case_number.toUpperCase()

  const submit = (e: FormEvent) => {
    e.preventDefault()
    void run(async () => {
      setError(null)
      try {
        const body = { verification_token: v.verification_token, case_number: typed, confirm: sure }
        const { message } = (await api.post<{ message: string }>(`/cases/${c.id}/deletion/confirm`, body)).data
        toast.success(message)
        onDone()
      } catch (err) {
        setError(errorMessage(err))
      }
    })
  }

  return (
    <form onSubmit={submit} className="space-y-4">
      <div className="flex gap-3 rounded-md bg-danger-soft px-3.5 py-3 text-[13.5px] font-medium leading-relaxed text-danger">
        <TriangleAlert className="mt-0.5 size-4 shrink-0" />
        <p>{v.warning}</p>
      </div>
      <KeyValue
        items={[
          ['Case name', v.title],
          ['Case ID', <span key="id" className="font-mono">{v.case_number}</span>],
          ['Current status', <CaseStatusBadge key="st" status={v.status} />],
          ['Statements', v.statements],
          ['Evidence records', v.evidence_items],
        ]}
      />
      <div>
        <p className="text-[13px] font-medium text-ink">Data that will be deleted</p>
        <ul className="mt-2 grid gap-x-6 gap-y-1 text-[13px] text-ink-2 sm:grid-cols-2">
          {v.affected.map((a) => (
            <li key={a.label} className="flex justify-between gap-3 border-b border-line py-1">
              {a.label}
              <span className="tabular text-muted">{a.count ?? 'Included'}</span>
            </li>
          ))}
        </ul>
        <p className="mt-2 text-xs text-muted">The audit log is kept, including the record of this deletion.</p>
      </div>
      <Field label={`Type ${v.case_number} to confirm`}>
        <Input className="font-mono" value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" spellCheck={false} />
      </Field>
      <label className="flex items-start gap-2 text-[13px] leading-relaxed text-ink-2">
        <input type="checkbox" required className="mt-0.5 accent-danger" checked={sure} onChange={(e) => setSure(e.target.checked)} />
        <span>I am authorised to delete this case, and I understand that it cannot be recovered.</span>
      </label>
      {error && (
        <p role="alert" className="rounded-md bg-danger-soft px-3.5 py-2.5 text-[13px] leading-relaxed text-danger">
          {error}{' '}
          <button type="button" className="font-medium underline" onClick={onRestart}>
            Enter password again
          </button>
        </p>
      )}
      <DialogFooter>
        <Button type="button" variant="secondary" onClick={onCancel}>
          Cancel, keep the case
        </Button>
        <Button type="submit" variant="danger" disabled={busy || !sure || !matches}>
          {busy ? <Spinner /> : <Trash2 />} Permanently delete
        </Button>
      </DialogFooter>
    </form>
  )
}
