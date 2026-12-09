import { ArrowRight, FileSearch, GitCompareArrows, ShieldCheck } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Navigate, useLocation, useNavigate } from 'react-router'
import { Spinner } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Field, Input } from '@/components/ui/primitives'
import { useAuth } from '@/features/auth/AuthContext'
import { Logo } from '@/layouts/AppShell'
import { errorMessage } from '@/lib/api'

export function LoginPage() {
  const { user, login, demoLogin } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState<'password' | 'demo' | null>(null)
  const next = (location.state as { from?: string } | null)?.from ?? '/'

  if (user) return <Navigate to={next} replace />

  const go = async (mode: 'password' | 'demo', fn: () => Promise<void>) => {
    setBusy(mode)
    setError(null)
    try {
      await fn()
      navigate(next, { replace: true })
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(null)
    }
  }

  const submit = (e: FormEvent) => {
    e.preventDefault()
    void go('password', () => login(email, password))
  }

  return (
    <div className="grid min-h-full lg:grid-cols-[1.1fr_1fr]">
      <section className="relative hidden flex-col justify-between overflow-hidden border-r border-line bg-surface p-12 lg:flex">
        <Logo />
        <div className="max-w-lg">
          <p className="text-sm font-medium text-brand">Claim-centric evidence correlation</p>
          <h1 className="mt-3 text-[34px] font-semibold leading-[1.15] tracking-tight text-ink">
            From statement to verifiable evidence.
          </h1>
          <p className="mt-4 text-[15px] leading-relaxed text-muted">
            KATHAN splits statements into individual claims, compares each claim with digital records, and shows exactly why a
            record may support or conflict with it — with every finding traceable to its source and left for human review.
          </p>
          <div className="mt-10 space-y-4">
            {[
              { icon: FileSearch, title: 'Structured claims', text: 'Every claim keeps its original wording and position in the statement.' },
              { icon: GitCompareArrows, title: 'Explainable correlation', text: 'Deterministic rules compare times, devices, numbers and places.' },
              { icon: ShieldCheck, title: 'Human review', text: 'Findings are leads, never verdicts. Every decision is audited.' },
            ].map(({ icon: Icon, title, text }) => (
              <div key={title} className="flex gap-3">
                <div className="mt-0.5 rounded-md bg-brand-soft p-2 text-brand">
                  <Icon className="size-4" />
                </div>
                <div>
                  <p className="text-sm font-semibold text-ink">{title}</p>
                  <p className="text-[13px] text-muted">{text}</p>
                </div>
              </div>
            ))}
          </div>
        </div>
        <p className="text-xs text-faint">Hackathon prototype · Investigation-support tool, not an automated judge.</p>
      </section>

      <section className="flex items-center justify-center p-6">
        <div className="w-full max-w-sm">
          <div className="mb-8 lg:hidden">
            <Logo />
          </div>
          <h2 className="text-xl font-semibold tracking-tight text-ink">Sign in to your workspace</h2>
          <p className="mt-1 text-sm text-muted">Use the demonstration investigator account to explore the synthetic case.</p>

          <Button size="lg" className="mt-6 w-full" onClick={() => void go('demo', demoLogin)} disabled={busy !== null}>
            {busy === 'demo' ? <Spinner /> : <ShieldCheck />} Continue as demo investigator
            <ArrowRight className="ml-auto" />
          </Button>

          <div className="my-6 flex items-center gap-3 text-xs text-faint">
            <div className="h-px flex-1 bg-line" /> or sign in with email <div className="h-px flex-1 bg-line" />
          </div>

          <form onSubmit={submit} className="space-y-4">
            <Field label="Email">
              <Input type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} required />
            </Field>
            <Field label="Password">
              <Input type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
            </Field>
            {error && <p className="rounded-md bg-danger-soft px-3 py-2 text-[13px] text-danger">{error}</p>}
            <Button type="submit" variant="secondary" className="w-full" disabled={busy !== null}>
              {busy === 'password' && <Spinner />} Sign in
            </Button>
          </form>
          <p className="mt-6 text-xs leading-relaxed text-faint">
            Demo sessions are for demonstration only. Production use requires an organisational identity provider.
          </p>
        </div>
      </section>
    </div>
  )
}
