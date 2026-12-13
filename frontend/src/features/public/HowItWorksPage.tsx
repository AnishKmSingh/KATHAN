import { ArrowRight, AudioLines, Cctv, FileText, FolderOpen, MapPin, Phone, Quote, UserRound, Wifi, type LucideIcon } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link } from 'react-router'
import { Button } from '@/components/ui/button'
import { useAuth } from '@/features/auth/AuthContext'
import { cn } from '@/lib/utils'
import { PublicLayout } from './PublicLayout'

/* ---------- Small drawings, one per step. All use the synthetic demonstration case. ---------- */

function Panel({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cn('rounded-xl border border-line bg-surface shadow-card', className)}>{children}</div>
}

function CaseArt() {
  return (
    <div className="relative mx-auto max-w-[400px] pt-5">
      <div className="absolute left-0 top-0 h-10 w-36 rounded-t-xl bg-brand-strong" />
      <Panel className="relative rounded-tl-none p-5">
        <div className="flex items-center gap-3">
          <FolderOpen className="size-5 text-brand" />
          <div>
            <p className="text-[15px] font-semibold text-ink">The Midnight Contradiction</p>
            <p className="font-mono text-xs text-muted">CASE-2026-001</p>
          </div>
        </div>
        <ul className="mt-4 divide-y divide-line border-t border-line">
          {[
            ['Vikram', 'Complainant'],
            ['Arjun', 'Subject'],
          ].map(([name, role]) => (
            <li key={name} className="flex items-center gap-3 py-2.5 text-sm">
              <UserRound className="size-4 text-muted" />
              <span className="font-medium text-ink">{name}</span>
              <span className="ml-auto text-[13px] text-muted">{role}</span>
            </li>
          ))}
        </ul>
      </Panel>
    </div>
  )
}

const SOURCES: { icon: LucideIcon; label: string }[] = [
  { icon: FileText, label: 'Statement' },
  { icon: AudioLines, label: 'Recording' },
  { icon: Phone, label: 'Call records' },
  { icon: MapPin, label: 'GPS' },
  { icon: Wifi, label: 'Wi-Fi logs' },
  { icon: Cctv, label: 'CCTV' },
]

function SourcesArt() {
  return (
    <div className="mx-auto max-w-[400px]">
      <div className="grid grid-cols-3 gap-3">
        {SOURCES.map(({ icon: Icon, label }, i) => (
          <Panel key={label} className={cn('flex flex-col items-center gap-2 px-2 py-4', ['-rotate-2', 'rotate-1', 'rotate-2', 'rotate-1', '-rotate-1', '-rotate-2'][i])}>
            <Icon className="size-6 text-brand" strokeWidth={1.6} />
            <span className="text-[13px] font-medium text-ink">{label}</span>
          </Panel>
        ))}
      </div>
      <svg viewBox="0 0 400 44" className="mt-2 w-full" aria-hidden="true" fill="none" stroke="var(--color-line-strong)" strokeWidth="1.5">
        <path d="M66 0C66 30 200 14 200 44M200 0V44M334 0C334 30 200 14 200 44" />
      </svg>
      <div className="rounded-xl bg-brand-strong px-5 py-3.5 text-center text-sm font-medium text-white">One case, originals preserved</div>
    </div>
  )
}

