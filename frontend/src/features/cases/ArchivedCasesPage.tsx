import { Archive } from 'lucide-react'
import { Link } from 'react-router'
import { EmptyState, ErrorState, HoldBadge, LoadingBlock, PageHeader } from '@/components/common'
import { Card } from '@/components/ui/primitives'
import { useApi } from '@/hooks/useApi'
import { hasRole } from '@/lib/access'
import { api } from '@/lib/api'
import { count, formatDate } from '@/lib/format'
import type { CaseSummary } from '@/types/api'
import { RestoreCaseButton } from './CaseArchive'

export function ArchivedCasesPage() {
  const { data, error, loading, reload } = useApi(() => api.get<CaseSummary[]>('/cases', { params: { status: 'archived' } }).then((r) => r.data))
  return (
    <>
      <PageHeader
        crumbs={[{ label: 'Cases', to: '/cases' }, { label: 'Archived cases' }]}
        title="Archived cases"
        description="Solved cases that were put away. Every record is kept and can still be opened. Restore a case to change it."
      />
      {error && <ErrorState message={error} onRetry={reload} />}
      {loading && !data && <LoadingBlock rows={3} />}
      {data && data.length === 0 && (
        <EmptyState icon={Archive} title="No archived cases">
          When a solved case is archived, it is kept here with all its records.
        </EmptyState>
      )}
      {data && data.length > 0 && (
        <Card>
          <ul className="divide-y divide-line">
            {data.map((c) => (
              <li key={c.id} className="flex flex-wrap items-center justify-between gap-4 px-4 py-4">
                <Link to={`/cases/${c.id}`} className="group min-w-0 flex-1 basis-72">
                  <span className="flex items-center gap-2">
                    <span className="font-mono text-xs text-muted">{c.case_number}</span>
                    {c.hold_type && <HoldBadge type={c.hold_type} />}
                  </span>
                  <span className="mt-0.5 block font-semibold text-ink group-hover:text-brand">{c.title}</span>
                  <span className="mt-1 block text-[13px] text-ink-2">
                    {c.solved_at && <>Solved {formatDate(c.solved_at, c.timezone)} · </>}Archived {formatDate(c.status_changed_at, c.timezone)}
                  </span>
                  <span className="mt-0.5 block text-[13px] text-muted">
                    {count(c.stats.statements, 'statement')} · {count(c.stats.evidence_items, 'evidence item')} · {count(c.stats.claims, 'claim')} · {count(c.stats.reports, 'report')}
                  </span>
                </Link>
                {hasRole(c, 'editor') && <RestoreCaseButton c={c} onDone={() => void reload()} />}
              </li>
            ))}
          </ul>
        </Card>
      )}
    </>
  )
}
