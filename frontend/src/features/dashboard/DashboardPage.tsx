import { ArrowRight, CircleCheck, Plus } from 'lucide-react'
import { Link } from 'react-router'
import { EmptyState, ErrorState, FindingStatusBadge, LoadingBlock, PageHeader, Stat, SyntheticBadge } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Badge, Card, CardHeader } from '@/components/ui/primitives'
import { ActivityList } from '@/features/audit/AuditPage'
import { useAuth } from '@/features/auth/AuthContext'
import { useApi } from '@/hooks/useApi'
import { api } from '@/lib/api'
import { count, relativeTime } from '@/lib/format'
import { CASE_STATUS, FINDING_STATUS } from '@/lib/labels'
import { cn } from '@/lib/utils'
import type { Dashboard, FindingStatus } from '@/types/api'

type RecentCase = Dashboard['recent_cases'][number]

/** The most recently opened case, with how far it has progressed and the next useful step. */
function ContinueCase({ c }: { c: RecentCase }) {
  const s = c.stats
  const steps = [
    { label: 'Statements', value: s.statements, to: 'statements', next: 'Add a statement' },
    { label: 'Evidence items', value: s.evidence_items, to: 'evidence', next: 'Add evidence' },
    { label: 'Claims', value: s.claims, to: 'claims', next: 'Extract claims', nextTo: 'statements' },
    { label: 'Findings', value: s.findings, to: 'analysis', next: 'Run the analysis' },
  ]
  const next = steps.find((x) => !x.value)
  return (
    <Card className="flex flex-col">
      <div className="flex-1 p-5 sm:p-6">
        <p className="text-xs font-medium text-muted">Continue where you left off · opened {relativeTime(c.last_accessed_at)}</p>
        <Link to={`/cases/${c.id}`} className="mt-2 block text-xl font-semibold tracking-tight text-ink hover:text-brand">
          {c.title}
        </Link>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <span className="font-mono text-xs text-muted">{c.case_number}</span>
          <Badge className={CASE_STATUS[c.status]?.tone}>{CASE_STATUS[c.status]?.label}</Badge>
          {c.is_synthetic && <SyntheticBadge />}
          {s.potential_contradictions > 0 && <FindingStatusBadge status="potential_contradiction" />}
        </div>
        <ol className="mt-6 grid grid-cols-2 gap-x-4 gap-y-5 sm:grid-cols-4">
          {steps.map((x) => (
            <li key={x.label}>
              <Link to={`/cases/${c.id}/${x.to}`} className={cn('block border-t-2 pt-2.5 transition-colors', x.value ? 'border-brand' : 'border-line-strong hover:border-faint')}>
                <span className={cn('block text-lg font-semibold tabular leading-tight', x.value ? 'text-ink' : 'text-faint')}>{x.value || '—'}</span>
                <span className="text-xs text-muted">{x.label}</span>
              </Link>
            </li>
          ))}
        </ol>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line px-5 py-3.5 sm:px-6">
        <p className="text-[13px] text-muted">{next ? `Next step: ${next.next.toLowerCase()}` : 'Findings are ready for review.'}</p>
        <Button asChild>
          <Link to={`/cases/${c.id}/${next ? (next.nextTo ?? next.to) : 'analysis'}`}>
            {next ? next.next : 'Open findings'} <ArrowRight />
          </Link>
        </Button>
      </div>
    </Card>
  )
}

function Attention({ data }: { data: Dashboard }) {
  const pending = data.metrics.findings_pending_review
  const conflicts = data.metrics.potential_contradictions_pending
  return (
    <Card className="flex flex-col p-5 sm:p-6">
      <p className="text-xs font-medium text-muted">Waiting for your review</p>
      {pending === 0 ? (
        <div className="flex flex-1 flex-col items-start justify-center py-6">
          <CircleCheck className="size-6 text-brand" strokeWidth={1.75} />
          <p className="mt-3 text-[15px] font-semibold text-ink">No findings are waiting</p>
          <p className="mt-1 text-[13px] leading-relaxed text-muted">Findings appear here after you run the analysis on a case.</p>
        </div>
      ) : (
        <>
          <p className="mt-2 text-[40px] font-semibold leading-none tabular tracking-tight text-ink">{pending}</p>
          <p className="mt-1.5 text-[13px] text-muted">{pending === 1 ? 'finding has' : 'findings have'} no review decision yet</p>
          <div className={cn('mt-5 rounded-md px-3.5 py-3 text-[13px] leading-relaxed', conflicts ? 'bg-warn-soft text-warn' : 'bg-subtle text-ink-2')}>
            {conflicts ? (
              <>
                <b>{conflicts}</b> {conflicts === 1 ? 'is a potential contradiction' : 'are potential contradictions'} between a statement and a digital record.
              </>
            ) : (
              'None of them is a potential contradiction.'
            )}
          </div>
          <Button asChild variant="secondary" className="mt-auto w-full">
            <Link to="/analysis">Review findings</Link>
          </Button>
        </>
      )}
    </Card>
  )
}