function ClaimsArt() {
  return (
    <div className="mx-auto max-w-[420px]">
      <Panel className="p-5">
        <Quote className="size-5 text-brand" />
        <p className="mt-3 text-base leading-[1.9] text-ink-2">
          <mark className="rounded bg-brand-soft px-1 py-0.5 text-ink">I reached home at approximately 11:00 PM.</mark>{' '}
          <mark className="rounded bg-warn-soft px-1 py-0.5 text-ink">I switched off my phone at 11:15 PM.</mark>{' '}
          <mark className="rounded bg-ai-soft px-1 py-0.5 text-ink">I did not contact Vikram after reaching home.</mark>
        </p>
      </Panel>
      <ul className="ml-6 border-l-2 border-line-strong">
        {[
          ['Arrived home', 'approximately 11:00 PM', 'bg-brand'],
          ['Switched off phone', '11:15 PM', 'bg-warn'],
          ['Did not contact Vikram', 'after 11:00 PM', 'bg-ai'],
        ].map(([claim, when, dot]) => (
          <li key={claim} className="relative flex flex-wrap items-baseline justify-between gap-x-3 py-2.5 pl-6 text-sm">
            <span className={cn('absolute -left-[5px] top-[17px] size-2 rounded-full', dot)} />
            <span className="font-medium text-ink">{claim}</span>
            <span className="text-[13px] text-muted">{when}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}

function ConnectionsArt() {
  return (
    <svg viewBox="0 0 440 290" className="mx-auto w-full max-w-[460px]" role="img" aria-label="A claim joined to a matching location record and to a call record that may contradict it">
      <g fill="none" strokeWidth="2">
        <path d="M152 145C210 145 210 55 272 55" stroke="var(--color-brand)" />
        <path d="M152 145H272" stroke="var(--color-line-strong)" strokeDasharray="5 5" />
        <path d="M152 145C210 145 210 235 272 235" stroke="var(--color-warn)" />
      </g>
      {[
        { x: 4, y: 108, w: 148, a: 'Claim', b: '“Did not contact”', c: 'var(--color-ink)' },
        { x: 272, y: 22, w: 164, a: 'GPS record', b: 'Location, 23:48', c: 'var(--color-brand)' },
        { x: 272, y: 112, w: 164, a: 'CCTV record', b: 'Context, 00:30', c: 'var(--color-faint)' },
        { x: 272, y: 202, w: 164, a: 'Call record', b: 'Outgoing, 00:07', c: 'var(--color-warn)' },
      ].map((n) => (
        <g key={n.a}>
          <rect x={n.x} y={n.y} width={n.w} height="66" rx="12" fill="#fff" stroke="var(--color-line-strong)" />
          <circle cx={n.x + 20} cy={n.y + 25} r="5" fill={n.c} />
          <text x={n.x + 33} y={n.y + 30} fontSize="14" fontWeight="600" fill="var(--color-ink)">
            {n.a}
          </text>
          <text x={n.x + 15} y={n.y + 51} fontSize="13" fill="var(--color-muted)">
            {n.b}
          </text>
        </g>
      ))}
    </svg>
  )
}

function TimelineArt() {
  return (
    <div className="mx-auto max-w-[420px]">
      <Panel className="p-5">
        <ol>
          {[
            ['22:58', 'Phone location near home', 'bg-brand'],
            ['23:15', 'Phone shuts down', 'bg-brand'],
            ['23:39', 'Phone starts again', 'bg-brand'],
            ['00:07', 'Outgoing call to Vikram, 94 s', 'bg-warn'],
          ].map(([time, label, dot], i, all) => (
            <li key={time} className="relative flex items-baseline gap-4 pb-4 last:pb-0">
              <span className="w-11 font-mono text-[13px] text-muted">{time}</span>
              {i < all.length - 1 && <span className="absolute left-[64px] top-3 h-full w-px bg-line-strong" />}
              <span className={cn('relative size-2.5 shrink-0 rounded-full ring-4 ring-surface', dot)} />
              <span className="text-sm font-medium text-ink">{label}</span>
            </li>
          ))}
        </ol>
        <div className="mt-5 flex items-center gap-3 rounded-lg bg-subtle px-4 py-3">
          <FileText className="size-5 text-brand" />
          <p className="text-sm font-medium text-ink">Investigation report</p>
          <span className="ml-auto text-[13px] text-muted">PDF, for human review</span>
        </div>
      </Panel>
    </div>
  )
}

const STEPS: { title: string; text: string; art: () => ReactNode }[] = [
  { title: 'Create an Investigation', text: 'Create a case and organise its basic details, people involved and investigation records.', art: CaseArt },
  { title: 'Bring Evidence Together', text: 'Add statements, recordings, call records, GPS information, Wi-Fi logs and CCTV-related evidence.', art: SourcesArt },
  { title: 'Understand the Statements', text: 'KATHAN identifies individual claims from statements and organises them for investigator review.', art: ClaimsArt },
  { title: 'Examine the Connections', text: 'Compare claims with relevant digital records, inspect potential inconsistencies and explore relationships through the Evidence Map.', art: ConnectionsArt },
  { title: 'Reconstruct and Review', text: 'Explore chronological events, examine findings and generate a structured investigation report for human review.', art: TimelineArt },
]

export function HowItWorksPage() {
  const { user } = useAuth()
  return (
    <PublicLayout title="How It Works — KATHAN">
      <main>
        <section className="mx-auto max-w-[1240px] px-5 pb-12 pt-14 sm:px-8 lg:pb-16 lg:pt-20">
          <h1 className="max-w-[16ch] text-[clamp(2.1rem,6vw,4rem)] font-bold leading-[1.06] tracking-[-0.035em] text-ink">
            From scattered information to <span className="text-brand-strong">connected evidence.</span>
          </h1>
          <p className="mt-6 max-w-[58ch] text-[17px] leading-relaxed text-ink-2">
            An investigation involves multiple sources of information. KATHAN helps bring them together into one structured, explainable workspace.
          </p>
        </section>

        <section className="border-t border-line" aria-label="The five steps">
          <ol className="relative mx-auto max-w-[1240px] px-5 sm:px-8">
            {STEPS.map(({ title, text, art: Art }, i) => (
              <li key={title} className="relative grid items-center gap-x-16 gap-y-8 border-b border-line py-14 last:border-0 lg:grid-cols-2 lg:py-20">
                <div className={cn('flex gap-5 sm:gap-7', i % 2 === 1 && 'lg:order-2')}>
                  <span className="pt-0.5 text-[clamp(1.9rem,4vw,2.75rem)] font-semibold leading-none tabular tracking-[-0.04em] text-brand">{String(i + 1).padStart(2, '0')}</span>
                  <div>
                    <h2 className="text-[clamp(1.4rem,2.6vw,1.9rem)] font-semibold leading-tight tracking-[-0.025em] text-ink">{title}</h2>
                    <p className="mt-3 max-w-[46ch] text-base leading-[1.7] text-ink-2">{text}</p>
                  </div>
                </div>
                <div className={cn('min-w-0', i % 2 === 1 && 'lg:order-1')}>
                  <Art />
                </div>
              </li>
            ))}
          </ol>
          <p className="mx-auto max-w-[1240px] px-5 pb-10 text-[13px] text-muted sm:px-8">Illustrations use KATHAN’s synthetic demonstration case, not a real investigation.</p>
        </section>

        <section className="bg-brand-strong text-white">
          <div className="mx-auto flex max-w-[1240px] flex-col items-start justify-between gap-8 px-5 py-16 sm:px-8 md:flex-row md:items-center">
            <p className="max-w-[24ch] text-[clamp(1.5rem,3.2vw,2.3rem)] font-semibold leading-[1.25] tracking-[-0.025em]">Every connection has a source. Every finding deserves human review.</p>
            <Button asChild size="xl" className="bg-white text-brand-strong hover:bg-brand-soft">
              <Link to={user ? '/' : '/login'}>
                {user ? 'Open workspace' : 'Go to sign in'} <ArrowRight />
              </Link>
            </Button>
          </div>
        </section>
      </main>
    </PublicLayout>
  )
}
