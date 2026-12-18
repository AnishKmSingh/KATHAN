import { ExternalLink, GanttChart, Play } from 'lucide-react'
import { Fragment, useEffect, useState } from 'react'
import { Link } from 'react-router'
import { EmptyState, ErrorState, KeyValue, LoadingBlock, MethodBadge, ProvenanceBadge, SyntheticBadge } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Dialog, SheetContent } from '@/components/ui/dialog'
import { Badge } from '@/components/ui/primitives'
import { EvidenceSheet, RecordSheet } from '@/features/evidence/components'
import { useApi } from '@/hooks/useApi'
import { api } from '@/lib/api'
import { formatDate, formatTime, videoTime } from '@/lib/format'
import { FINDING_STATUS } from '@/lib/labels'
import { cn } from '@/lib/utils'
import type { FindingStatus, TimelineData, TimelineEvent } from '@/types/api'

const REFRESH_MS = 30_000

const SOURCE: Record<string, string> = { statement: 'Statement', gps: 'GPS', call: 'Call', wifi: 'Wi-Fi', device: 'Device', cctv: 'CCTV' }

/** The time as it is known: "≈ 23:00", "After 23:00", "01:00 – 02:30", or a recorded "23:15:04". */
function eventTime(e: TimelineEvent, tz: string) {
  const start = formatTime(e.start, tz, e.kind === 'record')
  if (e.precision === 'approximate') return `≈ ${start}`
  if (e.precision === 'after') return `After ${start}`
  if (e.precision === 'before') return `Before ${start}`
  if (e.precision === 'range' && e.end) return `${start} – ${formatTime(e.end, tz)}`
  return start
}

/** Where the time comes from. An inferred time is never shown as stated or recorded. */
function timeBasis(e: TimelineEvent) {
  if (e.kind === 'record') return { label: 'Recorded', tone: 'text-brand-strong' }
  if (e.time_inferred) return { label: 'Inferred', tone: 'text-ai' }
  return { label: 'Stated', tone: 'text-ink-2' }
}

/** The uploaded video a CCTV event is linked to, if any, and the moment to open it at. */
function videoOf(e: TimelineEvent) {
  const { video_item_id: id, video_offset_seconds: at } = e.source_ref
  return id ? { id: String(id), at: typeof at === 'number' ? at : undefined } : null
}

type OpenView = { event: TimelineEvent; show: 'details' | 'record' | 'video' }

