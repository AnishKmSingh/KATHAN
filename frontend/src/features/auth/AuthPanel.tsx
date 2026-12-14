import { ArrowLeft, ArrowRight, Info, Mail, ShieldCheck, UserRoundPlus } from 'lucide-react'
import { useEffect, useRef, useState, type ChangeEvent, type FormEvent, type ReactNode } from 'react'
import { Wordmark } from '@/components/brand/KathanMark'
import { Spinner } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Field, Input } from '@/components/ui/primitives'
import { toast } from 'sonner'
import { useAuth } from '@/features/auth/AuthContext'
import { errorMessage } from '@/lib/api'
import type { OtpChallenge } from '@/types/api'

type Mode = 'signin' | 'signup'

function Heading({ title, children }: { title: string; children: ReactNode }) {
  return (
    <>
      <h2 className="text-[23px] font-semibold tracking-[-0.02em] text-ink">{title}</h2>
      <p className="mt-2 text-[14.5px] leading-relaxed text-muted">{children}</p>
    </>
  )
}

function BackButton({ onClick, children }: { onClick: () => void; children: ReactNode }) {
  return (
    <button type="button" onClick={onClick} className="mb-5 inline-flex items-center gap-1.5 rounded text-[13px] font-medium text-muted transition-colors hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-ring">
      <ArrowLeft className="size-4" /> {children}
    </button>
  )
}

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

  const verify = () =>
    run(async () => {
      if (!challenge) return
      await verifyCode(challenge.challenge_id, code)
      toast.success('OTP verified. You are signed in.')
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
  const errorBox = error && (
    <p role="alert" className="rounded-md bg-danger-soft px-3.5 py-2.5 text-[13.5px] leading-relaxed text-danger">
      {error}
    </p>
  )

  let body: ReactNode
  if (challenge) {
    body = (
      <>
        <BackButton
          onClick={() => {
            setChallenge(null)
            setError(null)
          }}
        >
          Change details
        </BackButton>
        <Heading title="Enter verification code">
          {challenge.delivery === 'email' ? (
            <>
              We sent a 6-digit code to <span className="font-medium text-ink">{challenge.email_masked}</span>. It expires in 5 minutes.
            </>
          ) : (
            <>
              Enter the 6-digit code for <span className="font-medium text-ink">{challenge.email_masked}</span>.
            </>
          )}
        </Heading>
        {challenge.delivery === 'console' && (
          <div className="mt-4 flex gap-2.5 rounded-md bg-warn-soft px-3.5 py-3 text-[13px] leading-relaxed text-warn">
            <Info className="mt-0.5 size-4 shrink-0" />
            <span>
              Development mode: email is not configured on this server, so <strong>no email was sent</strong>. The code was written to the backend log — run{' '}
              <code className="font-mono">docker compose logs backend</code>.
            </span>
          </div>
        )}
        <form onSubmit={onSubmitCode} className="mt-6 space-y-4">
          <Field label="Verification code">
            <Input
              ref={codeRef}
              value={code}
              onChange={(e) => {
                // Only typing: the code is checked when the button is pressed.
                setCode(e.target.value.replace(/\D/g, '').slice(0, 6))
                setError(null)
              }}
              aria-invalid={!!error}
              inputMode="numeric"
              autoComplete="one-time-code"
              placeholder="000000"
              className="h-14 pl-[calc(0.75rem+0.4em)] text-center font-mono text-2xl tracking-[0.4em]"
            />
          </Field>
          {errorBox}
          <Button type="submit" size="xl" className="w-full" disabled={busy || code.length !== 6}>
            {busy && <Spinner />} {challenge.purpose === 'signup' ? 'Verify and create account' : 'Verify and sign in'}
          </Button>
        </form>
        <p className="mt-5 text-center text-[13.5px] text-muted">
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
    )
  } else if (mode === 'signup') {
    body = (
      <>
        <BackButton onClick={() => switchMode('signin')}>Back to sign in</BackButton>
        <Heading title="Create New Account">Your email receives a one-time code to confirm the account.</Heading>
        <form onSubmit={onSubmitDetails} className="mt-6 space-y-4">
          <Field label="Investigator ID" hint="Letters, numbers, “-” or “/”. Must be unique.">
            <Input className="h-11" value={details.investigator_id} onChange={set('investigator_id')} placeholder="e.g. DIU-2041" required minLength={3} maxLength={30} pattern="\s*[A-Za-z0-9][A-Za-z0-9\-\/]*\s*" />
          </Field>
          <Field label="Full name">
            <Input className="h-11" autoComplete="name" value={details.full_name} onChange={set('full_name')} placeholder="e.g. Asha Rao" required minLength={2} maxLength={200} />
          </Field>
          <Field label="Email">
            <Input className="h-11" type="email" autoComplete="email" value={details.email} onChange={set('email')} placeholder="e.g. investigator@agency.gov.in" required maxLength={255} />
          </Field>
          {errorBox}
          <Button type="submit" size="xl" className="w-full" disabled={busy}>
            {busy ? <Spinner /> : null} Send Verification Code {!busy && <ArrowRight />}
          </Button>
        </form>
      </>
    )
  } else {
    body = (
      <>
        <Heading title="Investigator Sign In">Enter your official email to receive a one-time verification code.</Heading>
        <form onSubmit={onSubmitDetails} className="mt-6 space-y-5">
          <Field label="Email / Investigator ID">
            <span className="relative block">
              <Mail className="pointer-events-none absolute left-4 top-1/2 size-5 -translate-y-1/2 text-muted" strokeWidth={1.75} />
              <Input className="h-12 pl-12 text-[15px]" autoComplete="username" value={identifier} onChange={(e) => setIdentifier(e.target.value)} placeholder="e.g. investigator@agency.gov.in" required minLength={3} maxLength={255} />
            </span>
          </Field>
          {errorBox}
          <Button type="submit" size="xl" className="w-full" disabled={busy}>
            {busy ? <Spinner /> : null} Send Verification Code {!busy && <ArrowRight />}
          </Button>
        </form>
        <div className="my-5 flex items-center gap-4 text-[13px] text-muted">
          <div className="h-px flex-1 bg-line-strong" /> or <div className="h-px flex-1 bg-line-strong" />
        </div>
        <Button type="button" variant="subtle" size="xl" className="w-full" onClick={() => switchMode('signup')}>
          <UserRoundPlus /> Create New Account
        </Button>
      </>
    )
  }

  return (
    <div>
      <Wordmark size="lg" className="mb-7" />
      {body}
      <p className="mt-7 flex items-start justify-center gap-2 text-[12.5px] leading-relaxed text-ink-2">
        <ShieldCheck className="mt-0.5 size-4 shrink-0" strokeWidth={1.75} /> Secure access for authorised investigation personnel only.
      </p>
    </div>
  )
}
