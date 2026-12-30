import { Suspense, useEffect, useRef } from 'react'
import { NavLink, Outlet, useLocation, useOutletContext, useParams } from 'react-router'
import { CaseStatusBadge, ErrorState, LoadingBlock, PageHeader, SyntheticBanner, UrgentBadge } from '@/components/common'
import { Badge } from '@/components/ui/primitives'
import { useApi } from '@/hooks/useApi'
import { ROLE_INFO } from '@/lib/access'
import { api } from '@/lib/api'
import { formatDate, tzAbbrev } from '@/lib/format'
import { cn } from '@/lib/utils'
import type { CaseDetail } from '@/types/api'

export interface CaseContext {
  caseData: CaseDetail
  reloadCase: () => Promise<void>
}

// eslint-disable-next-line react-refresh/only-export-components
export function useCase() {
  return useOutletContext<CaseContext>()
}

export function CaseLayout() {
  const { caseId } = useParams()
  const { data, error, loading, reload } = useApi(() => api.get<CaseDetail>(`/cases/${caseId}`).then((r) => r.data), [caseId])

  // On narrow screens the tab bar scrolls; keep the current tab visible.
  const { pathname } = useLocation()
  const tabsRef = useRef<HTMLElement>(null)
  const loaded = !!data
  useEffect(() => {
    const bar = tabsRef.current
    const tab = bar?.querySelector<HTMLElement>('[aria-current=page]')
    if (bar && tab) bar.scrollLeft = tab.offsetLeft - bar.offsetLeft - 24
  }, [pathname, loaded])

  if (error) return <ErrorState message={error} onRetry={reload} />
  if (loading && !data) return <LoadingBlock rows={8} />
  if (!data) return null
  const s = data.stats

  const tabs = [
    { to: 'overview', label: 'Overview' },
    { to: 'statements', label: 'Statements', count: s.statements },
    { to: 'evidence', label: 'Evidence', count: s.evidence_items },
    { to: 'claims', label: 'Claims', count: s.claims },
    { to: 'analysis', label: 'Analysis', count: s.potential_contradictions || undefined, warn: s.potential_contradictions > 0 },
    { to: 'gaps', label: 'Gaps & Tasks', count: s.gaps_active || undefined },
    { to: 'timeline', label: 'Timeline' },
    { to: 'ask', label: 'Ask KATHAN' },
    { to: 'network', label: 'Evidence Map' },
    { to: 'reports', label: 'Reports', count: s.reports || undefined },
    { to: 'activity', label: 'Activity' },
    { to: 'access', label: data.my_role === 'owner' ? 'Manage access' : 'Access' },
  ]

  return (
    <div>
      {data.is_synthetic && (
        <div className="mb-4">
          <SyntheticBanner />
        </div>
      )}
      <PageHeader
        crumbs={[{ label: 'Cases', to: '/cases' }, ...(data.status === 'archived' ? [{ label: 'Archived cases', to: '/cases/archived' }] : []), { label: data.case_number }]}
        title={
          <span className="flex flex-wrap items-center gap-3">
            {data.title}
            <CaseStatusBadge status={data.status} className="text-xs" />
            {data.is_urgent && <UrgentBadge className="text-xs" />}
            {data.my_role && <Badge className={cn('text-xs', ROLE_INFO[data.my_role].tone)}>Your role: {ROLE_INFO[data.my_role].label}</Badge>}
          </span>
        }
        description={
          <span className="tabular">
            <span className="font-mono">{data.case_number}</span> · {data.category} · Incident {formatDate(data.incident_date)} · Times shown in{' '}
            {data.timezone} ({tzAbbrev(data.timezone)})
            {(data.status === 'solved' || data.status === 'archived') && data.solved_at && <> · Solved {formatDate(data.solved_at, data.timezone)}</>}
          </span>
        }
      />
      <nav ref={tabsRef} className="scroll-thin -mt-2 mb-7 flex gap-1 overflow-x-auto border-b border-line" aria-label="Case sections">
        {tabs.map((t) => (
          <NavLink
            key={t.to}
            to={t.to}
            className={({ isActive }) =>
              cn(
                '-mb-px flex items-center gap-1.5 whitespace-nowrap border-b-2 px-3 py-2.5 text-[13.5px] font-medium transition-colors',
                isActive ? 'border-brand text-ink' : 'border-transparent text-muted hover:text-ink',
              )
            }
          >
            {t.label}
            {t.count !== undefined && (
              <span className={cn('rounded px-1.5 text-[11px] tabular', t.warn ? 'bg-warn-soft text-warn' : 'bg-subtle text-muted')}>{t.count}</span>
            )}
          </NavLink>
        ))}
      </nav>
      <Suspense fallback={<LoadingBlock rows={6} />}>
        <Outlet context={{ caseData: data, reloadCase: reload } satisfies CaseContext} />
      </Suspense>
    </div>
  )
}
