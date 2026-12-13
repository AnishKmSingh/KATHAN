import { FolderOpen, Plus, Search, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router'
import { EmptyState, ErrorState, FindingStatusBadge, LoadingBlock, PageHeader, SyntheticBadge } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Badge, Card, Input, NativeSelect } from '@/components/ui/primitives'
import { useApi } from '@/hooks/useApi'
import { atLeast, ROLE_INFO } from '@/lib/access'
import { api } from '@/lib/api'
import { count, formatDate, relativeTime } from '@/lib/format'
import { CASE_STATUS } from '@/lib/labels'
import type { CaseSummary } from '@/types/api'
import { DeleteCaseDialog } from './CaseDeletion'

export function CasesPage() {
  const [q, setQ] = useState('')
  const [status, setStatus] = useState('')
  const [deleting, setDeleting] = useState<CaseSummary | null>(null)
  const { data, error, loading, reload } = useApi(
    () => api.get<CaseSummary[]>('/cases', { params: { q: q || undefined, status: status || undefined } }).then((r) => r.data),
    [q, status],
  )

  return (
    <>
      <PageHeader
        title="Cases"
        description="Cases you own and cases other investigators have shared with you."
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
        <NativeSelect className="w-44" value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status filter">
          <option value="">All statuses</option>
          <option value="active">Active</option>
          <option value="under_review">Under review</option>
          <option value="closed">Closed</option>
        </NativeSelect>
        <Button asChild variant="ghost" className="sm:ml-auto">
          <Link to="/cases/deleted">
            <Trash2 /> Deleted cases
          </Link>
        </Button>
      </div>
      {error && <ErrorState message={error} onRetry={reload} />}
      {loading && !data && <LoadingBlock rows={5} />}
      {data && data.length === 0 && (
        <EmptyState icon={FolderOpen} title={q || status ? 'No matching cases' : 'No cases yet'} action={<Button asChild size="sm"><Link to="/cases/new"><Plus /> Create a case</Link></Button>}>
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
                <tr key={c.id} className="hover:bg-canvas">
                  <td className="px-4 py-3">
                    <Link to={`/cases/${c.id}`} className="block">
                      <div className="flex items-center gap-2">
                        <span className="whitespace-nowrap font-mono text-xs text-muted">{c.case_number}</span>
                        <Badge className={CASE_STATUS[c.status]?.tone}>{CASE_STATUS[c.status]?.label}</Badge>
                        {c.is_synthetic && <SyntheticBadge />}
                        {c.my_role && c.my_role !== 'owner' && <Badge className={ROLE_INFO[c.my_role].tone}>{ROLE_INFO[c.my_role].label}</Badge>}
                      </div>
                      <div className="mt-0.5 font-semibold text-ink hover:text-brand">{c.title}</div>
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
                    {atLeast(c, 'owner') && c.status === 'closed' && (
                      <Button size="icon-sm" variant="ghost" title="Delete case" aria-label={`Delete ${c.case_number}`} onClick={() => setDeleting(c)}>
                        <Trash2 />
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
      {deleting && (
        <DeleteCaseDialog
          c={deleting}
          mode="delete"
          open
          onOpenChange={(o) => !o && setDeleting(null)}
          onDone={() => {
            setDeleting(null)
            void reload()
          }}
        />
      )}
    </>
  )
}
