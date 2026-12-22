import { ArrowLeft, ArrowRight, Info, KeyRound, Mail, ShieldCheck, UserRoundPlus } from 'lucide-react'
import { useEffect, useRef, useState, type ChangeEvent, type FormEvent, type ReactNode } from 'react'
import { useNavigate } from 'react-router'
import { toast } from 'sonner'
import { Wordmark } from '@/components/brand/KathanMark'
import { Spinner } from '@/components/common'
import { Button } from '@/components/ui/button'
import { emptyPosting } from '@/types/api'
import { PostingFields } from './PostingFields'
import { PasswordInput } from '@/components/ui/password-input'
import { Field, Input } from '@/components/ui/primitives'
import { useAuth } from '@/features/auth/AuthContext'
import { errorMessage } from '@/lib/api'
import type { OtpChallenge } from '@/types/api'

/** signin = password; code = sign in with an emailed code; reset = forgotten password; signup = new account. */
type Mode = 'signin' | 'code' | 'reset' | 'signup'

const MIN_PASSWORD = 10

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

function LinkButton({ onClick, children }: { onClick: () => void; children: ReactNode }) {
  return (
    <button type="button" onClick={onClick} className="rounded font-medium text-brand hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-ring">
      {children}
    </button>
  )
}

/** A short check shown under "new password" fields; the server applies the full rules. */
function passwordHint(password: string, confirm: string): string | null {
  if (password && password.length < MIN_PASSWORD) return `At least ${MIN_PASSWORD} characters (${password.length} so far).`
  if (confirm && confirm !== password) return 'The two passwords do not match.'
  return null
}

