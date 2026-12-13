import { Play, ScanSearch, SlidersHorizontal } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Link, useSearchParams } from 'react-router'
import { toast } from 'sonner'
import { EmptyState, ErrorState, FindingStatusBadge, LoadingBlock, PageHeader, ReviewBadge, Spinner } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogFooter } from '@/components/ui/dialog'
import { Card, Field, Input, NativeSelect } from '@/components/ui/primitives'
import { useCase } from '@/features/cases/CaseLayout'
import { useAction, useApi } from '@/hooks/useApi'
import { atLeast } from '@/lib/access'
import { api, errorMessage } from '@/lib/api'
import { formatDateTime, relativeTime } from '@/lib/format'
import { FINDING_STATUS, REVIEW_STATUS } from '@/lib/labels'
import { cn } from '@/lib/utils'
import type { AnalysisOverview, CorrelationParams, Finding, FindingStatus } from '@/types/api'
import { FindingView } from './FindingView'

function ParamsDialog({ params, setParams }: { params: CorrelationParams; setParams: (p: CorrelationParams) => void }) {
  const [open, setOpen] = useState(false)
  const [draft, setDraft] = useState(params)
  const set = (k: keyof CorrelationParams) => (e: { target: { value: string } }) => setDraft((d) => ({ ...d, [k]: Number(e.target.value) }))
  const submit = (e: FormEvent) => {
    e.preventDefault()
    setParams(draft)
    setOpen(false)
  }
  return (
    <Dialog open={open} onOpenChange={(o) => { setOpen(o); if (o) setDraft(params) }}>
      <Button variant="secondary" onClick={() => setOpen(true)}>
        <SlidersHorizontal /> Tolerances
      </Button>
      <DialogContent title="Correlation tolerances" description="Analytical assumptions used by the deterministic rules. They are recorded with every run and shown in the report.">
        <form onSubmit={submit} className="grid gap-4 sm:grid-cols-2">
          <Field label="Exact time tolerance (min)" hint="For claims with a precise time">
            <Input type="number" min={0} max={180} value={draft.exact_tolerance_minutes} onChange={set('exact_tolerance_minutes')} />
          </Field>
          <Field label="Approximate time tolerance (min)" hint="For “around / approximately”">
            <Input type="number" min={1} max={360} value={draft.approximate_tolerance_minutes} onChange={set('approximate_tolerance_minutes')} />
          </Field>
          <Field label="Open window (hours)" hint="For “after X” / “before X” claims">
            <Input type="number" min={1} max={72} value={draft.open_window_hours} onChange={set('open_window_hours')} />
          </Field>
          <Field label="Location radius (m)" hint="Minimum distance treated as “at the place”">
            <Input type="number" min={10} max={20000} value={draft.location_radius_m} onChange={set('location_radius_m')} />
          </Field>
          <div className="sm:col-span-2">
            <DialogFooter>
              <Button type="submit">Use these tolerances</Button>
            </DialogFooter>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  )
}

function FindingListItem({ f, active, onClick, showCase }: { f: Finding; active: boolean; onClick: () => void; showCase?: boolean }) {
  return (
    <button
      onClick={onClick}
      className={cn(
        'w-full rounded-lg border px-3 py-2.5 text-left transition-colors',
        active ? 'border-brand/40 bg-surface shadow-card ring-1 ring-brand/20' : 'border-transparent hover:bg-surface',
      )}
    >
      <div className="flex items-center justify-between gap-2">
        <span className="font-mono text-[11px] text-muted">
          {showCase ? `${f.case_number} · ` : ''}
          {f.finding_code} · {f.claim.claim_code}
        </span>
        <span className={cn('size-2 rounded-full', FINDING_STATUS[f.status].dot)} />
      </div>
      <p className="mt-1 line-clamp-2 text-[13px] font-medium leading-snug text-ink">{f.claim.normalized_claim}</p>
      <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
        <FindingStatusBadge status={f.status} />
        {f.review_status !== 'pending' && <ReviewBadge status={f.review_status} />}
      </div>
    </button>
  )
}

