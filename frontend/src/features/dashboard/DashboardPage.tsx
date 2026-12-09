import { ArrowRight, Plus } from 'lucide-react'
import { Link } from 'react-router'
import { EmptyState, ErrorState, FindingStatusBadge, LoadingBlock, PageHeader, Stat, SyntheticBadge } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Badge, Card, CardHeader } from '@/components/ui/primitives'
import { useAuth } from '@/features/auth/AuthContext'
import { ActivityList } from '@/features/audit/AuditPage'
import { useApi } from '@/hooks/useApi'
import { api } from '@/lib/api'
import { relativeTime } from '@/lib/format'
import { CASE_STATUS, FINDING_STATUS } from '@/lib/labels'
import type { Dashboard, FindingStatus } from '@/types/api'

export function DashboardPage() {
  const { user } = useAuth()
  const { data, error, loading, reload } = useApi(() => api.get<Dashboard>('/dashboard').then((r) => r.data))
  const firstName = user?.full_name.split(' ').slice(-1)[0]

  return (
    <>
      <PageHeader
        title={`Good to see you, ${firstName ?? 'investigator'}`}
        description="Overview of your investigation workspace. All figures are computed from the case database."
        actions={
          <Button asChild>
            <Link to="/cases/new">
              <Plus /> Create new case
            </Link>
          </Button>
        }
      />
      {error && <ErrorState message={error} onRetry={reload} />}
      {loading && !data && <LoadingBlock rows={6} />}
      {data && (
        <div className="space-y-6">
          <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
            <Stat label="Total cases" value={data.metrics.total_cases} />
            <Stat label="Active cases" value={data.metrics.active_cases} tone="brand" />
            <Stat label="Cases awaiting review" value={data.metrics.cases_awaiting_review} />
            <Stat label="Evidence items" value={data.metrics.evidence_items} hint={`${data.metrics.evidence_records} parsed records`} />
            <Stat
              label="Statements processed"
              value={`${data.metrics.statements_processed}/${data.metrics.statements_total}`}
              hint={`${data.metrics.claims_extracted} claims extracted`}
            />
            <Stat
              label="Potential inconsistencies"
              value={data.metrics.potential_contradictions_pending}
              hint="awaiting investigator review"
              tone={data.metrics.potential_contradictions_pending ? 'warn' : undefined}
            />
          </div>

          <div className="grid gap-6 xl:grid-cols-[1.6fr_1fr]">
            <Card>
              <CardHeader title="Recently accessed cases" action={<Link to="/cases" className="text-xs font-medium text-brand hover:underline">All cases</Link>} />
              {data.recent_cases.length === 0 ? (
                <div className="p-4">
                  <EmptyState title="No cases yet" action={<Button asChild size="sm"><Link to="/cases/new"><Plus /> Create a case</Link></Button>}>
                    Create a case to start adding statements and evidence.
                  </EmptyState>
                </div>
              ) : (
                <ul className="divide-y divide-line">
                  {data.recent_cases.map((c) => (
                    <li key={c.id}>
                      <Link to={`/cases/${c.id}`} className="group flex items-center gap-4 px-4 py-3.5 hover:bg-canvas">
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="font-mono text-xs text-muted">{c.case_number}</span>
                            <Badge className={CASE_STATUS[c.status]?.tone}>{CASE_STATUS[c.status]?.label}</Badge>
                            {c.is_synthetic && <SyntheticBadge />}
                          </div>
                          <p className="mt-1 truncate text-sm font-semibold text-ink">{c.title}</p>
                          <p className="mt-0.5 text-xs text-muted">
                            {c.stats.statements} statements · {c.stats.claims} claims · {c.stats.evidence_items} evidence items · opened {relativeTime(c.last_accessed_at)}
                          </p>
                        </div>
                        {c.stats.potential_contradictions > 0 && <FindingStatusBadge status="potential_contradiction" />}
                        <ArrowRight className="size-4 text-faint group-hover:text-ink" />
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </Card>

            <Card>
              <CardHeader title="Findings across cases" description="Latest analysis run of each case" />
              <div className="space-y-3 p-4">
                {(Object.keys(FINDING_STATUS) as FindingStatus[]).map((s) => {
                  const total = Object.values(data.findings_by_status).reduce((a, b) => a + (b ?? 0), 0)
                  const n = data.findings_by_status[s] ?? 0
                  return (
                    <div key={s}>
                      <div className="mb-1 flex items-center justify-between text-[13px]">
                        <span className="flex items-center gap-2 text-ink-2">
                          <span className={`size-2 rounded-full ${FINDING_STATUS[s].dot}`} /> {FINDING_STATUS[s].label}
                        </span>
                        <span className="tabular font-medium text-ink">{n}</span>
                      </div>
                      <div className="h-1.5 rounded-full bg-subtle">
                        <div className={`h-1.5 rounded-full ${FINDING_STATUS[s].dot}`} style={{ width: total ? `${(n / total) * 100}%` : 0 }} />
                      </div>
                    </div>
                  )
                })}
                {Object.keys(data.findings_by_status).length === 0 && (
                  <p className="text-[13px] text-muted">No analysis has been run yet. Open a case and run the correlation engine.</p>
                )}
                <p className="pt-1 text-[11px] text-faint">{data.metrics.findings_pending_review} findings awaiting review.</p>
              </div>
            </Card>
          </div>

          <Card>
            <CardHeader title="Recent investigator activity" action={<Link to="/audit" className="text-xs font-medium text-brand hover:underline">Audit log</Link>} />
            <ActivityList entries={data.recent_activity} showCase />
          </Card>
        </div>
      )}
    </>
  )
}
