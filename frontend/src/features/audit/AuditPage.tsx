import {
  Download,
  Eye,
  FilePlus2,
  FileText,
  FolderPlus,
  History,
  KeyRound,
  ListChecks,
  LogIn,
  LogOut,
  Pencil,
  Play,
  Replace,
  Scale,
  Search,
  ShieldCheck,
  Trash2,
  Upload,
  UserSearch,
  Cctv,
  type LucideIcon,
} from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router'
import { EmptyState, ErrorState, LoadingBlock, PageHeader } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Card, Input, NativeSelect } from '@/components/ui/primitives'
import { useCase } from '@/features/cases/CaseLayout'
import { useApi } from '@/hooks/useApi'
import { api } from '@/lib/api'
import { formatDateTime, relativeTime } from '@/lib/format'
import type { AuditEntry } from '@/types/api'

/** The case in these entries no longer exists, so there is nothing to link to. */
const GONE = ['case.deleted', 'case.erased', 'case.files_left']

const ACTION_ICON: Record<string, LucideIcon> = {
  case: FolderPlus,
  statement: FilePlus2,
  evidence: Upload,
  claims: ListChecks,
  claim: Pencil,
  analysis: Play,
  finding: Scale,
  report: FileText,
  person: Pencil,
  location: Pencil,
  access: KeyRound,
  cross_case: UserSearch,
  video: Cctv,
}

const ACTION_GROUPS = [
  ['', 'All actions'],
  ['case', 'Case'],
  ['statement', 'Statements'],
  ['evidence', 'Evidence'],
  ['claims', 'Claim extraction'],
  ['claim', 'Claim review'],
  ['analysis', 'Analysis'],
  ['finding', 'Finding review'],
  ['report', 'Reports'],
  ['access', 'Access'],
  ['cross_case', 'Search across cases'],
  ['video', 'AI video intelligence'],
  ['user', 'Sign-in'],
]

export function ActivityList({ entries, showCase, tz = 'Asia/Kolkata' }: { entries: AuditEntry[]; showCase?: boolean; tz?: string }) {
  if (entries.length === 0) return <p className="px-4 py-6 text-center text-[13px] text-muted">No activity recorded yet.</p>
  return (
    <ol className="divide-y divide-line">
      {entries.map((e) => {
        const group = e.action.split('.')[0]
        const Icon = GONE.includes(e.action) ? Trash2 : e.action === 'evidence.integrity_checked' ? ShieldCheck : e.action === 'evidence.edited' ? Pencil : e.action === 'evidence.superseded' ? Replace : e.action === 'evidence.viewed' ? Eye : e.action === 'evidence.downloaded' ? Download : e.action === 'user.login' ? LogIn : e.action === 'user.logout' ? LogOut : ACTION_ICON[group] ?? History
        return (
          <li key={e.id} className="flex items-start gap-3 px-4 py-2.5">
            <div className="mt-0.5 rounded-md bg-subtle p-1.5 text-muted">
              <Icon className="size-3.5" />
            </div>
            <div className="min-w-0 flex-1">
              <p className="text-[13px] text-ink">{e.summary}</p>
              <p className="mt-0.5 text-xs text-muted">
                {e.actor_name} · <span className="font-mono">{e.action}</span>
                {showCase && e.case_number && (
                  <>
                    {' · '}
                    {GONE.includes(e.action) ? (
                      <span className="font-mono">{e.case_number}</span>
                    ) : (
                      <Link to={`/cases/${e.case_id}`} className="font-mono hover:text-brand">
                        {e.case_number}
                      </Link>
                    )}
                  </>
                )}
              </p>
            </div>
            <time className="shrink-0 text-right text-xs tabular text-muted" title={formatDateTime(e.created_at, tz, { seconds: true })}>
              {relativeTime(e.created_at)}
              <span className="block text-faint">{formatDateTime(e.created_at, tz)}</span>
            </time>
          </li>
        )
      })}
    </ol>
  )
}

function AuditBrowser({ caseId, tz }: { caseId?: string; tz?: string }) {
  const [action, setAction] = useState('')
  const [q, setQ] = useState('')
  const [limit, setLimit] = useState(50)
  const { data, error, loading, reload } = useApi(
    () => api.get<{ total: number; items: AuditEntry[] }>('/audit', { params: { case_id: caseId, action: action || undefined, q: q || undefined, limit } }).then((r) => r.data),
    [caseId, action, q, limit],
  )
  return (
    <>
      <div className="mb-4 flex flex-wrap gap-2">
        <div className="relative w-full max-w-sm">
          <Search className="pointer-events-none absolute left-3 top-2.5 size-4 text-faint" />
          <Input className="pl-9" placeholder="Search activity or person" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        <NativeSelect className="w-52" value={action} onChange={(e) => setAction(e.target.value)} aria-label="Action">
          {ACTION_GROUPS.map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
        </NativeSelect>
      </div>
      {error && <ErrorState message={error} onRetry={reload} />}
      {loading && !data && <LoadingBlock />}
      {data && data.items.length === 0 && <EmptyState icon={History} title="No matching activity" />}
      {data && data.items.length > 0 && (
        <Card>
          <ActivityList entries={data.items} showCase={!caseId} tz={tz} />
          <div className="flex items-center justify-between border-t border-line px-4 py-2.5 text-xs text-muted">
            Showing {data.items.length} of {data.total}
            {data.total > data.items.length && (
              <Button size="xs" variant="secondary" onClick={() => setLimit((l) => l + 50)}>
                Load more
              </Button>
            )}
          </div>
        </Card>
      )}
    </>
  )
}

export function AuditPage() {
  return (
    <>
      <PageHeader title="Audit Log" description="Append-only record of activity in your cases, including changes to access, and of your own sign-ins." />
      <AuditBrowser />
    </>
  )
}

export function ActivityTab() {
  const { caseData: c } = useCase()
  return <AuditBrowser caseId={c.id} tz={c.timezone} />
}
