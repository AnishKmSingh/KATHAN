import { AlertTriangle, Check, ChevronDown, FileText, Pencil, Play, RefreshCw, RotateCcw, ScrollText, SearchX, Sparkles, X } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router'
import { toast } from 'sonner'
import { EmptyState, ErrorState, LoadingBlock, Spinner } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Badge, Card } from '@/components/ui/primitives'
import { useCase } from '@/features/cases/CaseLayout'
import { EvidenceSheet, RecordSheet } from '@/features/evidence/components'
import { useAction, useApi } from '@/hooks/useApi'
import { atLeast } from '@/lib/access'
import { api, errorMessage, GAP_ANALYSIS_TIMEOUT } from '@/lib/api'
import { formatDateTime } from '@/lib/format'
import { FINDING_STATUS } from '@/lib/labels'
import { cn } from '@/lib/utils'
import type { Claim, EvidenceGap, GapPriority, GapRun, GapsOverview, GapStatus, GapType, PolicyAssessment, PolicyRequirementOut } from '@/types/api'
import { AddGapButton, GapFormDialog, NoteDialog, TaskCard, TasksTable, type Mutate } from './parts'

const STATUS: Record<GapStatus, { label: string; tone: string }> = {
  ai_suggested: { label: 'AI suggested', tone: 'bg-ai-soft text-ai' },
  open: { label: 'Open', tone: 'bg-info-soft text-info' },
  reassess: { label: 'Reassess: new evidence', tone: 'bg-warn-soft text-warn' },
  resolved: { label: 'Resolved', tone: 'bg-ok-soft text-ok' },
  rejected: { label: 'Rejected', tone: 'bg-subtle text-muted' },
}
const PRIORITY: Record<GapPriority, { label: string; tone: string }> = {
  high: { label: 'High', tone: 'text-danger' },
  medium: { label: 'Medium', tone: 'text-warn' },
  low: { label: 'Low', tone: 'text-muted' },
}
const TYPE: Record<GapType, string> = {
  contradiction: 'Contradiction needs more evidence',
  unsupported_claim: 'Unsupported or unverifiable claim',
  missing_information: 'Missing information',
  policy_requirement: 'Policy requirement',
}
const ASSESSMENT: Record<Exclude<PolicyAssessment, 'not_applicable'>, { label: string; tone: string; tip: string }> = {
  possible_violation: {
    label: 'Possible violation',
    tone: 'bg-warn-soft text-warn',
    tip: 'Evidence in the case indicates the requirement may not have been met. An investigator must confirm.',
  },
  compliance_unverifiable: {
    label: 'Compliance unverifiable',
    tone: 'bg-subtle text-ink-2',
    tip: 'Nothing in the case shows whether the requirement was met. This is not a finding that it was broken.',
  },
}

function StatusChip({ status }: { status: GapStatus }) {
  return <Badge className={STATUS[status].tone}>{STATUS[status].label}</Badge>
}

function SectionTitle({ children }: { children: ReactNode }) {
  return <p className="mb-2 text-[11.5px] font-semibold tracking-wide text-muted uppercase">{children}</p>
}

function countLine(g: EvidenceGap) {
  const parts: string[] = []
  if (g.claims.length) parts.push(`${g.claims.length} claim${g.claims.length === 1 ? '' : 's'}`)
  const evidence = g.records.length + g.items.length
  if (evidence) parts.push(`${evidence} evidence link${evidence === 1 ? '' : 's'}`)
  if (g.source_findings.length) parts.push(`${g.source_findings.length} finding${g.source_findings.length === 1 ? '' : 's'}`)
  if (g.requirements.length) parts.push(`${g.requirements.length} requirement${g.requirements.length === 1 ? '' : 's'}`)
  return parts.join(' · ')
}

function runLine(run: GapRun, tz: string) {
  const when = formatDateTime(run.created_at, tz)
  if (run.status === 'failed') return `Last analysis run #${run.run_number} on ${when} failed.`
  return (
    `Last analysis run #${run.run_number} on ${when}${run.triggered_by_name ? ` by ${run.triggered_by_name}` : ''}, ` +
    `after ${run.statements_count} statements, ${run.evidence_count} evidence files, ${run.claims_count} claims` +
    (run.requirements_count ? ` and ${run.requirements_count} policy requirements` : '') +
    `. ${run.gaps_created} new gap${run.gaps_created === 1 ? '' : 's'} suggested by ${run.provider}.`
  )
}

