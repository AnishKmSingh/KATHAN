import { ShieldCheck } from 'lucide-react'
import { useState, type FormEvent, type ReactNode } from 'react'
import { Spinner } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogFooter } from '@/components/ui/dialog'
import { PasswordInput } from '@/components/ui/password-input'
import { Field } from '@/components/ui/primitives'
import { useAction } from '@/hooks/useApi'
import { errorMessage } from '@/lib/api'

interface FormProps {
  children: ReactNode
  confirmLabel: string
  danger?: boolean
  /** Extra condition before the button works, for example a new Case ID that is filled in. */
  ready?: boolean
  /** Sends the password to the server, which checks it. Throws when it is refused. */
  onConfirm: (password: string) => Promise<void>
  onCancel: () => void
}

/** Asks for the account password. It is only kept in this form, and cleared after every attempt. */
export function PasswordConfirmForm({ children, confirmLabel, danger, ready = true, onConfirm, onCancel }: FormProps) {
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const { busy, run } = useAction()
  const submit = (e: FormEvent) => {
    e.preventDefault()
    void run(async () => {
      setError(null)
      try {
        await onConfirm(password)
      } catch (err) {
        setError(errorMessage(err))
      }
      setPassword('')
    })
  }
  return (
    <form onSubmit={submit} className="space-y-4">
      {children}
      <Field label="Your account password" hint="The password you sign in with. The check is recorded in the audit log, never the password.">
        <PasswordInput required maxLength={128} value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" />
      </Field>
      {error && (
        <p role="alert" className="rounded-md bg-danger-soft px-3.5 py-2.5 text-[13px] leading-relaxed text-danger">
          {error}
        </p>
      )}
      <DialogFooter>
        <Button type="button" variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
        <Button type="submit" variant={danger ? 'danger' : 'default'} disabled={busy || !password || !ready}>
          {busy ? <Spinner /> : <ShieldCheck />} {confirmLabel}
        </Button>
      </DialogFooter>
    </form>
  )
}

export function PasswordConfirmDialog({
  open, title, description, onOpenChange, ...form
}: Omit<FormProps, 'onCancel'> & { open: boolean; title: string; description?: string; onOpenChange: (open: boolean) => void }) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title={title} description={description}>
        {open && <PasswordConfirmForm {...form} onCancel={() => onOpenChange(false)} />}
      </DialogContent>
    </Dialog>
  )
}
