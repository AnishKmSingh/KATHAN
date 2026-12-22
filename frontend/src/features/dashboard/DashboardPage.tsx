import {
  ArrowRight,
  Cctv,
  ClipboardCheck,
  FileAudio,
  FilePlus2,
  FileStack,
  FileText,
  FolderOpen,
  FolderPlus,
  GanttChart,
  History,
  ListChecks,
  MapPin,
  MessageSquareQuote,
  Network,
  Phone,
  Plus,
  ScanSearch,
  Siren,
  Smartphone,
  Upload,
  Wifi,
  type LucideIcon,
} from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Link } from 'react-router'
import { CaseStatusBadge, EmptyState, ErrorState, LoadingBlock, SyntheticBadge, UrgentBadge } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Tooltip } from '@/components/ui/menu'
import { Card, CardHeader, Skeleton } from '@/components/ui/primitives'
import { useAuth } from '@/features/auth/AuthContext'
import { useApi } from '@/hooks/useApi'
import { api } from '@/lib/api'
import { count, relativeTime } from '@/lib/format'
import { CASE_STATUS, CASE_STATUSES } from '@/lib/labels'
import { cn } from '@/lib/utils'
import { analysisState, workflowSteps } from '@/lib/workflow'
import type { AuditEntry, Dashboard, DashboardCase, EvidenceKind } from '@/types/api'

/** Absolute time in the investigator's own clock, for hover titles. */
const localTime = (iso: string) =>
  new Intl.DateTimeFormat('en-GB', { day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false }).format(new Date(iso))

// ---- welcome --------------------------------------------------------------------

function greeting(hour: number) {
  if (hour >= 5 && hour < 12) return 'Good morning'
  if (hour >= 12 && hour < 17) return 'Good afternoon'
  return 'Good evening'
}