function Summary({ data }: { data: GapsOverview }) {
  const n = (v: number, word: string) => `${v} ${word}${v === 1 ? '' : 's'}`
  const waiting = data.counts.awaiting_review + data.counts.tasks_awaiting_review
  const cards: [string, string, string?][] = [
    ['Awaiting your review', `${n(data.counts.awaiting_review, 'gap')} · ${n(data.counts.tasks_awaiting_review, 'task')}`, waiting ? 'text-ai' : undefined],
    ['Open gaps', String(data.counts.open)],
    ['New evidence to reassess', String(data.counts.reassess), data.counts.reassess ? 'text-warn' : undefined],
    ['Resolved by investigator', String(data.counts.resolved)],
  ]
  return (
    <div className="mb-5 grid grid-cols-2 gap-3 lg:grid-cols-4">
      {cards.map(([label, value, tone]) => (
        <Card key={label} className="px-4 py-3.5">
          <p className="text-xs font-medium text-muted">{label}</p>
          <p className={cn('mt-1 text-[22px] leading-tight font-semibold tracking-tight tabular', tone ?? 'text-ink')}>{value}</p>
        </Card>
      ))}
    </div>
  )
}

function GapListItem({ g, active, onClick }: { g: EvidenceGap; active: boolean; onClick: () => void }) {
  return (
    <button
      onClick={onClick}
      className={cn(
        'w-full rounded-lg border bg-surface px-3.5 py-3 text-left transition-colors',
        active ? 'border-brand/50 bg-brand-soft/40 ring-1 ring-brand/30' : 'border-line hover:border-line-strong',
      )}
    >
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="font-mono text-[11px] text-muted">{g.gap_code}</span>
        <StatusChip status={g.status} />
        <span className={cn('text-[11.5px] font-medium', PRIORITY[g.priority].tone)}>{PRIORITY[g.priority].label}</span>
      </div>
      <p className="mt-1.5 text-[13.5px] leading-snug font-semibold text-ink">{g.title}</p>
      <p className="mt-1 text-xs text-muted">{countLine(g)}</p>
    </button>
  )
}

function Requirement({ r }: { r: PolicyRequirementOut }) {
  return (
    <div className="text-[13px]">
      <p className="text-muted">
        <span className="font-mono text-[11.5px]">{r.requirement_code}</span> · {r.evidence_code}
        {r.section ? ` · ${r.section}` : ''}
      </p>
      <p className="text-ink">{r.requirement}</p>
      <p className="mt-0.5 text-xs text-muted italic">“{r.source_quote}”</p>
    </div>
  )
}

interface DetailProps {
  g: EvidenceGap
  tz: string
  canEdit: boolean
  assignees: GapsOverview['assignees']
  mutate: Mutate
  onRecord: (id: string) => void
  onVideo: (id: string, at?: number) => void
}