export function TimelineView({ caseId, timezone }: { caseId: string; timezone: string }) {
  const { data, error, loading, reload } = useApi(() => api.get<TimelineData>(`/cases/${caseId}/timeline`).then((r) => r.data), [caseId])
  const [view, setView] = useState<OpenView | null>(null)

  // The timeline is built from the current claims and records, so reloading it picks up new events.
  useEffect(() => {
    const refresh = () => {
      if (document.visibilityState === 'visible') void reload()
    }
    const timer = window.setInterval(refresh, REFRESH_MS)
    document.addEventListener('visibilitychange', refresh)
    return () => {
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', refresh)
    }
  }, [reload])

  if (error && !data) return <ErrorState message={error} onRetry={reload} />
  if (loading && !data) return <LoadingBlock rows={6} />
  if (!data) return null

  const untimed = data.excluded_without_time
  if (data.events.length === 0)
    return (
      <EmptyState
        icon={GanttChart}
        title="No timed events yet"
        action={
          untimed.length > 0 && (
            <Button asChild size="sm" variant="secondary">
              <Link to={`/cases/${caseId}/claims`}>Review claims</Link>
            </Button>
          )
        }
      >
        {untimed.length > 0
          ? `This case has ${untimed.length} claim(s), but none states a time, so they cannot be placed on the timeline. You can add a time to a claim if the statement supports it.`
          : 'Events appear here once claims with times are extracted from statements, or evidence with timestamps is uploaded.'}
      </EmptyState>
    )

  const video = view?.show === 'video' ? videoOf(view.event) : null
  const backToDetails = () => setView((v) => v && { ...v, show: 'details' })

  return (
    <div className="mx-auto max-w-2xl">
      <ol>
        {data.events.map((e, i) => {
          const day = formatDate(e.start, timezone)
          const newDay = i === 0 || day !== formatDate(data.events[i - 1].start, timezone)
          const basis = timeBasis(e)
          return (
            <Fragment key={e.id}>
              {newDay && (
                <li className={cn('text-center', i > 0 && 'before:mx-auto before:block before:h-5 before:w-px before:bg-line-strong')}>
                  <h3 className="py-1 text-[13px] font-semibold text-ink">{day}</h3>
                </li>
              )}
              {/* The line that joins this card to whatever is above it */}
              <li className="before:mx-auto before:block before:h-5 before:w-px before:bg-line-strong">
                <button
                  type="button"
                  // A CCTV event linked to a video opens that video at the event's moment.
                  onClick={() => setView({ event: e, show: videoOf(e) ? 'video' : 'details' })}
                  className={cn(
                    'block w-full rounded-lg border bg-surface px-4 py-3 text-left shadow-card transition-colors hover:border-brand/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-ring',
                    e.time_inferred ? 'border-dashed border-ai/50' : 'border-line',
                  )}
                >
                  <span className="flex items-center justify-between gap-3">
                    <span className="text-[13px] font-semibold tabular text-ink">
                      {eventTime(e, timezone)} <span className={cn('ml-1 text-xs font-medium', basis.tone)}>{basis.label}</span>
                    </span>
                    <Badge className="bg-brand-soft text-brand-strong">{SOURCE[e.lane] ?? 'Other'}</Badge>
                  </span>
                  <span className="mt-1.5 block text-sm font-semibold text-ink">{e.title}</span>
                  <span className="mt-0.5 block truncate text-[13px] text-muted">{e.summary}</span>
                </button>
              </li>
            </Fragment>
          )
        })}
      </ol>
      {untimed.length > 0 && (
        <p className="mt-6 text-center text-xs text-muted">Not placed, because no time was stated: {untimed.map((x) => x.claim_code).join(', ')}</p>
      )}

      {view?.show === 'details' && <EventSheet event={view.event} caseId={caseId} tz={timezone} onShow={(show) => setView({ event: view.event, show })} onClose={() => setView(null)} />}
      {view?.show === 'record' && <RecordSheet recordId={String(view.event.source_ref.record_id)} tz={timezone} onClose={backToDetails} />}
      {video && <EvidenceSheet itemId={video.id} startAt={video.at} tz={timezone} onClose={backToDetails} />}
    </div>
  )
}

/** Everything known about one event, with the way to its source. */
function EventSheet({ event: e, caseId, tz, onShow, onClose }: { event: TimelineEvent; caseId: string; tz: string; onShow: (show: 'record' | 'video') => void; onClose: () => void }) {
  const video = videoOf(e)
  const findings = e.finding_statuses.filter((s) => s !== 'context') as FindingStatus[]
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <SheetContent title={e.title} description={`${formatDate(e.start, tz)}, ${eventTime(e, tz)} (${tz})`}>
        <div className="space-y-4">
          <div className="flex flex-wrap gap-2">
            {e.kind === 'claim' ? <MethodBadge method={e.extraction_method} /> : <ProvenanceBadge kind="source" />}
            {e.is_synthetic && <SyntheticBadge />}
            {[...new Set(findings)].map((s) => (
              <Badge key={s} className={FINDING_STATUS[s]?.tone}>
                {FINDING_STATUS[s]?.label}
              </Badge>
            ))}
          </div>
          <KeyValue
            items={[
              ['What happened', e.label],
              [e.kind === 'claim' ? 'In their words' : 'Type', e.detail],
              ['Time', e.time_inferred ? 'Inferred — not stated and not a recorded timestamp' : e.kind === 'claim' ? `Stated by the person${e.date_inferred ? '; the date is inferred, not stated' : ''}` : 'Recorded in the source file'],
              ['Source', e.source_label],
            ]}
          />
          <div className="flex flex-wrap gap-2">
            {video && (
              <Button size="sm" onClick={() => onShow('video')}>
                <Play /> Play video{video.at !== undefined && ` at ${videoTime(video.at)}`}
              </Button>
            )}
            {e.kind === 'record' ? (
              <Button size="sm" variant="secondary" onClick={() => onShow('record')}>
                <ExternalLink /> View source record
              </Button>
            ) : (
              <Button size="sm" variant="secondary" asChild>
                <Link to={`/cases/${caseId}/statements?id=${e.source_ref.statement_id}`}>
                  <ExternalLink /> Open statement
                </Link>
              </Button>
            )}
          </div>
        </div>
      </SheetContent>
    </Dialog>
  )
}