function Welcome({ name }: { name?: string }) {
  // The investigator's own local time, read once when the dashboard opens.
  const [now] = useState(() => new Date())
  const today = new Intl.DateTimeFormat('en-GB', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' }).format(now)
  return (
    <section className="mb-8 flex flex-wrap items-end justify-between gap-5">
      <div className="min-w-0">
        <p className="text-xs font-medium uppercase tracking-[0.08em] text-brand">{today}</p>
        <h1 className="mt-2 text-[28px] font-semibold leading-tight tracking-[-0.02em] text-ink sm:text-[32px]">
          {greeting(now.getHours())}, {name ?? 'investigator'}
        </h1>
        <p className="mt-2 max-w-2xl text-sm leading-relaxed text-muted">
          Welcome to your investigation workspace — from statement to verifiable evidence. Investigation support, not a verdict: every finding needs your review.
        </p>
      </div>
      <Button asChild size="lg">
        <Link to="/cases/new">
          <Plus /> Create new case
        </Link>
      </Button>
    </section>
  )
}

// ---- statistics -----------------------------------------------------------------

function StatCard({ icon: Icon, label, value, hint, attention = false, to }: { icon: LucideIcon; label: string; value: number; hint: string; attention?: boolean; to: string }) {
  const warn = attention && value > 0
  return (
    <Link to={to} className="group block rounded-lg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-ring">
      <Card className="relative h-full overflow-hidden p-4 transition-colors group-hover:border-brand/40 sm:p-5">
        <span className={cn('absolute inset-x-0 top-0 h-0.5', warn ? 'bg-warn' : 'bg-brand/50')} />
        <span className={cn('inline-flex rounded-lg p-2', warn ? 'bg-warn-soft text-warn' : 'bg-brand-soft text-brand')}>
          <Icon className="size-4" />
        </span>
        <p className="mt-3 text-[28px] font-semibold leading-none tabular tracking-tight text-ink">{value}</p>
        <p className="mt-2 text-[13px] font-medium text-ink-2">{label}</p>
        <p className="mt-0.5 text-xs text-muted">{hint}</p>
      </Card>
    </Link>
  )
}

function Statistics({ data }: { data: Dashboard }) {
  const m = data.metrics
  const st = data.case_status
  return (
    <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6 xl:gap-4">
      <StatCard icon={FolderOpen} label="Total cases" value={m.total_cases} hint={`${st.solved} solved · ${st.archived} archived`} to="/cases" />
      <StatCard
        icon={ScanSearch}
        label="Active investigations"
        value={st.active + st.under_review}
        hint={`${st.under_review} under review${data.urgent_cases ? ` · ${data.urgent_cases} urgent` : ''}`}
        to="/cases"
      />
      <StatCard icon={FileStack} label="Evidence items" value={m.evidence_items} hint={`${m.evidence_records} parsed records`} to="/evidence" />
      <StatCard icon={MessageSquareQuote} label="Statements processed" value={m.statements_processed} hint={`of ${m.statements_total} added`} to="/cases" />
      <StatCard icon={ListChecks} label="Claims extracted" value={m.claims_extracted} hint="checkable assertions" to="/cases" />
      <StatCard
        icon={ClipboardCheck}
        label="Findings to review"
        value={m.findings_pending_review}
        hint={m.potential_contradictions_pending ? `${m.potential_contradictions_pending} potential contradiction(s)` : 'need an investigator decision'}
        attention
        to="/analysis"
      />
    </div>
  )
}

// ---- continue investigation -----------------------------------------------------

function WorkflowProgress({ c }: { c: DashboardCase }) {
  const steps = workflowSteps(c.stats)
  const done = steps.filter((s) => s.done).length
  return (
    <div>
      <div className="mb-1.5 flex items-center justify-between text-xs">
        <span className="text-muted">Workflow</span>
        <span className="tabular font-medium text-ink-2">
          {done} of {steps.length} stages
        </span>
      </div>
      <ol className="flex gap-0.5" aria-label={`${done} of ${steps.length} workflow stages complete`}>
        {steps.map((s) => (
          <li key={s.label} className="flex-1">
            <Tooltip content={`${s.label}: ${s.done ? 'done' : 'not yet'} (${s.detail})`}>
              <span className={cn('block h-1.5 rounded-sm', s.done ? 'bg-brand' : 'bg-subtle')} />
            </Tooltip>
          </li>
        ))}
      </ol>
    </div>
  )
}

const ANALYSIS_TONE = { muted: 'text-muted', warn: 'text-warn', ok: 'text-ok', brand: 'text-brand' }

function OpenCaseCard({ c }: { c: DashboardCase }) {
  const s = c.stats
  const next = workflowSteps(s).find((x) => !x.done)
  const analysis = analysisState(s)
  return (
    <Card className={cn('flex flex-col border-l-4', c.is_urgent ? 'border-l-danger' : CASE_STATUS[c.status]?.border)}>
      <div className="flex-1 p-4 sm:p-5">
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="mr-0.5 font-mono text-xs text-muted">{c.case_number}</span>
          <CaseStatusBadge status={c.status} />
          {c.is_urgent && <UrgentBadge />}
          {c.is_synthetic && <SyntheticBadge />}
        </div>
        <Link to={`/cases/${c.id}`} className="mt-2 line-clamp-2 block text-[15px] font-semibold leading-snug text-ink hover:text-brand">
          {c.title}
        </Link>
        <dl className="mt-4 grid grid-cols-3 gap-2 text-center">
          {(
            [
              ['Statements', s.statements],
              ['Evidence', s.evidence_items],
              ['Claims', s.claims],
            ] as const
          ).map(([label, n]) => (
            <div key={label} className="rounded-md bg-canvas px-2 py-2">
              <dt className="text-[11px] text-muted">{label}</dt>
              <dd className="text-base font-semibold tabular text-ink">{n}</dd>
            </div>
          ))}
        </dl>
        <p className={cn('mt-3 text-xs font-medium', ANALYSIS_TONE[analysis.tone])}>{analysis.label}</p>
        <div className="mt-3">
          <WorkflowProgress c={c} />
        </div>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line px-4 py-3 sm:px-5">
        <span className="text-xs text-muted" title={localTime(c.updated_at)}>
          Updated {relativeTime(c.updated_at)}
        </span>
        <Button asChild size="sm">
          <Link to={`/cases/${c.id}/${next ? next.to : 'overview'}`}>
            Continue investigation <ArrowRight />
          </Link>
        </Button>
      </div>
    </Card>
  )
}

function ContinueInvestigation({ cases }: { cases: DashboardCase[] }) {
  return (
    <section>
      <SectionTitle
        title="Continue investigation"
        description="Active and under-review cases, urgent ones first."
        action={
          <Link to="/cases" className="shrink-0 text-[13px] font-medium text-brand hover:underline">
            All cases
          </Link>
        }
      />
      {cases.length === 0 ? (
        <Card className="px-6 py-10 text-center">
          <p className="text-[15px] font-semibold text-ink">No open investigations</p>
          <p className="mx-auto mt-1 max-w-sm text-[13px] text-muted">Every case is solved or archived. Start a new case, or change a case’s status from its overview.</p>
          <Button asChild size="sm" className="mt-4">
            <Link to="/cases/new">
              <Plus /> Create new case
            </Link>
          </Button>
        </Card>
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {cases.map((c) => (
            <OpenCaseCard key={c.id} c={c} />
          ))}
        </div>
      )}
    </section>
  )
}

// ---- quick actions --------------------------------------------------------------

function QuickActions({ target }: { target?: DashboardCase }) {
  const caseTo = (tab: string) => (target ? `/cases/${target.id}/${tab}` : undefined)
  const actions: { icon: LucideIcon; label: string; hint: string; to?: string }[] = [
    { icon: FolderPlus, label: 'Create new case', hint: 'Start an investigation', to: '/cases/new' },
    { icon: FilePlus2, label: 'Add statement', hint: 'Text, PDF, audio or video', to: caseTo('statements') },
    { icon: Upload, label: 'Upload digital evidence', hint: 'GPS, calls, Wi-Fi, CCTV, devices', to: caseTo('evidence') },
    { icon: ScanSearch, label: 'Run analysis', hint: 'Compare claims with digital records', to: caseTo('analysis') },
    { icon: Network, label: 'Open Evidence Map', hint: 'People, places and links', to: target ? `/network?case=${target.id}` : undefined },
    { icon: GanttChart, label: 'View timeline', hint: 'Claims and records in order', to: target ? `/timeline?case=${target.id}` : undefined },
    { icon: FileText, label: 'Generate report', hint: 'PDF for the case file', to: caseTo('reports') },
  ]
  return (
    <section>
      <SectionTitle
        title="Quick actions"
        description={
          target ? (
            <>
              For <span className="font-mono">{target.case_number}</span> · {target.title}
            </>
          ) : (
            'Create a case to unlock the other actions.'
          )
        }
      />
      <Card className="divide-y divide-line overflow-hidden">
        {actions.map(({ icon: Icon, label, hint, to }) => {
          const body = (
            <>
              <span className={cn('rounded-lg p-2 transition-colors', to ? 'bg-brand-soft text-brand group-hover:bg-brand group-hover:text-white' : 'bg-subtle text-faint')}>
                <Icon className="size-4" />
              </span>
              <span className="min-w-0 flex-1">
                <span className={cn('block text-[13.5px] font-medium', to ? 'text-ink' : 'text-faint')}>{label}</span>
                <span className="block truncate text-xs text-muted">{hint}</span>
              </span>
              {to && <ArrowRight className="size-4 shrink-0 text-faint transition-transform group-hover:translate-x-0.5 group-hover:text-brand" />}
            </>
          )
          return to ? (
            <Link key={label} to={to} className="group flex items-center gap-3 px-4 py-2.5 transition-colors hover:bg-canvas">
              {body}
            </Link>
          ) : (
            <div key={label} className="flex items-center gap-3 px-4 py-2.5" aria-disabled="true">
              {body}
            </div>
          )
        })}
      </Card>
    </section>
  )
}

// ---- analytics ------------------------------------------------------------------

const EVIDENCE_KIND: Record<EvidenceKind, { label: string; icon: LucideIcon }> = {
  gps: { label: 'GPS', icon: MapPin },
  cctv: { label: 'CCTV', icon: Cctv },
  wifi: { label: 'Wi-Fi', icon: Wifi },
  call: { label: 'Call records', icon: Phone },
  device: { label: 'Device records', icon: Smartphone },
  document: { label: 'Documents', icon: FileText },
  audio_video: { label: 'Audio / video', icon: FileAudio },
  other: { label: 'Other', icon: FileStack },
}

function EvidenceDistribution({ data }: { data: Dashboard['evidence_distribution'] }) {
  const kinds = Object.keys(EVIDENCE_KIND) as EvidenceKind[]
  const max = Math.max(0, ...kinds.map((k) => data[k] ?? 0))
  return (
    <Card className="p-5">
      <ChartTitle title="Evidence distribution" note="Audio / video counts video and audio files and recorded statements." />
      {max === 0 ? (
        <ChartEmpty text="No evidence uploaded yet. Add digital records to a case to see them here." />
      ) : (
        <ul className="space-y-2">
          {kinds.map((k) => {
            const n = data[k] ?? 0
            const { label, icon: Icon } = EVIDENCE_KIND[k]
            return (
              <li key={k}>
                <Tooltip content={`${label}: ${count(n, 'item')}`}>
                  <div className="grid grid-cols-[7.5rem_1fr_2rem] items-center gap-3 py-0.5 text-[13px]">
                    <span className="flex items-center gap-1.5 truncate text-ink-2">
                      <Icon className="size-3.5 shrink-0 text-muted" /> {label}
                    </span>
                    <span className="h-2 rounded-r bg-subtle">
                      {n > 0 && <span className="block h-2 rounded-r bg-brand" style={{ width: `${Math.max(3, (n / max) * 100)}%` }} />}
                    </span>
                    <span className={cn('text-right tabular font-semibold', n ? 'text-ink' : 'text-faint')}>{n}</span>
                  </div>
                </Tooltip>
              </li>
            )
          })}
        </ul>
      )}
    </Card>
  )
}

/** One segmented bar; the legend underneath doubles as the table of values. */
function SegmentedBreakdown({
  title,
  note,
  parts,
  empty,
}: {
  title: string
  note?: string
  parts: { key: string; label: string; n: number; dot: string; to?: string }[]
  empty: string
}) {
  const total = parts.reduce((a, p) => a + p.n, 0)
  const pct = (n: number) => Math.round((n / total) * 100)
  return (
    <Card className="p-5">
      <ChartTitle title={title} note={note} />
      {total === 0 ? (
        <ChartEmpty text={empty} />
      ) : (
        <>
          <div className="flex h-3 gap-0.5" role="img" aria-label={parts.map((p) => `${p.label} ${p.n}`).join(', ')}>
            {parts
              .filter((p) => p.n > 0)
              .map((p) => (
                <Tooltip key={p.key} content={`${p.label}: ${p.n} (${pct(p.n)}%)`}>
                  <span className={cn('block h-3 first:rounded-l last:rounded-r', p.dot)} style={{ width: `${(p.n / total) * 100}%` }} />
                </Tooltip>
              ))}
          </div>
          <ul className="mt-4 space-y-1">
            {parts.map((p) => {
              const row = (
                <>
                  <span className={cn('size-2.5 shrink-0 rounded-sm', p.dot)} />
                  <span className="flex-1 text-ink-2">{p.label}</span>
                  <span className="tabular text-xs text-muted">{pct(p.n)}%</span>
                  <span className={cn('w-8 text-right tabular font-semibold', p.n ? 'text-ink' : 'text-faint')}>{p.n}</span>
                </>
              )
              return (
                <li key={p.key}>
                  {p.to ? (
                    <Link to={p.to} className="-mx-1.5 flex items-center gap-2.5 rounded px-1.5 py-1 text-[13px] hover:bg-canvas">
                      {row}
                    </Link>
                  ) : (
                    <div className="flex items-center gap-2.5 py-1 text-[13px]">{row}</div>
                  )}
                </li>
              )
            })}
          </ul>
        </>
      )}
    </Card>
  )
}

function Analytics({ data }: { data: Dashboard }) {
  const r = data.finding_review
  return (
    <section>
      <SectionTitle title="Investigation analytics" description="Counted from your cases. Nothing is estimated." />
      <div className="grid gap-4 lg:grid-cols-3">
        <EvidenceDistribution data={data.evidence_distribution} />
        <SegmentedBreakdown
          title="Case status"
          note={data.urgent_cases ? `${data.urgent_cases} open case(s) marked urgent.` : 'Set by investigators, never by the analysis.'}
          empty="No cases yet."
          parts={CASE_STATUSES.map((s) => ({ key: s, label: CASE_STATUS[s].label, n: data.case_status[s] ?? 0, dot: CASE_STATUS[s].dot, to: s === 'archived' ? '/cases/archived' : '/cases' }))}
        />
        <SegmentedBreakdown
          title="Finding review status"
          note="From the latest analysis of each case."
          empty="No analysis has been run yet. Run the analysis on a case to compare its claims with digital records."
          parts={[
            { key: 'awaiting', label: 'Awaiting review', n: r.awaiting, dot: 'bg-warn', to: '/analysis' },
            { key: 'reviewed', label: 'Reviewed', n: r.reviewed, dot: 'bg-ok' },
            { key: 'further', label: 'Requires further investigation', n: r.further_investigation, dot: 'bg-info' },
          ]}
        />
      </div>
    </section>
  )
}

// ---- recent cases and activity --------------------------------------------------

function RecentCases({ cases }: { cases: DashboardCase[] }) {
  return (
    <Card className="overflow-hidden">
      <CardHeader
        className="px-5"
        title="Recent cases"
        action={
          <Link to="/cases" className="text-[13px] font-medium text-brand hover:underline">
            All cases
          </Link>
        }
      />
      <ul className="divide-y divide-line">
        {cases.map((c) => (
          <li key={c.id}>
            <Link to={`/cases/${c.id}`} className={cn('group flex items-center gap-4 border-l-4 px-5 py-3.5 transition-colors hover:bg-canvas', CASE_STATUS[c.status]?.border)}>
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-semibold text-ink group-hover:text-brand">{c.title}</p>
                <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted">
                  <span className="font-mono">{c.case_number}</span>
                  <CaseStatusBadge status={c.status} />
                  {c.is_urgent && <UrgentBadge />}
                  <span>
                    {count(c.stats.statements, 'statement')} · {count(c.stats.evidence_items, 'evidence item')}
                  </span>
                </div>
              </div>
              <span className="hidden shrink-0 text-xs text-muted sm:block">opened {relativeTime(c.last_accessed_at)}</span>
              <ArrowRight className="size-4 shrink-0 text-faint transition-transform group-hover:translate-x-0.5 group-hover:text-brand" />
            </Link>
          </li>
        ))}
      </ul>
    </Card>
  )
}

const ACTIVITY_ICON: Record<string, LucideIcon> = {
  'case.created': FolderPlus,
  'case.status_changed': ClipboardCheck,
  'case.urgency_changed': Siren,
  'statement.added': MessageSquareQuote,
  'evidence.uploaded': Upload,
  'analysis.executed': ScanSearch,
  'finding.reviewed': ListChecks,
  'report.generated': FileText,
}

function RecentActivity({ entries }: { entries: AuditEntry[] }) {
  return (
    <Card className="overflow-hidden">
      <CardHeader
        className="px-5"
        title="Recent activity"
        action={
          <Link to="/audit" className="text-[13px] font-medium text-brand hover:underline">
            Full audit log
          </Link>
        }
      />
      {entries.length === 0 ? (
        <p className="px-5 py-8 text-center text-[13px] leading-relaxed text-muted">No activity yet. New cases, statements, evidence and analyses will appear here.</p>
      ) : (
        <ol className="divide-y divide-line">
          {entries.map((e) => {
            const Icon = ACTIVITY_ICON[e.action] ?? History
            return (
              <li key={e.id} className="flex items-start gap-3 px-5 py-3">
                <span className="mt-0.5 rounded-md bg-brand-soft p-1.5 text-brand">
                  <Icon className="size-3.5" />
                </span>
                <div className="min-w-0 flex-1">
                  <p className="line-clamp-2 text-[13px] leading-snug text-ink">{e.summary}</p>
                  <p className="mt-0.5 truncate text-xs text-muted">
                    {e.case_id && e.case_number && (
                      <>
                        <Link to={`/cases/${e.case_id}`} className="font-mono hover:text-brand">
                          {e.case_number}
                        </Link>
                        {' · '}
                      </>
                    )}
                    <time dateTime={e.created_at} title={localTime(e.created_at)}>
                      {relativeTime(e.created_at)}
                    </time>
                  </p>
                </div>
              </li>
            )
          })}
        </ol>
      )}
    </Card>
  )
}

// ---- shared bits ----------------------------------------------------------------

function SectionTitle({ title, description, action }: { title: string; description?: ReactNode; action?: ReactNode }) {
  return (
    <div className="mb-3 flex items-end justify-between gap-3">
      <div className="min-w-0">
        <h2 className="text-base font-semibold tracking-tight text-ink">{title}</h2>
        {description && <p className="mt-0.5 truncate text-[13px] text-muted">{description}</p>}
      </div>
      {action}
    </div>
  )
}

function ChartTitle({ title, note }: { title: string; note?: string }) {
  return (
    <div className="mb-4">
      <h3 className="text-sm font-semibold text-ink">{title}</h3>
      {note && <p className="mt-0.5 text-xs text-muted">{note}</p>}
    </div>
  )
}

function ChartEmpty({ text }: { text: string }) {
  return <p className="rounded-md bg-canvas px-4 py-6 text-center text-[13px] leading-relaxed text-muted">{text}</p>
}

function DashboardSkeleton() {
  return (
    <div className="space-y-6" aria-busy="true" aria-label="Loading">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        {Array.from({ length: 6 }).map((_, i) => (
          <Skeleton key={i} className="h-32" />
        ))}
      </div>
      <div className="grid gap-6 xl:grid-cols-[2fr_1fr]">
        <Skeleton className="h-72" />
        <Skeleton className="h-72" />
      </div>
      <LoadingBlock rows={3} />
    </div>
  )
}

// ---- page -----------------------------------------------------------------------

export function DashboardPage() {
  const { user, canCreate } = useAuth()
  const { data, error, loading, reload } = useApi(() => api.get<Dashboard>('/dashboard').then((r) => r.data))
  const firstName = user?.full_name.split(' ')[0]
  // Quick actions work on the case the investigator is most likely to continue.
  const focus = data?.open_cases[0] ?? data?.recent_cases[0]

  if (data?.metrics.total_cases === 0 && user?.posting_status !== 'legacy') {
    const pending = user?.posting_status === 'pending'
    return (
      <EmptyState icon={FolderPlus} title={canCreate ? 'No cases assigned yet' : pending ? 'Awaiting department verification' : 'Complete your department profile'}
        action={<div className="flex flex-wrap justify-center gap-2">
          <Button asChild><Link to="/department">My Department</Link></Button>
          {canCreate && <Button variant="secondary" asChild><Link to="/cases/new">Create case</Link></Button>}
          <Button variant="ghost" onClick={reload}>Refresh cases</Button>
        </div>}>
        {canCreate ? 'Your posting is verified. Assigned cases will appear here.' : pending
          ? 'Your email is verified. Your supervisor will review your posting before you receive cases.'
          : 'Open My Department to check your details and submit your posting.'}
      </EmptyState>
    )
  }

  return (
    <>
      <Welcome name={firstName} />
      {error && <ErrorState message={error} onRetry={reload} />}
      {loading && !data && <DashboardSkeleton />}
      {data && data.metrics.total_cases === 0 && (
        <EmptyState
          icon={FolderPlus}
          title="Start your first investigation"
          action={
            <Button asChild>
              <Link to="/cases/new">
                <Plus /> Create new case
              </Link>
            </Button>
          }
        >
          A case holds the statements, digital evidence and findings for one investigation. Statistics, analytics and activity appear here once you have one.
        </EmptyState>
      )}
      {data && data.metrics.total_cases > 0 && (
        <div className="space-y-8">
          <Statistics data={data} />
          <div className="grid gap-6 xl:grid-cols-[2fr_1fr]">
            <ContinueInvestigation cases={data.open_cases} />
            <QuickActions target={focus} />
          </div>
          <Analytics data={data} />
          <div className="grid gap-6 xl:grid-cols-[2fr_1fr]">
            <RecentCases cases={data.recent_cases} />
            <RecentActivity entries={data.recent_activity} />
          </div>
        </div>
      )}
    </>
  )
}