export function AnalysisTab() {
  const { caseData: c, reloadCase } = useCase()
  const canAnalyse = atLeast(c, 'analyst')
  const [search, setSearch] = useSearchParams()
  const { data, error, loading, reload, setData } = useApi(() => api.get<AnalysisOverview>(`/cases/${c.id}/analysis`).then((r) => r.data), [c.id])
  const defaults = useApi(() => api.get<CorrelationParams>('/analysis/defaults').then((r) => r.data))
  const [params, setParams] = useState<CorrelationParams | null>(null)
  const [statusFilter, setStatusFilter] = useState<FindingStatus | ''>('')
  const runner = useAction()
  const effective = params ?? data?.run?.parameters ?? defaults.data

  const run = () =>
    runner.run(async () => {
      try {
        const { data: result } = await api.post<AnalysisOverview>(`/cases/${c.id}/analysis/run`, effective)
        setData(result)
        const s = result.run?.summary ?? {}
        toast.success(`Analysis complete: ${s.potential_contradiction ?? 0} potential contradiction(s), ${s.consistent ?? 0} consistent`)
        void reloadCase()
      } catch (e) {
        toast.error(errorMessage(e))
      }
    })

  const findings = (data?.findings ?? []).filter((f) => !statusFilter || f.status === statusFilter)
  const selectedId = search.get('finding') ?? findings[0]?.id
  const selected = data?.findings.find((f) => f.id === selectedId) ?? findings[0]
  const replace = (updated: Finding) => setData((d) => (d ? { ...d, findings: d.findings.map((f) => (f.id === updated.id ? updated : f)) } : d))

  return (
    <div>
      <Card className="mb-5 flex flex-wrap items-center justify-between gap-4 px-4 py-3">
        <div className="min-w-0">
          <p className="text-sm font-semibold text-ink">Deterministic correlation engine</p>
          <p className="text-xs text-muted">
            {data?.run
              ? `Last run ${relativeTime(data.run.created_at)} (${formatDateTime(data.run.created_at, c.timezone)}) by ${data.run.triggered_by_name ?? '—'} · ${data.run.claims_analyzed} claims × ${data.run.records_considered} records · engine ${data.run.engine_version}`
              : 'Not run yet. Compares every non-rejected claim with timed evidence records using transparent rules — no AI judgement.'}
          </p>
          {effective && (
            <p className="mt-1 text-[11px] text-faint">
              Tolerances: exact ±{effective.exact_tolerance_minutes} min · approximate ±{effective.approximate_tolerance_minutes} min · open window {effective.open_window_hours} h · radius {effective.location_radius_m} m
            </p>
          )}
        </div>
        {canAnalyse && <div className="flex gap-2">
          {effective && <ParamsDialog params={effective} setParams={setParams} />}
          <Button onClick={() => void run()} disabled={runner.busy || !effective || c.stats.claims === 0}>
            {runner.busy ? <Spinner /> : <Play />} {data?.run ? 'Re-run analysis' : 'Run correlation engine'}
          </Button>
        </div>}
      </Card>

      {error && <ErrorState message={error} onRetry={reload} />}
      {loading && !data && <LoadingBlock rows={6} />}
      {data && !data.run && (
        <EmptyState icon={ScanSearch} title={!canAnalyse ? 'Not analysed yet' : c.stats.claims ? 'Ready to analyse' : 'Extract claims first'}>
          {!canAnalyse
            ? 'An Analyst, Editor or the owner of this case can run the analysis.'
            : c.stats.claims
            ? `${c.stats.claims} claims and ${c.stats.evidence_records} evidence records are available. Run the correlation engine to produce explainable findings.`
            : 'Analysis compares extracted claims with evidence. Add a statement and extract its claims to begin.'}
        </EmptyState>
      )}
      {data?.run && (
        <>
          <div className="mb-4 flex flex-wrap gap-2">
            <button
              onClick={() => setStatusFilter('')}
              className={cn('rounded-full border px-3 py-1 text-xs font-medium', !statusFilter ? 'border-ink bg-ink text-white' : 'border-line bg-surface text-ink-2')}
            >
              All {data.findings.length}
            </button>
            {(Object.keys(FINDING_STATUS) as FindingStatus[]).map((s) => (
              <button
                key={s}
                onClick={() => setStatusFilter(s)}
                className={cn(
                  'flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium',
                  statusFilter === s ? 'border-ink bg-ink text-white' : 'border-line bg-surface text-ink-2',
                )}
              >
                <span className={cn('size-2 rounded-full', FINDING_STATUS[s].dot)} />
                {FINDING_STATUS[s].label} {data.run?.summary[s] ?? 0}
              </button>
            ))}
          </div>
          <div className="grid grid-cols-[minmax(0,1fr)] gap-6 xl:grid-cols-[300px_minmax(0,1fr)]">
            <div className="space-y-1.5">
              {findings.map((f) => (
                <FindingListItem key={f.id} f={f} active={f.id === selected?.id} onClick={() => setSearch({ finding: f.id }, { replace: true })} />
              ))}
              {findings.length === 0 && <p className="px-2 text-[13px] text-muted">No findings with this status.</p>}
            </div>
            {selected && <FindingView key={selected.id} finding={selected} canReview={canAnalyse} onChanged={(f) => { replace(f); void reloadCase() }} />}
          </div>
        </>
      )}
    </div>
  )
}