function todayIn(tz: string) {
  return new Intl.DateTimeFormat('en-CA', { timeZone: tz, year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date())
}

function GapActions({ g, mutate }: { g: EvidenceGap; mutate: Mutate }) {
  const [dialog, setDialog] = useState<'edit' | 'reject' | 'approve' | null>(null)
  const review = (action: string, note = '', success?: string) => mutate(() => api.post<GapsOverview>(`/gaps/${g.id}/review`, { action, note }), success)
  return (
    <div className="flex flex-wrap gap-2">
      {g.status === 'ai_suggested' && (
        <Button size="sm" onClick={() => setDialog('approve')}>
          <Check /> Approve
        </Button>
      )}
      {g.status !== 'rejected' && (
        <Button size="sm" variant="secondary" onClick={() => setDialog('edit')}>
          <Pencil /> Edit
        </Button>
      )}
      {(g.status === 'ai_suggested' || g.status === 'open') && (
        <Button size="sm" variant="ghost" onClick={() => setDialog('reject')}>
          <X /> Reject
        </Button>
      )}
      {g.status === 'rejected' && (
        <Button size="sm" variant="secondary" onClick={() => void review('restore', '', `${g.gap_code} restored`)}>
          <RotateCcw /> Restore
        </Button>
      )}
      {dialog === 'edit' && (
        <GapFormDialog open onOpenChange={(o) => !o && setDialog(null)} gap={g} onSave={(body) => mutate(() => api.patch<GapsOverview>(`/gaps/${g.id}`, body), `${g.gap_code} updated`)} />
      )}
      <NoteDialog
        open={dialog === 'approve'}
        onOpenChange={(o) => !o && setDialog(null)}
        title={`Approve ${g.gap_code}`}
        description="The gap becomes Open and the AI suggests follow-up tasks for you to review. This can take a minute."
        required={false}
        confirm="Approve gap"
        onConfirm={(note) => review('approve', note, `${g.gap_code} approved`)}
      />
      <NoteDialog
        open={dialog === 'reject'}
        onOpenChange={(o) => !o && setDialog(null)}
        title={`Reject ${g.gap_code}`}
        description="Its suggested tasks are rejected with it. The gap is not suggested again; you can restore it later."
        required
        confirm="Reject gap"
        onConfirm={(note) => review('reject', note, `${g.gap_code} rejected`)}
      />
    </div>
  )
}

function TasksSection({ g, tz, canEdit, assignees, mutate }: DetailProps) {
  const generator = useAction()
  const open = g.status === 'open' || g.status === 'reassess'
  const generate = () => generator.run(() => mutate(() => api.post<GapsOverview>(`/gaps/${g.id}/tasks/generate`, undefined, { timeout: GAP_ANALYSIS_TIMEOUT }), 'Task suggestions updated'))
  const today = todayIn(tz)
  return (
    <div className="mt-5">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <SectionTitle>Follow-up tasks</SectionTitle>
        {canEdit && open && (
          <Button size="xs" variant="secondary" disabled={generator.busy} onClick={() => void generate()}>
            {generator.busy ? <Spinner /> : <Sparkles />} {g.tasks.length ? 'Suggest more tasks' : 'Generate tasks'}
          </Button>
        )}
      </div>
      {g.task_generation_status === 'failed' && (
        <div className="mb-3">
          <ErrorState message={`Task generation failed: ${g.task_generation_error ?? 'unknown error'}`} onRetry={canEdit && open ? () => void generate() : undefined} />
        </div>
      )}
      {g.tasks.length === 0 && g.task_generation_status !== 'failed' && (
        <p className="text-[13px] text-muted">{g.status === 'ai_suggested' ? 'Tasks are suggested once an investigator approves this gap.' : 'No tasks yet.'}</p>
      )}
      <div className="space-y-3">
        {g.tasks.map((t) => (
          <TaskCard key={t.id} task={t} canEdit={canEdit} gapOpen={open} assignees={assignees} today={today} mutate={mutate} />
        ))}
      </div>
      {g.task_generation_notes.length > 0 && (
        <p className="mt-2 text-xs text-muted">Not added from the last suggestion: {g.task_generation_notes.join(' ')}</p>
      )}
    </div>
  )
}

function GapDetail(props: DetailProps) {
  const { g, tz, canEdit, mutate, onRecord, onVideo } = props
  const evidenceCount = g.records.length + g.items.length + g.source_findings.length
  return (
    <Card className="min-w-0 px-5 py-4">
      {canEdit && (
        <div className="float-right ml-3">
          <GapActions g={g} mutate={mutate} />
        </div>
      )}
      <div className="flex flex-wrap items-center gap-1.5 text-xs text-muted">
        <span className="font-mono">{g.gap_code}</span>
        <span>·</span>
        <span>{g.source === 'ai' ? `Generated by ${g.provider ?? 'AI'}${g.run_number ? `, run #${g.run_number}` : ''}` : 'Added by an investigator'}</span>
        <StatusChip status={g.status} />
        <span className={cn('font-medium', PRIORITY[g.priority].tone)}>{PRIORITY[g.priority].label} priority</span>
      </div>
      <h2 className="mt-1.5 text-lg leading-snug font-semibold text-ink">{g.title}</h2>
      <div className="mt-1.5 flex flex-wrap gap-1.5">
        <Badge className="bg-subtle text-ink-2">{TYPE[g.gap_type]}</Badge>
        {g.policy_assessment !== 'not_applicable' && (
          <Badge className={ASSESSMENT[g.policy_assessment].tone} title={ASSESSMENT[g.policy_assessment].tip}>
            {ASSESSMENT[g.policy_assessment].label}
          </Badge>
        )}
      </div>

      <div className="mt-5">
        <SectionTitle>Why this gap was identified</SectionTitle>
        <p className="text-[14px] leading-relaxed text-ink">{g.reason}</p>
        {g.description && <p className="mt-2 text-[13.5px] leading-relaxed text-ink-2">{g.description}</p>}
        <p className="mt-2 text-xs text-muted">A missing record is not proof that an event did not happen.</p>
        {g.policy_assessment !== 'not_applicable' && <p className="mt-1 text-xs text-muted">{ASSESSMENT[g.policy_assessment].tip}</p>}
      </div>

      <div className="mt-5 grid gap-3 lg:grid-cols-2">
        <div className="rounded-lg border border-line px-4 py-3">
          <SectionTitle>Linked claims</SectionTitle>
          {g.claims.length === 0 && <p className="text-[13px] text-muted">None</p>}
          <div className="space-y-2.5">
            {g.claims.map((c) => (
              <div key={c.id} className="text-[13px]">
                <p className="text-muted">
                  <span className="font-mono text-[11.5px]">{c.claim_code}</span> · {c.speaker}
                  {c.paragraph ? `, para ${c.paragraph}` : ''} ·{' '}
                  <Link className="underline decoration-line-strong underline-offset-2 hover:text-brand" to={`../statements?id=${c.statement_id}`}>
                    {c.statement_title}
                  </Link>
                </p>
                <p className="text-ink">“{c.original_sentence}”</p>
              </div>
            ))}
          </div>
        </div>
        <div className="rounded-lg border border-line px-4 py-3">
          <SectionTitle>Linked findings and evidence</SectionTitle>
          {evidenceCount === 0 && <p className="text-[13px] text-muted">None</p>}
          <div className="space-y-2.5">
            {g.source_findings.map((f) => (
              <div key={f.code} className="text-[13px]">
                <p className="text-muted">
                  <span className="font-mono text-[11.5px]">{f.code}</span> · {FINDING_STATUS[f.status]?.label ?? f.status}
                  {g.run_number ? ` (gap run #${g.run_number})` : ''}
                </p>
                <p className="text-ink">{f.title}</p>
              </div>
            ))}
            {g.records.map((r) => (
              <div key={r.id} className="text-[13px]">
                <p className="text-muted">
                  <span className="font-mono text-[11.5px]">
                    {r.evidence_code} · row {r.row_index}
                  </span>
                  {r.timestamp ? ` · ${formatDateTime(r.timestamp, tz, { seconds: true })}` : ''}
                </p>
                <p className="text-ink">{r.summary}</p>
                <div className="mt-0.5 flex gap-3 text-xs">
                  {r.video_item_id && (
                    <button className="text-brand underline underline-offset-2" onClick={() => onVideo(r.video_item_id!, r.video_offset_seconds ?? undefined)}>
                      View clip
                    </button>
                  )}
                  <button className="text-brand underline underline-offset-2" onClick={() => onRecord(r.id)}>
                    View record
                  </button>
                </div>
              </div>
            ))}
            {g.items.map((i) => (
              <div key={i.id} className="text-[13px]">
                <p className="text-muted">
                  <span className="font-mono text-[11.5px]">{i.evidence_code}</span> · evidence file
                </p>
                <button className="text-left text-ink underline decoration-line-strong underline-offset-2 hover:text-brand" onClick={() => onVideo(i.id)}>
                  {i.title}
                </button>
              </div>
            ))}
          </div>
        </div>
      </div>

      {g.requirements.length > 0 && (
        <div className="mt-3 rounded-lg border border-line px-4 py-3">
          <SectionTitle>Policy requirements</SectionTitle>
          <div className="space-y-2.5">
            {g.requirements.map((r) => (
              <Requirement key={r.id} r={r} />
            ))}
          </div>
        </div>
      )}

      {g.suggested_evidence && (
        <div className="mt-3 rounded-lg bg-canvas px-4 py-3">
          <SectionTitle>Suggested evidence</SectionTitle>
          <p className="text-[13.5px] text-ink">{g.suggested_evidence}</p>
        </div>
      )}

      <TasksSection {...props} />

      <div className="mt-5">
        <SectionTitle>History</SectionTitle>
        <div className="space-y-1.5">
          {g.events.map((e) => (
            <div key={e.id} className="grid grid-cols-[130px_minmax(0,1fr)] gap-3 text-[13px]">
              <span className="text-muted">{formatDateTime(e.created_at, tz)}</span>
              <span className="text-ink">{e.summary}</span>
            </div>
          ))}
        </div>
      </div>
    </Card>
  )
}

function Collapsible({ title, icon: Icon, children }: { title: string; icon: typeof FileText; children: ReactNode }) {
  const [open, setOpen] = useState(false)
  return (
    <Card className="mt-4">
      <button className="flex w-full items-center gap-2 px-4 py-3 text-left text-[13px] font-medium text-ink" onClick={() => setOpen(!open)}>
        <Icon className="size-4 text-muted" /> {title}
        <ChevronDown className={cn('ml-auto size-4 text-muted transition-transform', open && 'rotate-180')} />
      </button>
      {open && <div className="border-t border-line px-4 py-3">{children}</div>}
    </Card>
  )
}

export function GapsTab() {
  const { caseData: c, reloadCase } = useCase()
  const canRun = atLeast(c, 'analyst')
  const [search, setSearch] = useSearchParams()
  const { data, error, loading, reload, setData } = useApi(() => api.get<GapsOverview>(`/cases/${c.id}/gaps`).then((r) => r.data), [c.id])
  const runner = useAction()
  const [runError, setRunError] = useState<string | null>(null)
  const [recordId, setRecordId] = useState<string | null>(null)
  const [video, setVideo] = useState<{ id: string; at?: number } | null>(null)
  const [adding, setAdding] = useState(false)
  const [claims, setClaims] = useState<Claim[] | undefined>()
  const canEdit = canRun

  const mutate: Mutate = async (request, success) => {
    try {
      const { data: result } = await request()
      setData(result)
      if (success) toast.success(success)
      void reloadCase()
      return true
    } catch (e) {
      toast.error(errorMessage(e))
      void reload()
      return false
    }
  }
  const openAdd = () => {
    setAdding(true)
    if (!claims) void api.get<Claim[]>(`/cases/${c.id}/claims`).then((r) => setClaims(r.data.filter((x) => x.review_status !== 'rejected')))
  }

  const analyse = () =>
    runner.run(async () => {
      setRunError(null)
      try {
        const { data: result } = await api.post<GapsOverview>(`/cases/${c.id}/gaps/analyze`, undefined, { timeout: GAP_ANALYSIS_TIMEOUT })
        setData(result)
        const n = result.last_run?.gaps_created ?? 0
        toast.success(n ? `${n} new gap${n === 1 ? '' : 's'} suggested. Review each one.` : 'Analysis complete. No new gaps were suggested.')
      } catch (e) {
        setRunError(errorMessage(e))
        void reload() // shows the failed run
      } finally {
        void reloadCase()
      }
    })

  const gaps = data?.gaps ?? []
  const selected = gaps.find((g) => g.id === search.get('gap')) ?? gaps[0]
  const run = data?.last_run
  const tz = c.timezone

  return (
    <div>
      <div className="mb-5 flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0 max-w-3xl">
          <h2 className="text-lg font-semibold text-ink">Evidence gaps and follow-up tasks</h2>
          <p className="mt-0.5 text-[13px] text-muted">
            {run ? runLine(run, tz) : 'Not analysed yet.'} Gaps are AI suggestions until an investigator approves them.
          </p>
        </div>
        {canRun && (
          <div className="flex flex-wrap gap-2">
          <AddGapButton onClick={openAdd} />
          <Button onClick={() => void analyse()} disabled={runner.busy || !data?.ai_configured || c.stats.claims === 0}>
            {runner.busy ? <Spinner /> : run ? <RefreshCw /> : <Play />} {runner.busy ? 'Analysing…' : run ? 'Re-run analysis' : 'Run gap analysis'}
          </Button>
          </div>
        )}
      </div>

      {runner.busy && (
        <p className="mb-4 rounded-md bg-ai-soft px-3 py-2 text-[13px] text-ai">
          Running the correlation engine, reading policy documents and asking {data?.provider ?? 'the AI'} for evidence gaps. This can take a few minutes.
        </p>
      )}
      {runError && (
        <div className="mb-4">
          <ErrorState message={`Gap analysis failed: ${runError}`} onRetry={canRun ? () => void analyse() : undefined} />
        </div>
      )}
      {!runError && run?.status === 'failed' && (
        <div className="mb-4">
          <ErrorState message={`The last gap analysis failed: ${run.error ?? 'unknown error'}`} onRetry={canRun ? () => void analyse() : undefined} />
        </div>
      )}
      {data && !data.ai_configured && (
        <p className="mb-4 flex gap-2 rounded-md bg-warn-soft px-3 py-2.5 text-[13px] text-warn">
          <AlertTriangle className="mt-0.5 size-4 shrink-0" />
          No AI provider is configured on the server, so gap analysis cannot run. Gaps are never generated without the AI.
        </p>
      )}

      {error && <ErrorState message={error} onRetry={reload} />}
      {loading && !data && <LoadingBlock rows={6} />}

      {data && (
        <>
          <Summary data={data} />
          {gaps.length === 0 ? (
            <EmptyState icon={SearchX} title={run ? 'No evidence gaps' : 'No gap analysis yet'}>
              {!canRun
                ? 'An Analyst, Editor or the owner of this case can run the gap analysis.'
                : c.stats.claims === 0
                  ? 'Gap analysis looks at claims and evidence. Add a statement and extract its claims first.'
                  : run
                    ? 'The last analysis suggested no gaps.'
                    : 'Run the gap analysis to find missing evidence. The AI suggests; you decide.'}
            </EmptyState>
          ) : (
            <div className="grid grid-cols-[minmax(0,1fr)] gap-5 xl:grid-cols-[380px_minmax(0,1fr)]">
              <div>
                <div className="mb-2 flex items-center justify-between">
                  <p className="text-sm font-semibold text-ink">Gaps ({gaps.length})</p>
                  <p className="text-xs text-muted">Sorted by status and priority</p>
                </div>
                <div className="space-y-2">
                  {gaps.map((g) => (
                    <GapListItem key={g.id} g={g} active={g.id === selected?.id} onClick={() => setSearch({ gap: g.id }, { replace: true })} />
                  ))}
                </div>
              </div>
              {selected && (
                <GapDetail
                  key={selected.id}
                  g={selected}
                  tz={tz}
                  canEdit={canEdit}
                  assignees={data.assignees}
                  mutate={mutate}
                  onRecord={setRecordId}
                  onVideo={(id, at) => setVideo({ id, at })}
                />
              )}
            </div>
          )}

          {data.tasks.length > 0 && <TasksTable tasks={data.tasks} onOpenGap={(id) => { setSearch({ gap: id }, { replace: true }); window.scrollTo({ top: 0, behavior: 'smooth' }) }} />}

          {data.requirements.length > 0 && (
            <Collapsible title={`Policy requirements read from Other Evidence (${data.requirements.length})`} icon={ScrollText}>
              <div className="space-y-3">
                {data.requirements.map((r) => (
                  <Requirement key={r.id} r={r} />
                ))}
              </div>
            </Collapsible>
          )}
          {run && run.validation_notes.length > 0 && (
            <Collapsible title={`What the last run left out (${run.validation_notes.length})`} icon={FileText}>
              <p className="mb-2 text-xs text-muted">AI suggestions that failed KATHAN's checks are not added. They are listed here for transparency.</p>
              <ul className="list-disc space-y-1 pl-5 text-[13px] text-ink-2">
                {run.validation_notes.map((n, i) => (
                  <li key={i}>{n}</li>
                ))}
              </ul>
            </Collapsible>
          )}
        </>
      )}

      <GapFormDialog
        open={adding}
        onOpenChange={setAdding}
        claims={claims ?? []}
        onSave={async (body) => {
          const before = new Set(data?.gaps.map((g) => g.id))
          try {
            const { data: result } = await api.post<GapsOverview>(`/cases/${c.id}/gaps`, body, { timeout: GAP_ANALYSIS_TIMEOUT })
            setData(result)
            const added = result.gaps.find((g) => !before.has(g.id))
            if (added) setSearch({ gap: added.id }, { replace: true })
            if (added?.task_generation_status === 'failed') toast.warning(`${added.gap_code} added, but its tasks could not be generated. Use Retry on the gap.`)
            else toast.success(`${added?.gap_code ?? 'Gap'} added`)
            void reloadCase()
            return true
          } catch (e) {
            toast.error(errorMessage(e))
            return false
          }
        }}
      />
      <RecordSheet recordId={recordId} tz={tz} onClose={() => setRecordId(null)} />
      <EvidenceSheet key={video ? `${video.id}@${video.at ?? ''}` : 'none'} itemId={video?.id ?? null} startAt={video?.at} tz={tz} onClose={() => setVideo(null)} />
    </div>
  )
}