export function DashboardPage() {
  const { user } = useAuth()
  const { data, error, loading, reload } = useApi(() => api.get<Dashboard>('/dashboard').then((r) => r.data))
  const firstName = user?.full_name.split(' ')[0]
  const totalFindings = data ? Object.values(data.findings_by_status).reduce((a, b) => a + (b ?? 0), 0) : 0

  return (
    <>
      <PageHeader
        title={`Welcome back, ${firstName ?? 'investigator'}`}
        description="Your investigations, the evidence they rest on, and what needs a decision."
        actions={
          <Button asChild>
            <Link to="/cases/new">
              <Plus /> Create case
            </Link>
          </Button>
        }
      />
      {error && <ErrorState message={error} onRetry={reload} />}
      {loading && !data && <LoadingBlock rows={6} />}
      {data && data.recent_cases.length === 0 && (
        <EmptyState title="Start your first investigation" action={<Button asChild><Link to="/cases/new"><Plus /> Create case</Link></Button>}>
          A case holds the statements, digital records and findings for one investigation.
        </EmptyState>
      )}
      {data && data.recent_cases.length > 0 && (
        <div className="space-y-6">
          <div className="grid gap-6 xl:grid-cols-[1.9fr_1fr]">
            <ContinueCase c={data.recent_cases[0]} />
            <Attention data={data} />
          </div>

          <Card className="overflow-hidden">
            <div className="grid grid-cols-2 gap-px bg-line md:grid-cols-4">
              <Stat label="Cases" value={data.metrics.total_cases} hint={`${data.metrics.active_cases} active`} />
              <Stat label="Evidence items" value={data.metrics.evidence_items} hint={`${data.metrics.evidence_records} parsed records`} />
              <Stat label="Statements" value={data.metrics.statements_total} hint={`${data.metrics.statements_processed} processed`} />
              <Stat label="Claims" value={data.metrics.claims_extracted} hint="extracted from statements" />
            </div>
          </Card>

          <div className="grid gap-6 xl:grid-cols-[1.9fr_1fr]">
            <Card className="overflow-hidden">
              <CardHeader className="px-5" title="Recent cases" action={<Link to="/cases" className="text-[13px] font-medium text-brand hover:underline">All cases</Link>} />
              <ul className="divide-y divide-line">
                {data.recent_cases.map((c) => (
                  <li key={c.id}>
                    <Link to={`/cases/${c.id}`} className="group flex items-center gap-4 px-5 py-4 transition-colors hover:bg-canvas">
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-sm font-semibold text-ink group-hover:text-brand">{c.title}</p>
                        <p className="mt-1 text-xs text-muted">
                          <span className="font-mono">{c.case_number}</span> · {count(c.stats.statements, 'statement')} · {count(c.stats.evidence_items, 'evidence item')} · {count(c.stats.claims, 'claim')}
                        </p>
                      </div>
                      <div className="hidden sm:block">{c.is_synthetic && <SyntheticBadge />}</div>
                      <ArrowRight className="size-4 shrink-0 text-faint transition-transform group-hover:translate-x-0.5 group-hover:text-brand" />
                    </Link>
                  </li>
                ))}
              </ul>
            </Card>

            <Card>
              <CardHeader className="px-5" title="Findings across cases" description="From the latest analysis of each case" />
              {totalFindings === 0 ? (
                <p className="px-5 py-8 text-[13px] leading-relaxed text-muted">No analysis has been run yet. Open a case and run the analysis to compare its claims with digital records.</p>
              ) : (
                <div className="space-y-4 p-5">
                  {(Object.keys(FINDING_STATUS) as FindingStatus[]).map((s) => {
                    const n = data.findings_by_status[s] ?? 0
                    return (
                      <div key={s}>
                        <div className="mb-1.5 flex items-center justify-between text-[13px]">
                          <span className="text-ink-2">{FINDING_STATUS[s].label}</span>
                          <span className="tabular font-semibold text-ink">{n}</span>
                        </div>
                        <div className="h-1.5 rounded-full bg-subtle">
                          <div className={`h-1.5 rounded-full ${FINDING_STATUS[s].dot}`} style={{ width: `${(n / totalFindings) * 100}%` }} />
                        </div>
                      </div>
                    )
                  })}
                </div>
              )}
            </Card>
          </div>

          <Card className="overflow-hidden">
            <CardHeader title="Recent activity" action={<Link to="/audit" className="text-[13px] font-medium text-brand hover:underline">Audit log</Link>} />
            <ActivityList entries={data.recent_activity} showCase />
          </Card>
        </div>
      )}
    </>
  )
}
