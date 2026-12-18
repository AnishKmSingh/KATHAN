import { ExternalLink, GanttChart, Maximize2, Play, ZoomIn, ZoomOut } from 'lucide-react'
import { useMemo, useState } from 'react'
import { Link } from 'react-router'
import { CategoryIcon, EmptyState, ErrorState, LoadingBlock, MethodBadge, ProvenanceBadge, SyntheticBadge } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Tooltip } from '@/components/ui/menu'
import { Badge, Card, Input } from '@/components/ui/primitives'
import { EvidenceSheet, RecordSheet } from '@/features/evidence/components'
import { useApi } from '@/hooks/useApi'
import { api } from '@/lib/api'
import { formatDate, formatDateTime, formatTime, localInputToIso, videoTime } from '@/lib/format'
import { CATEGORY_LABEL, FINDING_STATUS, PRECISION_LABEL } from '@/lib/labels'
import { cn } from '@/lib/utils'
import type { FindingStatus, TimelineData, TimelineEvent } from '@/types/api'

const LANES = ['statement', 'gps', 'call', 'wifi', 'device', 'cctv', 'other'] as const
const ZOOMS = [0.5, 1, 2, 4, 8, 14] // pixels per minute
const LANE_H = 52
const APPROX_BAND_MIN = 20 // visual band for approximate claims (display only)
const OPEN_BAR_MIN = 90 // visual extent for "after/before" claims (display only)

function statusOf(e: TimelineEvent): FindingStatus | 'context' | null {
  if (e.finding_statuses.includes('potential_contradiction')) return 'potential_contradiction'
  if (e.finding_statuses.includes('consistent')) return 'consistent'
  if (e.finding_statuses.includes('insufficient_evidence')) return 'insufficient_evidence'
  if (e.finding_statuses.includes('unverifiable')) return 'unverifiable'
  if (e.finding_statuses.includes('context')) return 'context'
  return null
}

const RING: Record<string, string> = {
  potential_contradiction: 'ring-2 ring-warn ring-offset-1',
  consistent: 'ring-2 ring-ok ring-offset-1',
  insufficient_evidence: 'ring-2 ring-faint ring-offset-1',
  unverifiable: 'ring-2 ring-info ring-offset-1',
  context: 'ring-1 ring-ink/40 ring-offset-1',
}

