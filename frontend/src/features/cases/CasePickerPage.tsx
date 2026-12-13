import { FolderOpen } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router'
import { EmptyState, ErrorState, LoadingBlock, PageHeader } from '@/components/common'
import { NativeSelect } from '@/components/ui/primitives'
import { useApi } from '@/hooks/useApi'
import { api } from '@/lib/api'
import type { CaseSummary } from '@/types/api'

/** Global pages (Timeline, Evidence Map) that show one case at a time. */
export function CasePickerPage({
  title,
  description,
  tab,
  render,
}: {
  title: string
  description: string
  tab: string
  render: (c: CaseSummary) => ReactNode
}) {
  const [params, setParams] = useSearchParams()
  const { data, error, loading, reload } = useApi(() => api.get<CaseSummary[]>('/cases').then((r) => r.data))
  const sorted = [...(data ?? [])].sort((a, b) => (b.last_accessed_at ?? '').localeCompare(a.last_accessed_at ?? ''))
  const current = sorted.find((c) => c.id === params.get('case')) ?? sorted[0]

  return (
    <>
      <PageHeader
        title={title}
        description={description}
        actions={
          sorted.length > 0 && (
            <div className="flex flex-wrap items-center gap-3">
              <NativeSelect className="w-72 max-w-full" value={current?.id} onChange={(e) => setParams({ case: e.target.value })} aria-label="Case">
                {sorted.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.case_number} — {c.title}
                  </option>
                ))}
              </NativeSelect>
              {current && (
                <Link to={`/cases/${current.id}/${tab}`} className="whitespace-nowrap text-xs font-medium text-brand hover:underline">
                  Open in case →
                </Link>
              )}
            </div>
          )
        }
      />
      {error && <ErrorState message={error} onRetry={reload} />}
      {loading && !data && <LoadingBlock />}
      {data && data.length === 0 && <EmptyState icon={FolderOpen} title="No cases yet">Create a case first.</EmptyState>}
      {current && <div key={current.id}>{render(current)}</div>}
    </>
  )
}