function IdentifierInput({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  return (
    <span className="relative block">
      <Mail className="pointer-events-none absolute left-4 top-1/2 size-5 -translate-y-1/2 text-muted" strokeWidth={1.75} />
      <Input className="h-12 pl-12 text-[15px]" autoComplete="username" value={value} onChange={(e) => onChange(e.target.value)} placeholder="e.g. investigator@agency.gov.in" required minLength={3} maxLength={255} />
    </span>
  )
}

/** Investigator sign-in with a password. An emailed code confirms new accounts, resets passwords, and is a fallback. */
export function AuthPanel({ onDone }: { onDone: () => void }) {
  const { requestSignupCode, requestLoginCode, verifyCode, loginWithPassword, requestResetCode, resetPassword } = useAuth()
  const navigate = useNavigate()
  const [mode, setMode] = useState<Mode>('signin')
  const [identifier, setIdentifier] = useState('')
  const [password, setPassword] = useState('')
  const [posting, setPosting] = useState(emptyPosting)
  const [details, setDetails] = useState({ investigator_id: '', full_name: '', email: '' })
  const [newPassword, setNewPassword] = useState({ password: '', confirm: '' })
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
      const ch =
        mode === 'signup'
          ? await requestSignupCode({ ...details, posting, password: newPassword.password })
          : mode === 'reset'
            ? await requestResetCode(identifier)
            : await requestLoginCode(identifier)
      setChallenge(ch)
      setCode('')
      setResendAt(Date.now() + ch.resend_after_seconds * 1000)
      setNow(Date.now())
      window.setTimeout(() => codeRef.current?.focus(), 50)
    })

  const signInWithPassword = (e: FormEvent) => {
    e.preventDefault()
    void run(async () => {
      await loginWithPassword(identifier, password)
      toast.success('You are signed in.')
      onDone()
    })
  }

  const verify = () =>
    run(async () => {
      if (!challenge) return
      if (challenge.purpose === 'pw_reset') {
        await resetPassword(challenge.challenge_id, code, newPassword.password)
        toast.success('Password changed. You are signed in.')
        onDone()
        return
      }
      const user = await verifyCode(challenge.challenge_id, code)
      if (challenge.purpose === 'signup') {
        toast.success('Account created. Next time, sign in with your password.')
      } else if (!user.has_password) {
        toast.success('You are signed in.', {
          description: 'Set a password so you can sign in without an email code next time.',
          action: { label: 'Set password', onClick: () => navigate('/settings') },
          duration: 12_000,
        })
      } else {
        toast.success('You are signed in.')
      }
      onDone()
    })

  const onSubmitDetails = (e: FormEvent) => {
    e.preventDefault()
    if (mode === 'signup' && passwordHint(newPassword.password, newPassword.confirm)) {
      setError(passwordHint(newPassword.password, newPassword.confirm))
      return
    }
    void sendCode()
  }

  const onSubmitCode = (e: FormEvent) => {
    e.preventDefault()
    if (challenge?.purpose === 'pw_reset') {
      const problem = passwordHint(newPassword.password, newPassword.confirm) ?? (newPassword.password ? null : 'Enter a new password.')
      if (problem) {
        setError(problem)
        return
      }
    }
    void verify()
  }

  const switchMode = (m: Mode) => {
    setMode(m)
    setChallenge(null)
    setError(null)
    setPassword('')
    setNewPassword({ password: '', confirm: '' })
  }

  const wait = Math.max(0, Math.ceil((resendAt - now) / 1000))
  const set = (k: keyof typeof details) => (e: ChangeEvent<HTMLInputElement>) => setDetails((d) => ({ ...d, [k]: e.target.value }))
  const setNew = (k: keyof typeof newPassword) => (e: ChangeEvent<HTMLInputElement>) => {
    setNewPassword((p) => ({ ...p, [k]: e.target.value }))
    setError(null)
  }
  const hint = passwordHint(newPassword.password, newPassword.confirm)
  const errorBox = error && (
    <p role="alert" className="rounded-md bg-danger-soft px-3.5 py-2.5 text-[13.5px] leading-relaxed text-danger">
      {error}
    </p>
  )
  const newPasswordFields = (
    <>
      <Field label={mode === 'reset' ? 'New password' : 'Password'}>
        <PasswordInput className="h-11" autoComplete="new-password" value={newPassword.password} onChange={setNew('password')} required minLength={MIN_PASSWORD} maxLength={128} />
      </Field>
      <Field label="Confirm password">
        <PasswordInput className="h-11" autoComplete="new-password" value={newPassword.confirm} onChange={setNew('confirm')} required maxLength={128} aria-invalid={!!newPassword.confirm && newPassword.confirm !== newPassword.password} />
      </Field>
      <p className={hint ? 'text-xs text-warn' : 'text-xs text-muted'}>{hint ?? `At least ${MIN_PASSWORD} characters. Do not use your name, email or Investigator ID.`}</p>
    </>
  )

  let body: ReactNode
  if (challenge) {
    const isReset = challenge.purpose === 'pw_reset'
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
        <Heading title={isReset ? 'Choose a new password' : 'Enter verification code'}>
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
          {isReset && newPasswordFields}
          {errorBox}
          <Button type="submit" size="xl" className="w-full" disabled={busy || code.length !== 6}>
            {busy && <Spinner />} {challenge.purpose === 'signup' ? 'Verify and create account' : isReset ? 'Save new password and sign in' : 'Verify and sign in'}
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
        <Heading title="Create New Account">Choose a password, then confirm your email once with a one-time code. After that you sign in with your password.</Heading>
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
          <PostingFields value={posting} change={setPosting} />
          {newPasswordFields}
          {errorBox}
          <Button type="submit" size="xl" className="w-full" disabled={busy}>
            {busy ? <Spinner /> : null} Send Verification Code {!busy && <ArrowRight />}
          </Button>
        </form>
      </>
    )
  } else if (mode === 'reset' || mode === 'code') {
    const reset = mode === 'reset'
    body = (
      <>
        <BackButton onClick={() => switchMode('signin')}>Back to sign in</BackButton>
        <Heading title={reset ? 'Forgot password' : 'Sign in with an email code'}>
          {reset
            ? 'Enter your email or Investigator ID. We will email you a code to choose a new password.'
            : 'For accounts without a password yet, or if you prefer a one-time code.'}
        </Heading>
        <form onSubmit={onSubmitDetails} className="mt-6 space-y-5">
          <Field label="Email / Investigator ID">
            <IdentifierInput value={identifier} onChange={setIdentifier} />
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
        <Heading title="Investigator Sign In">Sign in with your email or Investigator ID and your password.</Heading>
        <form onSubmit={signInWithPassword} className="mt-6 space-y-4">
          <Field label="Email / Investigator ID">
            <IdentifierInput value={identifier} onChange={setIdentifier} />
          </Field>
          <div className="flex flex-col gap-1.5">
            <span className="flex items-baseline justify-between text-[13px] font-medium text-ink-2">
              <label htmlFor="signin-password">Password</label>
              <span className="text-[12.5px]">
                <LinkButton onClick={() => switchMode('reset')}>Forgot password?</LinkButton>
              </span>
            </span>
            <PasswordInput id="signin-password" className="h-12 text-[15px]" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required maxLength={128} />
          </div>
          {errorBox}
          <Button type="submit" size="xl" className="w-full" disabled={busy}>
            {busy ? <Spinner /> : <KeyRound />} Sign In
          </Button>
        </form>
        <p className="mt-4 text-center text-[13.5px] text-muted">
          No password yet? <LinkButton onClick={() => switchMode('code')}>Sign in with an email code instead</LinkButton>
        </p>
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
