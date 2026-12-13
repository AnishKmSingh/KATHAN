import { Download, FileText, ShieldCheck } from 'lucide-react'
import { toast } from 'sonner'
import { EmptyState, ErrorState, LoadingBlock, PageHeader, Spinner } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Card, CardHeader } from '@/components/ui/primitives'
import { useCase } from '@/features/cases/CaseLayout'
import { useAction, useApi } from '@/hooks/useApi'
import { atLeast } from '@/lib/access'
import { api, downloadFile, errorMessage } from '@/lib/api'
import { formatBytes, formatDateTime } from '@/lib/format'
import type { Report } from '@/types/api'

const CONTENTS = [
  'Case overview & metadata',
  'People and entities',
  'Statement inventory (with file hashes)',
  'Extracted claims (method labelled)',
  'Evidence inventory',
  'Correlation findings',
  'Potential inconsistencies in detail',
  'Chronological timeline',
  'Evidence relationship summary',
  'Limitations and uncertainties',
  'Investigator review notes',
  'Audit activity',
]

function ReportList({ reports, tz, showCase }: { reports: Report[]; tz: string; showCase?: boolean }) {
  return (
    <ul className="divide-y divide-line">
      {reports.map((r) => (
        <li key={r.id} className="flex items-center gap-4 px-4 py-3">
          <div className="rounded-md bg-brand-soft p-2 text-brand">
            <FileText className="size-4" />
          </div>
          <div className="min-w-0 flex-1">
            <p className="text-[13.5px] font-semibold text-ink">
              {showCase && <span className="font-mono text-xs font-normal text-muted">{r.case_number} · </span>}
              {r.report_code}
              {showCase && <span className="font-normal text-ink-2"> — {r.case_title}</span>}
            </p>
            <p className="mt-0.5 text-xs text-muted">
              {formatDateTime(r.created_at, tz)} by {r.generated_by_name ?? '—'} · {formatBytes(r.file_size)} · SHA-256 <span className="font-mono">{r.sha256.slice(0, 12)}…</span>
            </p>
          </div>
          <Button size="sm" variant="secondary" onClick={() => void downloadFile(`/reports/${r.id}/download`, `${r.report_code}.pdf`)}>
            <Download /> Download PDF
          </Button>
        </li>
      ))}
    </ul>
  )
}

export function ReportsTab() {
  const { caseData: c, reloadCase } = useCase()
  const { data, error, loading, reload } = useApi(() => api.get<Report[]>(`/cases/${c.id}/reports`).then((r) => r.data), [c.id])
  const { busy, run } = useAction()
  const generate = () =>
    run(async () => {
      try {
        const { data: r } = await api.post<Report>(`/cases/${c.id}/reports`)
        toast.success(`${r.report_code} generated`)
        await reload()
        void reloadCase()
        await downloadFile(`/reports/${r.id}/download`, `${r.report_code}.pdf`)
      } catch (e) {
        toast.error(errorMessage(e))
      }
    })
  return (
    <div className="grid gap-6 lg:grid-cols-[1fr_340px]">
      <Card>
        <CardHeader
          title="Generated reports"
          description="Each report is a snapshot of the case at generation time, stored with its own hash."
          action={
            atLeast(c, 'analyst') && (
              <Button onClick={() => void generate()} disabled={busy}>
                {busy ? <Spinner /> : <FileText />} Generate PDF report
              </Button>
            )
          }
        />
        {error && <div className="p-4"><ErrorState message={error} onRetry={reload} /></div>}
        {loading && !data && <div className="p-4"><LoadingBlock rows={2} /></div>}
        {data && data.length === 0 && <div className="p-4"><EmptyState icon={FileText} title="No reports yet">Generate a report once findings have been reviewed.</EmptyState></div>}
        {data && data.length > 0 && <ReportList reports={data} tz={c.timezone} />}
      </Card>
      <Card className="p-4">
        <p className="text-sm font-semibold text-ink">Report contents</p>
        <ol className="mt-2 space-y-1 text-[13px] text-ink-2">
          {CONTENTS.map((x, i) => (
            <li key={x}>
              <span className="mr-1.5 tabular text-faint">{i + 1}.</span>
              {x}
            </li>
          ))}
        </ol>
        <div className="mt-4 flex gap-2 rounded-md bg-canvas p-3 text-xs text-muted">
          <ShieldCheck className="size-4 shrink-0 text-brand" />
          Clearly separates source records from system interpretations. It is an investigation-support document, not a certified forensic report.
        </div>
      </Card>
    </div>
  )
}

export function ReportsPage() {
  const { data, error, loading, reload } = useApi(() => api.get<Report[]>('/reports').then((r) => r.data))
  return (
    <>
      <PageHeader title="Reports" description="Investigation-support reports of your cases. Generate new reports from a case’s Reports tab." />
      {error && <ErrorState message={error} onRetry={reload} />}
      {loading && !data && <LoadingBlock />}
      {data && data.length === 0 && <EmptyState icon={FileText} title="No reports generated yet">Open a case and generate a PDF report from its Reports tab.</EmptyState>}
      {data && data.length > 0 && (
        <Card>
          <ReportList reports={data} tz="Asia/Kolkata" showCase />
        </Card>
      )}
    </>
  )
}
