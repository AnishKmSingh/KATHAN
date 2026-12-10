import { ArrowLeft, ArrowRight, Info, MailCheck } from 'lucide-react'
import { useEffect, useRef, useState, type ChangeEvent, type FormEvent } from 'react'
import { Spinner } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Field, Input } from '@/components/ui/primitives'
import { useAuth } from '@/features/auth/AuthContext'
import { errorMessage } from '@/lib/api'
import { cn } from '@/lib/utils'
import type { OtpChallenge } from '@/types/api'

type Mode = 'signin' | 'signup'

/** Investigator sign-in / sign-up with a 6-digit code sent by email. No passwords. */
export function AuthPanel({ onDone }: { onDone: () => void }) {
  const { requestSignupCode, requestLoginCode, verifyCode } = useAuth()
  const [mode, setMode] = useState<Mode>('signin')
  const [identifier, setIdentifier] = useState('')
  const [details, setDetails] = useState({ investigator_id: '', full_name: '', email: '' })
  const [challenge, setChallenge] = useState<OtpChallenge | null>(null)
  const [code, setCode] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [resendAt, setResendAt] = useState(0)
  const [now, setNow] = useState(() => Date.now())
  const codeRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    if (!challenge) return
    const t = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(t)
  }, [challenge])

  const run = async (fn: () => Promise<void>) => {
    setBusy(true)
    setError(null)
    try {
      await fn()
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  const sendCode = () =>
    run(async () => {
      const ch = mode === 'signup' ? await requestSignupCode(details) : await requestLoginCode(identifier)
      setChallenge(ch)
      setCode('')
      setResendAt(Date.now() + ch.resend_after_seconds * 1000)
      setNow(Date.now())
      window.setTimeout(() => codeRef.current?.focus(), 50)
    })

  const verify = (value = code) =>
    run(async () => {
      if (!challenge) return
      await verifyCode(challenge.challenge_id, value)
      onDone()
    })

  const onSubmitDetails = (e: FormEvent) => {
    e.preventDefault()
    void sendCode()
  }

  const onSubmitCode = (e: FormEvent) => {
    e.preventDefault()
    void verify()
  }

  const switchMode = (m: Mode) => {
    setMode(m)
    setChallenge(null)
    setError(null)
  }

  const wait = Math.max(0, Math.ceil((resendAt - now) / 1000))
  const set = (k: keyof typeof details) => (e: ChangeEvent<HTMLInputElement>) => setDetails((d) => ({ ...d, [k]: e.target.value }))
  const errorBox = error && <p className="rounded-md bg-danger-soft px-3 py-2 text-[13px] text-danger">{error}</p>

  if (challenge) {
    return (
      <div>
        <button type="button" onClick={() => setChallenge(null)} className="mb-6 inline-flex items-center gap-1.5 text-[13px] text-muted hover:text-ink">
          <ArrowLeft className="size-3.5" /> Back
        </button>
        <div className="mb-4 inline-flex rounded-lg bg-brand-soft p-2.5 text-brand">
          <MailCheck className="size-5" />
        </div>
        <h2 className="text-xl font-semibold tracking-tight text-ink">Check your email</h2>
        <p className="mt-1 text-sm text-muted">
          {challenge.delivery === 'email' ? (
            <>
              We sent a 6-digit code to <span className="font-medium text-ink">{challenge.email_masked}</span>. It expires in a few minutes.
            </>
          ) : (
            <>Enter the 6-digit code for <span className="font-medium text-ink">{challenge.email_masked}</span>.</>
          )}
        </p>
        {challenge.delivery === 'console' && (
          <div className="mt-4 flex gap-2 rounded-md bg-warn-soft px-3 py-2.5 text-[12.5px] leading-relaxed text-warn">
            <Info className="mt-0.5 size-4 shrink-0" />
            <span>
              Development mode: email is not configured on this server, so <strong>no email was sent</strong>. The code was written to the
              backend log — run <code className="font-mono">docker compose logs backend</code>.
            </span>
          </div>
        )}

        <form onSubmit={onSubmitCode} className="mt-6 space-y-4">
          <Field label="Verification code">
            <Input
              ref={codeRef}
              value={code}
              onChange={(e) => {
                const v = e.target.value.replace(/\D/g, '').slice(0, 6)
                setCode(v)
                if (v.length === 6 && !busy) void verify(v)
              }}
              inputMode="numeric"
              autoComplete="one-time-code"
              placeholder="••••••"
              aria-label="6-digit verification code"
              className="h-12 text-center font-mono text-xl tracking-[0.5em]"
            />
          </Field>
          {errorBox}
          <Button type="submit" size="lg" className="w-full" disabled={busy || code.length !== 6}>
            {busy ? <Spinner /> : null} {challenge.purpose === 'signup' ? 'Verify and create account' : 'Verify and sign in'}
          </Button>
        </form>
        <p className="mt-4 text-center text-[13px] text-muted">
          Didn’t get it?{' '}
          {wait > 0 ? (
            <span className="tabular">Resend in {wait}s</span>
          ) : (
            <button type="button" onClick={() => void sendCode()} disabled={busy} className="font-medium text-brand hover:underline">
              Resend code
            </button>
          )}
        </p>
      </div>
    )
  }

  return (
    <div>
      <div className="mb-7 grid grid-cols-2 rounded-lg bg-subtle p-1 text-[13px] font-medium" role="tablist">
        {(
          [
            ['signin', 'Sign in'],
            ['signup', 'Create account'],
          ] as const
        ).map(([m, label]) => (
          <button
            key={m}
            type="button"
            role="tab"
            aria-selected={mode === m}
            onClick={() => switchMode(m)}
            className={cn('rounded-md py-1.5 transition-colors', mode === m ? 'bg-surface text-ink shadow-card' : 'text-muted hover:text-ink')}
          >
            {label}
          </button>
        ))}
      </div>

      {mode === 'signin' ? (
        <>
          <h2 className="text-xl font-semibold tracking-tight text-ink">Welcome back</h2>
          <p className="mt-1 text-sm text-muted">Enter your Investigator ID or email. We’ll email you a one-time code — no password needed.</p>
          <form onSubmit={onSubmitDetails} className="mt-6 space-y-4">
            <Field label="Investigator ID or email">
              <Input autoComplete="username" value={identifier} onChange={(e) => setIdentifier(e.target.value)} placeholder="e.g. DIU-2041" required />
            </Field>
            {errorBox}
            <Button type="submit" size="lg" className="w-full" disabled={busy}>
              {busy ? <Spinner /> : null} Email me a code <ArrowRight className="ml-auto" />
            </Button>
          </form>
        </>
      ) : (
        <>
          <h2 className="text-xl font-semibold tracking-tight text-ink">Create your investigator account</h2>
          <p className="mt-1 text-sm text-muted">We’ll email a one-time code to confirm it’s you.</p>
          <form onSubmit={onSubmitDetails} className="mt-6 space-y-4">
            <Field label="Investigator ID" hint="Letters, numbers, “-” or “/”.">
              <Input value={details.investigator_id} onChange={set('investigator_id')} placeholder="e.g. DIU-2041" required minLength={3} maxLength={30} pattern="\s*[A-Za-z0-9][A-Za-z0-9\-/]*\s*" />
            </Field>
            <Field label="Full name">
              <Input autoComplete="name" value={details.full_name} onChange={set('full_name')} placeholder="e.g. Asha Rao" required minLength={2} maxLength={200} />
            </Field>
            <Field label="Email">
              <Input type="email" autoComplete="email" value={details.email} onChange={set('email')} placeholder="name@department.gov.in" required maxLength={255} />
            </Field>
            {errorBox}
            <Button type="submit" size="lg" className="w-full" disabled={busy}>
              {busy ? <Spinner /> : null} Send verification code <ArrowRight className="ml-auto" />
            </Button>
          </form>
        </>
      )}

      <p className="mt-6 text-xs leading-relaxed text-faint">
        Codes expire after a few minutes and work once. Every sign-up and sign-in is recorded in the audit log.
      </p>
    </div>
  )
}