export function TimelineView({ caseId, timezone }: { caseId: string; timezone: string }) {
  const { data, error, loading, reload } = useApi(() => api.get<TimelineData>(`/cases/${caseId}/timeline`).then((r) => r.data), [caseId])
  const [zoomIdx, setZoomIdx] = useState(3)
  const [lanes, setLanes] = useState<Set<string>>(new Set(LANES))
  const [origin, setOrigin] = useState<'all' | 'statement_claim' | 'source_record'>('all')
  const [onlyLinked, setOnlyLinked] = useState(false)
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [selected, setSelected] = useState<TimelineEvent | null>(null)
  const [recordId, setRecordId] = useState<string | null>(null)
  const [video, setVideo] = useState<{ id: string; at?: number } | null>(null)

  // A CCTV event linked to an uploaded video opens that video at the event's moment.
  const videoOf = (e: TimelineEvent) =>
    e.source_ref.video_item_id ? { id: String(e.source_ref.video_item_id), at: typeof e.source_ref.video_offset_seconds === 'number' ? e.source_ref.video_offset_seconds : undefined } : null
  const select = (e: TimelineEvent) => {
    setSelected(e)
    const v = videoOf(e)
    if (v) setVideo(v)
  }

  const events = useMemo(() => {
    if (!data) return []
    const f = from ? localInputToIso(from, timezone) : null
    const t = to ? localInputToIso(to, timezone) : null
    return data.events.filter(
      (e) =>
        lanes.has(e.lane) &&
        (origin === 'all' || e.origin === origin) &&
        (!onlyLinked || e.finding_statuses.length > 0) &&
        (!f || e.start >= f) &&
        (!t || e.start <= t),
    )
  }, [data, lanes, origin, onlyLinked, from, to, timezone])

  const presentLanes = LANES.filter((l) => data?.events.some((e) => e.lane === l))
  const ppm = ZOOMS[zoomIdx]
  const times = events.map((e) => new Date(e.start).getTime())
  const pad = 20 * 60_000
  const min = times.length ? Math.min(...times) - pad : 0
  const max = times.length ? Math.max(...times) + pad + OPEN_BAR_MIN * 60_000 : 0
  const width = Math.max(600, ((max - min) / 60_000) * ppm)
  const x = (iso: string) => ((new Date(iso).getTime() - min) / 60_000) * ppm
  const tickMin = ppm >= 8 ? 10 : ppm >= 4 ? 15 : ppm >= 2 ? 30 : ppm >= 1 ? 60 : 120
  const ticks: number[] = []
  if (times.length) {
    const start = Math.ceil(min / (tickMin * 60_000)) * tickMin * 60_000
    for (let t = start; t <= max; t += tickMin * 60_000) ticks.push(t)
  }
  const shownLanes = presentLanes.filter((l) => lanes.has(l))

  const toggleLane = (l: string) =>
    setLanes((s) => {
      const n = new Set(s)
      if (n.has(l)) n.delete(l)
      else n.add(l)
      return n
    })

  if (error) return <ErrorState message={error} onRetry={reload} />
  if (loading && !data) return <LoadingBlock rows={6} />
  if (!data || data.events.length === 0)
    return (
      <EmptyState icon={GanttChart} title="Nothing to place on the timeline yet">
        Extract claims with times and upload timed evidence records.
      </EmptyState>
    )

  return (
    <div className="space-y-4">
      {/* Controls */}
      <Card className="flex flex-wrap items-center gap-x-5 gap-y-3 px-4 py-3">
        <div className="flex flex-wrap items-center gap-1.5">
          {presentLanes.map((l) => (
            <button
              key={l}
              onClick={() => toggleLane(l)}
              className={cn(
                'flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium',
                lanes.has(l) ? 'border-ink/20 bg-surface text-ink' : 'border-line bg-canvas text-faint line-through',
              )}
            >
              <CategoryIcon category={l} className="size-3.5" /> {CATEGORY_LABEL[l]}
            </button>
          ))}
        </div>
        <div className="flex items-center gap-1 rounded-md border border-line bg-canvas p-0.5 text-xs">
          {(
            [
              ['all', 'All'],
              ['statement_claim', 'Claims'],
              ['source_record', 'Records'],
            ] as const
          ).map(([k, label]) => (
            <button key={k} onClick={() => setOrigin(k)} className={cn('rounded px-2 py-1 font-medium', origin === k ? 'bg-surface text-ink shadow-card' : 'text-muted')}>
              {label}
            </button>
          ))}
        </div>
        <label className="flex items-center gap-2 text-xs text-ink-2">
          <input type="checkbox" checked={onlyLinked} onChange={(e) => setOnlyLinked(e.target.checked)} className="accent-brand" />
          Only items in findings
        </label>
        <div className="flex flex-wrap items-center gap-1.5 text-xs text-muted">
          <Input type="datetime-local" className="h-8 w-48 text-xs" value={from} onChange={(e) => setFrom(e.target.value)} aria-label="From" />
          –
          <Input type="datetime-local" className="h-8 w-48 text-xs" value={to} onChange={(e) => setTo(e.target.value)} aria-label="To" />
          {(from || to) && (
            <Button size="xs" variant="ghost" onClick={() => { setFrom(''); setTo('') }}>
              Clear
            </Button>
          )}
        </div>
        <div className="ml-auto flex items-center gap-1">
          <Tooltip content="Zoom out">
            <Button size="icon-sm" variant="secondary" disabled={zoomIdx === 0} onClick={() => setZoomIdx((z) => z - 1)} aria-label="Zoom out">
              <ZoomOut />
            </Button>
          </Tooltip>
          <Tooltip content="Zoom in">
            <Button size="icon-sm" variant="secondary" disabled={zoomIdx === ZOOMS.length - 1} onClick={() => setZoomIdx((z) => z + 1)} aria-label="Zoom in">
              <ZoomIn />
            </Button>
          </Tooltip>
          <Tooltip content="Reset zoom">
            <Button size="icon-sm" variant="secondary" onClick={() => setZoomIdx(1)} aria-label="Fit">
              <Maximize2 />
            </Button>
          </Tooltip>
        </div>
      </Card>

      {/* Legend */}
      <div className="flex flex-wrap items-center gap-x-5 gap-y-2 px-1 text-xs text-muted">
        <span className="flex items-center gap-1.5"><span className="h-3 w-5 rounded-sm border border-ink/30 bg-ink/10" /> Claim (stated time)</span>
        <span className="flex items-center gap-1.5"><span className="h-3 w-5 rounded-sm border border-dashed border-ai bg-ai-soft" /> Claim (time inferred — not stated)</span>
        <span className="flex items-center gap-1.5"><span className="size-3 rounded-full bg-brand" /> Source record (recorded timestamp)</span>
        <span className="flex items-center gap-1.5"><span className="size-3 rounded-full bg-surface ring-2 ring-warn" /> In a potential contradiction</span>
        <span className="flex items-center gap-1.5"><span className="size-3 rounded-full bg-surface ring-2 ring-ok" /> In a consistent finding</span>
        <span className="flex items-center gap-1.5"><span className="size-3 rounded-full bg-surface ring-1 ring-ink/40" /> Context</span>
        <span className="text-faint">Bands for approximate/“after” claims are visual only.</span>
      </div>

      {/* Lanes */}
      <Card className="overflow-hidden">
        <div className="flex">
          <div className="w-28 shrink-0 border-r sm:w-40 border-line bg-canvas">
            <div className="h-9 border-b border-line" />
            {shownLanes.map((l) => (
              <div key={l} className="flex items-center gap-2 border-b border-line px-3 text-[12.5px] font-medium text-ink-2" style={{ height: LANE_H }}>
                <CategoryIcon category={l} className="text-muted" />
                {l === 'statement' ? 'Statement claims' : CATEGORY_LABEL[l]}
              </div>
            ))}
          </div>
          <div className="scroll-thin min-w-0 flex-1 overflow-x-auto">
            <div className="relative" style={{ width }}>
              <div className="relative h-9 border-b border-line">
                {ticks.map((t) => {
                  const iso = new Date(t).toISOString()
                  const isDay = formatTime(iso, timezone) === '00:00'
                  return (
                    <div key={t} className="absolute top-0 h-full" style={{ left: ((t - min) / 60_000) * ppm }}>
                      <div className={cn('h-full border-l', isDay ? 'border-ink/30' : 'border-line')} />
                      <span className={cn('absolute left-1 top-2 whitespace-nowrap text-[11px] tabular', isDay ? 'font-semibold text-ink' : 'text-muted')}>
                        {isDay ? formatDate(iso, timezone).replace(/ \d{4}$/, '') : formatTime(iso, timezone)}
                      </span>
                    </div>
                  )
                })}
              </div>
              {shownLanes.map((lane) => (
                <div key={lane} className="relative border-b border-line" style={{ height: LANE_H }}>
                  {ticks.map((t) => (
                    <div key={t} className="absolute inset-y-0 border-l border-line/60" style={{ left: ((t - min) / 60_000) * ppm }} />
                  ))}
                  {events
                    .filter((e) => e.lane === lane)
                    .map((e) => {
                      const st = statusOf(e)
                      const left = x(e.start)
                      const isSel = selected?.id === e.id
                      if (e.kind === 'record') {
                        return (
                          <Tooltip key={e.id} content={<span><b>{formatTime(e.start, timezone, true)}</b> · {e.label}</span>}>
                            <button
                              onClick={() => select(e)}
                              className={cn('absolute top-1/2 size-3.5 -translate-x-1/2 -translate-y-1/2 rounded-full bg-brand transition-transform hover:scale-125', st && RING[st], isSel && 'scale-150')}
                              style={{ left }}
                              aria-label={e.label}
                            />
                          </Tooltip>
                        )
                      }
                      let barLeft = left - 6
                      let barWidth = 12
                      if (e.precision === 'approximate') {
                        barLeft = left - APPROX_BAND_MIN * ppm
                        barWidth = APPROX_BAND_MIN * 2 * ppm
                      } else if (e.precision === 'after') {
                        barLeft = left
                        barWidth = e.end ? x(e.end) - left : OPEN_BAR_MIN * ppm
                      } else if (e.precision === 'before') {
                        barWidth = OPEN_BAR_MIN * ppm
                        barLeft = left - barWidth
                      } else if (e.precision === 'range' && e.end) {
                        barLeft = left
                        barWidth = Math.max(12, x(e.end) - left)
                      }
                      return (
                        <Tooltip key={e.id} content={<span><b>{PRECISION_LABEL[e.precision]}</b> · {e.label}{e.time_inferred ? ' (time inferred)' : ''}</span>}>
                          <button
                            onClick={() => select(e)}
                            className={cn(
                              'absolute top-1/2 flex h-6 -translate-y-1/2 items-center overflow-hidden rounded px-1.5 text-left text-[10.5px] font-semibold',
                              e.time_inferred ? 'border border-dashed border-ai bg-ai-soft text-ai' : 'border border-ink/25 bg-ink/[0.07] text-ink',
                              e.precision === 'after' && 'bg-gradient-to-r from-ink/10 to-transparent',
                              st && RING[st],
                              isSel && 'outline outline-2 outline-brand',
                            )}
                            style={{ left: barLeft, width: Math.max(barWidth, 12) }}
                          >
                            <span className="truncate">{e.label.split(' · ')[0]}</span>
                          </button>
                        </Tooltip>
                      )
                    })}
                </div>
              ))}
            </div>
          </div>
        </div>
      </Card>

      {/* Selected event */}
      {selected && (
        <Card className="p-4">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                {selected.kind === 'claim' ? <MethodBadge method={selected.extraction_method} /> : <ProvenanceBadge kind="source" />}
                {selected.is_synthetic && <SyntheticBadge />}
                {selected.time_inferred && <Badge className="bg-ai-soft text-ai">time inferred — not a recorded timestamp</Badge>}
                {selected.finding_statuses
                  .filter((s) => s !== 'context')
                  .map((s) => (
                    <Badge key={s} className={FINDING_STATUS[s as FindingStatus]?.tone}>{FINDING_STATUS[s as FindingStatus]?.label}</Badge>
                  ))}
              </div>
              <p className="mt-2 text-[15px] font-medium text-ink">{selected.label}</p>
              <p className="mt-0.5 text-[13px] text-muted">{selected.detail}</p>
              <p className="mt-2 text-xs text-ink-2">
                <span className="tabular font-medium">
                  {selected.kind === 'claim' ? `${PRECISION_LABEL[selected.precision]}: ` : 'Recorded: '}
                  {formatDateTime(selected.start, timezone, { seconds: selected.kind === 'record' })}
                </span>{' '}
                · {selected.source_label}
              </p>
            </div>
            {selected.kind === 'record' ? (
              <div className="flex flex-wrap gap-2">
                {videoOf(selected) && (
                  <Button size="sm" onClick={() => setVideo(videoOf(selected))}>
                    <Play /> Play video{videoOf(selected)?.at !== undefined && ` at ${videoTime(videoOf(selected)?.at ?? 0)}`}
                  </Button>
                )}
                <Button size="sm" variant="secondary" onClick={() => setRecordId(String(selected.source_ref.record_id))}>
                  <ExternalLink /> Inspect source record
                </Button>
              </div>
            ) : (
              <Button size="sm" variant="secondary" asChild>
                <Link to={`/cases/${caseId}/statements?id=${selected.source_ref.statement_id}`}>
                  <ExternalLink /> Open statement
                </Link>
              </Button>
            )}
          </div>
        </Card>
      )}

      {/* Chronological list */}
      <Card>
        <div className="border-b border-line px-4 py-2.5 text-sm font-semibold text-ink">Chronological list ({events.length})</div>
        <ol className="divide-y divide-line">
          {events.map((e) => {
            const st = statusOf(e)
            return (
              <li key={e.id}>
                <button onClick={() => select(e)} className={cn('flex w-full items-start gap-4 px-4 py-2.5 text-left hover:bg-canvas', selected?.id === e.id && 'bg-brand-soft/40')}>
                  <span className={cn('w-36 shrink-0 tabular text-[13px]', e.time_inferred ? 'text-ai' : 'text-ink')}>
                    {e.kind === 'claim' && e.precision !== 'exact' ? (e.precision === 'approximate' ? '≈ ' : `${e.precision} `) : ''}
                    {formatDateTime(e.start, timezone, { seconds: e.kind === 'record' })}
                  </span>
                  <CategoryIcon category={e.lane} className="mt-0.5 text-muted" />
                  <span className="min-w-0 flex-1 text-[13px] text-ink-2">
                    {e.label}
                    <span className="ml-2 text-xs text-faint">{e.source_label}</span>
                  </span>
                  {st && st !== 'context' && <span className={cn('mt-1.5 size-2 rounded-full', FINDING_STATUS[st].dot)} />}
                </button>
              </li>
            )
          })}
        </ol>
      </Card>
      {data.excluded_without_time.length > 0 && (
        <p className="text-xs text-muted">
          Not placed on the timeline (no time stated): {data.excluded_without_time.map((x) => x.claim_code).join(', ')}
        </p>
      )}
      <RecordSheet recordId={recordId} tz={timezone} onClose={() => setRecordId(null)} />
      {/* key: reopening the same video at another event starts the player again at that moment */}
      <EvidenceSheet key={video ? `${video.id}@${video.at ?? ''}` : 'none'} itemId={video?.id ?? null} startAt={video?.at} tz={timezone} onClose={() => setVideo(null)} />
    </div>
  )
}