export function AnalysisPage() {
  const [review, setReview] = useState('pending')
  const [status, setStatus] = useState('')
  const { data, error, loading, reload } = useApi(
    () => api.get<Finding[]>('/findings', { params: { review_status: review || undefined, status: status || undefined } }).then((r) => r.data),
    [review, status],
  )
  return (
    <>
      <PageHeader title="Analysis & Findings" description="Findings from the latest analysis run of each of your cases, ordered with potential contradictions first." />
      <div className="mb-4 flex flex-wrap gap-2">
        <NativeSelect className="w-56" value={review} onChange={(e) => setReview(e.target.value)} aria-label="Review status">
          <option value="">Any review state</option>
          {Object.entries(REVIEW_STATUS).map(([k, v]) => (
            <option key={k} value={k}>
              {v.label}
            </option>
          ))}
        </NativeSelect>
        <NativeSelect className="w-56" value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Finding status">
          <option value="">Any finding status</option>
          {Object.entries(FINDING_STATUS).map(([k, v]) => (
            <option key={k} value={k}>
              {v.label}
            </option>
          ))}
        </NativeSelect>
      </div>
      {error && <ErrorState message={error} onRetry={reload} />}
      {loading && !data && <LoadingBlock />}
      {data && data.length === 0 && <EmptyState icon={ScanSearch} title="Nothing in this queue">Open a case and run the correlation engine to produce findings.</EmptyState>}
      {data && data.length > 0 && (
        <Card className="divide-y divide-line">
          {data.map((f) => (
            <Link key={f.id} to={`/cases/${f.case_id}/analysis?finding=${f.id}`} className="flex flex-wrap items-start gap-x-4 gap-y-2 px-4 py-3.5 hover:bg-canvas sm:flex-nowrap">
              <div className="w-full shrink-0 sm:w-40">
                <p className="font-mono text-xs text-muted">
                  {f.case_number} · {f.finding_code}
                </p>
                <p className="mt-0.5 truncate text-xs text-muted">{f.case_title}</p>
              </div>
              <div className="min-w-0 flex-1 basis-full sm:basis-0">
                <p className="text-[13.5px] font-medium text-ink">{f.claim.normalized_claim}</p>
                <p className="mt-0.5 line-clamp-1 text-xs text-muted">{f.title}</p>
              </div>
              <div className="flex shrink-0 gap-1.5 sm:flex-col sm:items-end sm:gap-1">
                <FindingStatusBadge status={f.status} />
                <ReviewBadge status={f.review_status} />
              </div>
            </Link>
          ))}
        </Card>
      )}
    </>
  )
}
