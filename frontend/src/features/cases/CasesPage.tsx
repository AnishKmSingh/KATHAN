import { Archive, FolderOpen, Plus, Search } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router'
import { CaseStatusBadge, EmptyState, ErrorState, FindingStatusBadge, LoadingBlock, PageHeader, SyntheticBadge, UrgentBadge } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Badge, Card, Input } from '@/components/ui/primitives'
import { useAuth } from '@/features/auth/AuthContext'
import { useApi } from '@/hooks/useApi'
import { atLeast, ROLE_INFO } from '@/lib/access'
import { api } from '@/lib/api'
import { count, formatDate, relativeTime } from '@/lib/format'
import { CASE_STATUS, SETTABLE_STATUSES } from '@/lib/labels'
import { cn } from '@/lib/utils'
import type { CaseStatus, CaseSummary } from '@/types/api'
import { ArchiveCaseDialog } from './CaseArchive'

export function CasesPage() {
  const { user } = useAuth()
  const [q, setQ] = useState('')
  const [status, setStatus] = useState<CaseStatus | '' | 'shared'>('')
  const [archiving, setArchiving] = useState<CaseSummary | null>(null)
  // The status filter is applied here, so each filter can show how many cases it holds.
  const own = useApi(() => api.get<CaseSummary[]>('/cases', { params: { q: q || undefined } }).then((r) => r.data), [q])
  // Cases of others that are open to all verified investigators. Kept apart from the investigator's own.
  const shared = useApi(() => api.get<CaseSummary[]>('/cases', { params: { q: q || undefined, shared: true } }).then((r) => r.data), [q])
  const inShared = status === 'shared'
  const { error, loading, reload } = inShared ? shared : own
  const all = own.data
  const data = inShared ? shared.data : all && (status ? all.filter((c) => c.status === status) : all)
  const filters: { value: typeof status; label: string; n: number; dot?: string }[] = [
    { value: '', label: 'All cases', n: all?.length ?? 0 },
    ...SETTABLE_STATUSES.map((st) => ({ value: st, label: CASE_STATUS[st].label, n: all?.filter((c) => c.status === st).length ?? 0, dot: CASE_STATUS[st].dot })),
    ...(user?.is_verified || shared.data?.length || inShared ? [{ value: 'shared' as const, label: 'Shared with me', n: shared.data?.length ?? 0 }] : []),
  ]

  return (
    <>
      <PageHeader
        title="Cases"
        description="Cases you own and cases other investigators have added you to."
        actions={
          <Button asChild>
            <Link to="/cases/new">
              <Plus /> Create new case
            </Link>
          </Button>
        }
      />
      <div className="mb-4 flex flex-wrap gap-2">
        <div className="relative w-full max-w-sm">
          <Search className="pointer-events-none absolute left-3 top-2.5 size-4 text-faint" />
          <Input className="pl-9" placeholder="Search by case ID, title or category" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        <Button asChild variant="ghost" className="sm:ml-auto">
          <Link to="/cases/archived">
            <Archive /> Archived cases
          </Link>
        </Button>
      </div>
      <div className="scroll-thin mb-4 flex gap-1.5 overflow-x-auto pb-1" role="group" aria-label="Filter cases">
        {filters.map((f) => (
          <button
            key={f.value || 'all'}
            type="button"
            aria-pressed={status === f.value}
            onClick={() => setStatus(f.value)}
            className={cn(
              'flex shrink-0 items-center gap-2 rounded-full border px-3 py-1.5 text-[13px] font-medium transition-colors',
              status === f.value ? 'border-brand bg-brand-soft text-brand-strong' : 'border-line bg-surface text-ink-2 hover:border-line-strong hover:text-ink',
            )}
          >
            {f.dot && <span className={cn('size-2 rounded-full', f.dot)} />}
            {f.label}
            <span className="tabular text-xs text-muted">{f.n}</span>
          </button>
        ))}
      </div>
      {error && <ErrorState message={error} onRetry={reload} />}
      {loading && !data && <LoadingBlock rows={5} />}
      {data && data.length === 0 && inShared && (
        <EmptyState icon={FolderOpen} title={q ? 'No matching cases' : 'No shared cases'}>
          Cases that their owners share with all verified investigators appear here. You can read them, but not change them.
        </EmptyState>
      )}
      {data && data.length === 0 && status !== 'shared' && (
        <EmptyState icon={FolderOpen} title={q ? 'No matching cases' : status ? `No ${CASE_STATUS[status].label.toLowerCase()} cases` : 'No cases yet'} action={<Button asChild size="sm"><Link to="/cases/new"><Plus /> Create a case</Link></Button>}>
          Cases group statements, evidence and analysis for one investigation.
        </EmptyState>
      )}
      {data && data.length > 0 && (
        <Card className="scroll-thin overflow-x-auto">
          <table className="w-full min-w-[760px] text-left text-[13px]">
            <thead className="border-b border-line bg-canvas text-xs text-muted">
              <tr>
                <th className="px-4 py-2.5 font-medium">Case</th>
                <th className="px-4 py-2.5 font-medium">Category</th>
                <th className="px-4 py-2.5 font-medium">Incident date</th>
                <th className="px-4 py-2.5 font-medium">Contents</th>
                <th className="px-4 py-2.5 font-medium">Findings</th>
                <th className="px-4 py-2.5 font-medium">Last opened</th>
                <th className="w-14" aria-label="Actions" />
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {data.map((c) => (
                <tr key={c.id} className={cn('border-l-4 hover:bg-canvas', CASE_STATUS[c.status]?.border)}>
                  <td className="px-4 py-3">
                    <Link to={`/cases/${c.id}`} className="block">
                      <div className="flex items-center gap-2">
                        <span className="whitespace-nowrap font-mono text-xs text-muted">{c.case_number}</span>
                        <CaseStatusBadge status={c.status} />
                        {c.is_urgent && <UrgentBadge />}
                        {c.is_synthetic && <SyntheticBadge />}
                        {c.my_role && c.my_role !== 'owner' && <Badge className={ROLE_INFO[c.my_role].tone}>{ROLE_INFO[c.my_role].label}</Badge>}
                      </div>
                      <div className="mt-0.5 font-semibold text-ink hover:text-brand">{c.title}</div>
                      {c.status === 'solved' && c.solved_at && <div className="mt-0.5 text-xs text-muted">Solved {formatDate(c.solved_at, c.timezone)}</div>}
                    </Link>
                  </td>
                  <td className="px-4 py-3 text-ink-2">{c.category}</td>
                  <td className="px-4 py-3 tabular text-ink-2">{formatDate(c.incident_date)}</td>
                  <td className="px-4 py-3 text-ink-2">
                    {count(c.stats.statements, 'statement')} · {count(c.stats.evidence_items, 'evidence item')} · {count(c.stats.claims, 'claim')}
                  </td>
                  <td className="px-4 py-3">
                    {c.stats.last_analysis_at ? (
                      c.stats.potential_contradictions ? (
                        <FindingStatusBadge status="potential_contradiction" />
                      ) : (
                        <span className="text-ink-2">{c.stats.findings} findings</span>
                      )
                    ) : (
                      <span className="text-faint">Not analysed</span>
                    )}
                  </td>
                  <td className="px-4 py-3 text-muted">{relativeTime(c.last_accessed_at)}</td>
                  <td className="py-3 pr-3 text-right">
                    {atLeast(c, 'editor') && !c.is_synthetic && c.status === 'solved' && (
                      <Button size="icon-sm" variant="ghost" title="Archive case" aria-label={`Archive ${c.case_number}`} onClick={() => setArchiving(c)}>
                        <Archive />
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
      {archiving && <ArchiveCaseDialog c={archiving} open onOpenChange={(o) => !o && setArchiving(null)} onDone={() => void reload()} />}
    </>
  )
}
