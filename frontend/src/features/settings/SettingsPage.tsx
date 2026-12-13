import { Bot, Cpu, KeyRound, Mail, Mic, ShieldCheck, UserRound } from 'lucide-react'
import { ErrorState, KeyValue, LoadingBlock, PageHeader } from '@/components/common'
import { Badge, Card, CardHeader } from '@/components/ui/primitives'
import { useAuth } from '@/features/auth/AuthContext'
import { useApi } from '@/hooks/useApi'
import { api } from '@/lib/api'
import { formatDateTime } from '@/lib/format'
import type { CorrelationParams, SystemConfig } from '@/types/api'

function ServiceState({ ok, label }: { ok: boolean; label: string }) {
  return <Badge className={ok ? 'bg-ok-soft text-ok' : 'bg-subtle text-muted'}>{label}</Badge>
}

export function SettingsPage() {
  const { user } = useAuth()
  const config = useApi(() => api.get<SystemConfig>('/system/config').then((r) => r.data))
  const defaults = useApi(() => api.get<CorrelationParams>('/analysis/defaults').then((r) => r.data))
  const c = config.data
  return (
    <>
      <PageHeader title="Settings" description="Your investigator profile and the services this KATHAN instance is using. API keys are configured on the server (.env) and never shown here." />
      <div className="grid gap-6 xl:grid-cols-2">
        <Card>
          <CardHeader title={<span className="flex items-center gap-2"><UserRound className="size-4" /> Investigator profile</span>} />
          <div className="p-4">
            {user && (
              <KeyValue
                items={[
                  ['Name', user.full_name],
                  ['Email', user.email],
                  ['Role', user.role],
                  ['Investigator ID', user.badge_id ?? '—'],
                  ['Unit', user.department ?? '—'],
                  ['Sign-in method', 'One-time code by email'],
                  ['Last sign-in', formatDateTime(user.last_login_at, 'Asia/Kolkata')],
                ]}
              />
            )}
          </div>
        </Card>

        <Card>
          <CardHeader title={<span className="flex items-center gap-2"><KeyRound className="size-4" /> AI and processing services</span>} />
          <div className="space-y-4 p-4">
            {config.error && <ErrorState message={config.error} />}
            {!c && !config.error && <LoadingBlock rows={3} />}
            {c && (
              <>
                <div className="flex items-start gap-3">
                  <Bot className="mt-0.5 size-4 text-ai" />
                  <div className="flex-1 text-[13px]">
                    <div className="flex items-center justify-between">
                      <p className="font-medium text-ink">Claim extraction (LLM)</p>
                      <ServiceState ok={c.llm.configured} label={c.llm.configured ? `${c.llm.provider} · ${c.llm.model}` : 'Not configured'} />
                    </div>
                    <p className="mt-0.5 text-muted">
                      {c.llm.configured
                        ? 'Statements are split into claims by the configured model. Output is validated against a strict schema.'
                        : `Using the ${c.llm.fallback}. Set LLM_PROVIDER and OPENAI_API_KEY or GEMINI_API_KEY in .env to enable AI extraction.`}
                    </p>
                  </div>
                </div>
                <div className="flex items-start gap-3">
                  <Mic className="mt-0.5 size-4 text-muted" />
                  <div className="flex-1 text-[13px]">
                    <div className="flex items-center justify-between">
                      <p className="font-medium text-ink">Speech-to-text (audio/video)</p>
                      <ServiceState ok={c.speech_to_text.configured} label={c.speech_to_text.configured ? `${c.speech_to_text.provider} · ${c.speech_to_text.model}` : 'Not configured'} />
                    </div>
                    <p className="mt-0.5 text-muted">
                      {c.speech_to_text.configured ? 'Hindi and English recordings are transcribed with segment timestamps.' : 'Recordings are preserved; transcripts are entered manually. Set STT_PROVIDER=openai to enable.'}
                    </p>
                  </div>
                </div>
                <div className="flex items-start gap-3">
                  <Mail className="mt-0.5 size-4 text-muted" />
                  <div className="flex-1 text-[13px]">
                    <div className="flex items-center justify-between">
                      <p className="font-medium text-ink">Email sign-in codes</p>
                      <ServiceState ok={c.email_otp.configured} label={c.email_otp.configured ? `Sending from ${c.email_otp.sender}` : 'Not configured'} />
                    </div>
                    <p className="mt-0.5 text-muted">
                      {c.email_otp.configured
                        ? 'Sign-up and sign-in codes are emailed to investigators.'
                        : 'Development mode: codes are written to the backend log, not emailed. Set SMTP_HOST, SMTP_USERNAME and SMTP_PASSWORD in .env.'}
                    </p>
                    <p className="mt-1 text-muted">
                      {c.email_otp.signup_restricted
                        ? `New accounts are limited to ${c.email_otp.allowed_domains.map((d) => `@${d}`).join(', ') || 'individually approved email addresses'}.`
                        : 'Anyone with an email address can create an account. Set ALLOWED_EMAIL_DOMAINS in .env to limit this.'}
                    </p>
                  </div>
                </div>
                <div className="flex items-start gap-3">
                  <Cpu className="mt-0.5 size-4 text-muted" />
                  <div className="flex-1 text-[13px]">
                    <div className="flex items-center justify-between">
                      <p className="font-medium text-ink">Correlation engine</p>
                      <ServiceState ok label={c.correlation_engine} />
                    </div>
                    <p className="mt-0.5 text-muted">Deterministic rules — no AI decides whether a record matches a claim.</p>
                    {defaults.data && (
                      <p className="mt-1 text-xs text-faint">
                        Default tolerances: exact ±{defaults.data.exact_tolerance_minutes} min · approximate ±{defaults.data.approximate_tolerance_minutes} min · open window {defaults.data.open_window_hours} h · radius {defaults.data.location_radius_m} m
                      </p>
                    )}
                  </div>
                </div>
                <p className="border-t border-line pt-3 text-xs text-muted">Upload limit {c.max_upload_mb} MB · environment {c.environment}</p>
              </>
            )}
          </div>
        </Card>

        <Card className="xl:col-span-2">
          <CardHeader title={<span className="flex items-center gap-2"><ShieldCheck className="size-4" /> Responsible-use principles</span>} />
          <ul className="grid gap-x-8 gap-y-2 p-4 text-[13px] text-ink-2 md:grid-cols-2">
            <li>• KATHAN is an investigation-support tool, not an automated judge.</li>
            <li>• It never declares anyone guilty or innocent, or a statement false.</li>
            <li>• A device’s location does not prove its owner was carrying it.</li>
            <li>• A call record does not prove who personally made the call.</li>
            <li>• Potential contradictions are leads for review, not proven facts.</li>
            <li>• Original evidence files are preserved and referenced, never overwritten.</li>
            <li>• Verified records, AI interpretations and synthetic data are always labelled.</li>
            <li>• Human review and professional forensic examination remain essential.</li>
          </ul>
        </Card>
      </div>
    </>
  )
}
