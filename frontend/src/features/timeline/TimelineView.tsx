import { Banknote, ExternalLink, GanttChart, Pause, Play, RotateCcw, X, ZoomIn, ZoomOut, type LucideIcon } from 'lucide-react'
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router'
import { CATEGORY_ICON, EmptyState, ErrorState, LoadingBlock, MethodBadge } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent } from '@/components/ui/dialog'
import { Tooltip } from '@/components/ui/menu'
import { Badge, Card, NativeSelect } from '@/components/ui/primitives'
import { EvidenceSheet, RecordSheet } from '@/features/evidence/components'
import { useApi } from '@/hooks/useApi'
import { api } from '@/lib/api'
import { count, formatDate, formatDateTime, tzAbbrev } from '@/lib/format'
import { FINDING_STATUS, PRECISION_LABEL } from '@/lib/labels'
import { axisStep, axisTicks, ICON, placeLane, SLOT, type Placed } from '@/lib/timeline'
import { cn } from '@/lib/utils'
import type { FindingStatus, TimelineData, TimelineEvent } from '@/types/api'

const LANES: { id: string; label: string; color: string; icon: LucideIcon }[] = [
  { id: 'statement', label: 'Statement claims', color: '#675a9e', icon: CATEGORY_ICON.statement },
  { id: 'wifi', label: 'Wi-Fi logs', color: '#1f8a4c', icon: CATEGORY_ICON.wifi },
  { id: 'gps', label: 'Location data', color: '#c05a08', icon: CATEGORY_ICON.gps },
  { id: 'device', label: 'Device activity', color: '#4450b5', icon: CATEGORY_ICON.device },
  { id: 'call', label: 'Call records', color: '#087d8c', icon: CATEGORY_ICON.call },
  { id: 'transaction', label: 'Transactions', color: '#14532d', icon: Banknote },
  { id: 'cctv', label: 'CCTV metadata', color: '#b42318', icon: CATEGORY_ICON.cctv },
  { id: 'video', label: 'Video recordings', color: '#9a3412', icon: CATEGORY_ICON.video },
  { id: 'other', label: 'Other records', color: '#64706c', icon: CATEGORY_ICON.other },
]
const ROW_H = 42
const LANE_H = ROW_H * 2 + 10
const AXIS_H = 34
const PAD = 26 // space before the first and after the last event
const MIN_WIDTH = 720 // small screens scroll sideways instead of squeezing the timeline
const MAX_SCALE = 60 / 1000 // 60 pixels per second
const REPLAY_MS = 8000

const ms = (e: TimelineEvent) => new Date(e.start).getTime()
const inContradiction = (e: TimelineEvent) => e.finding_statuses.includes('potential_contradiction')

function clock(t: number, tz: string, seconds = false) {
  return new Intl.DateTimeFormat('en-US', { timeZone: tz, hour: 'numeric', minute: '2-digit', second: seconds ? '2-digit' : undefined }).format(t)
}

/** A claim's time as it was stated. "~" also marks a time that was worked out and not said. */
function timeLabel(e: TimelineEvent, tz: string, seconds: boolean) {
  if (e.kind === 'record') return clock(ms(e), tz, seconds)
  const start = clock(ms(e), tz)
  if (e.precision === 'after' || e.precision === 'before') return `${e.precision === 'after' ? 'After' : 'Before'} ${start}`
  if (e.precision === 'range' && e.end) return `${start} – ${clock(new Date(e.end).getTime(), tz)}`
  return e.precision === 'exact' && !e.time_inferred ? start : `~${start}`
}

export function TimelineView({ caseId, timezone }: { caseId: string; timezone: string }) {
  const { data, error, loading, reload } = useApi(() => api.get<TimelineData>(`/cases/${caseId}/timeline`).then((r) => r.data), [caseId])
  if (error) return <ErrorState message={error} onRetry={reload} />
  if (loading || !data) return <LoadingBlock rows={6} />
  if (data.events.length === 0)
    return (
      <div className="space-y-3">
        <EmptyState icon={GanttChart} title="No timed records yet">
          Upload evidence records with timestamps, extract claims that state a time, or set the recording start time of a video. They will appear here.
        </EmptyState>
        <WithoutTime data={data} caseId={caseId} person="" />
      </div>
    )
  return <Swimlanes key={caseId} data={data} caseId={caseId} tz={timezone} />
}

type Replay = 'idle' | 'playing' | 'paused'

function Swimlanes({ data, caseId, tz }: { data: TimelineData; caseId: string; tz: string }) {
  const [hidden, setHidden] = useState<ReadonlySet<string>>(new Set())
  const [person, setPerson] = useState('')
  const [claim, setClaim] = useState<TimelineEvent | null>(null) // open below the lanes; the time after it is shaded
  const [group, setGroup] = useState<TimelineEvent[] | null>(null)
  const [recordId, setRecordId] = useState<string | null>(null)
  const [video, setVideo] = useState<{ id: string; at?: number } | null>(null)

  const present = LANES.filter((l) => data.events.some((e) => e.lane === l.id))
  const lanes = present.filter((l) => !hidden.has(l.id))
  // Everyone in the case, also people with nothing on the clock: their untimed claims are listed below the timeline.
  const people = data.persons
  const personName = people.find((p) => p.id === person)?.name
  const events = useMemo(() => data.events.filter((e) => !hidden.has(e.lane) && (!person || e.person_ids.includes(person))), [data, hidden, person])

  // ---- scale and scrolling. The range is that of the whole case, so filters do not move events. ----
  const [from, to] = useMemo(() => {
    const times = data.events.map(ms)
    const [a, b] = [Math.min(...times), Math.max(...times)]
    return b - a < 60_000 ? [a - 30_000, b + 30_000] : [a, b]
  }, [data])
  const scroller = useRef<HTMLDivElement>(null)
  const [view, setView] = useState({ width: 0, left: 0 })
  const [zoom, setZoom] = useState(1) // 1 = everything fits
  const fitWidth = Math.max(view.width, MIN_WIDTH)
  const fitScale = (fitWidth - 2 * PAD) / (to - from)
  const maxZoom = Math.max(1, MAX_SCALE / fitScale)
  const scale = fitScale * Math.min(zoom, maxZoom)
  const width = (to - from) * scale + 2 * PAD
  const x = useCallback((t: number) => PAD + (t - from) * scale, [from, scale])
  const timeAt = (px: number) => from + (px - PAD) / scale
  const anchor = useRef<{ t: number; px: number } | null>(null) // keeps this time in place while zooming

  useLayoutEffect(() => {
    const el = scroller.current
    if (!el) return
    const measure = () => setView((v) => (v.width === el.clientWidth ? v : { ...v, width: el.clientWidth }))
    measure()
    const watch = new ResizeObserver(measure)
    watch.observe(el)
    return () => watch.disconnect()
  }, [])
  useLayoutEffect(() => {
    const el = scroller.current
    if (!el || !anchor.current) return
    el.scrollLeft = x(anchor.current.t) - anchor.current.px
    anchor.current = null
    setView((v) => ({ ...v, left: el.scrollLeft }))
  }, [x])

  // ---- replay ----
  const [replay, setReplay] = useState<Replay>('idle')
  const [reached, setReached] = useState(Infinity) // events up to this time are visible
  const line = useRef<HTMLDivElement>(null)
  const run = useRef({ from: 0, to: 0, progress: 0 })
  const still = useMemo(() => window.matchMedia('(prefers-reduced-motion: reduce)').matches, [])
  const times = useMemo(() => events.map(ms).sort((a, b) => a - b), [events])
  const reset = () => {
    setReplay('idle')
    setReached(Infinity)
  }
  useEffect(() => {
    if (replay !== 'playing') return
    let frame = 0
    let before: number | null = null
    let shown = -1
    const step = (now: number) => {
      const r = run.current
      r.progress = Math.min(1, r.progress + (before === null ? 0 : now - before) / REPLAY_MS)
      before = now
      const t = r.from + (r.to - r.from) * r.progress
      if (line.current) line.current.style.transform = `translateX(${x(t)}px)`
      const n = times.filter((v) => v <= t).length
      if (n !== shown) {
        shown = n // React only has to draw again when the line reaches another event
        setReached(t)
      }
      if (r.progress >= 1) reset()
      else frame = requestAnimationFrame(step)
    }
    frame = requestAnimationFrame(step)
    return () => cancelAnimationFrame(frame)
  }, [replay, times, x])
  // A paused line stays at its time when the window is resized.
  useLayoutEffect(() => {
    const r = run.current
    if (replay === 'paused' && line.current) line.current.style.transform = `translateX(${x(r.from + (r.to - r.from) * r.progress)}px)`
  }, [replay, x])
  const onReplay = () => {
    if (replay === 'playing') return setReplay('paused')
    if (replay === 'idle') {
      const left = scroller.current?.scrollLeft ?? 0
      run.current = { from: timeAt(left), to: timeAt(Math.min(width, left + view.width)), progress: 0 }
      setReached(run.current.from)
    }
    setReplay('playing')
  }

  const zoomTo = (next: number, t: number, px: number) => {
    reset()
    anchor.current = { t, px }
    setZoom(Math.min(Math.max(next, 1), maxZoom))
  }
  const zoomBy = (factor: number) => {
    // Keep the middle event on screen in its place, so zooming in does not end in an empty stretch.
    const seen = times.map(x).filter((px) => px >= view.left && px <= view.left + view.width)
    const px = seen.length ? seen[Math.floor(seen.length / 2)] : view.left + view.width / 2
    zoomTo(zoom * factor, timeAt(px), px - view.left)
  }

  // ---- what is drawn ----
  const placed = useMemo(
    () => new Map(LANES.map((l) => [l.id, placeLane(events.filter((e) => e.lane === l.id), (e) => x(ms(e)), width)] as const)),
    [events, x, width],
  )
  const step = axisStep(scale)
  const [left, right] = [view.left - 200, view.left + view.width + 200] // only draw what is on screen, and a little more
  const ticks = view.width ? axisTicks(Math.max(timeAt(left), timeAt(0)), Math.min(timeAt(right), timeAt(width)), step, tz) : []
  const shadeFrom = claim ? new Date(claim.precision === 'range' && claim.end ? claim.end : claim.start).getTime() : null
  const visibleFrom = new Date(timeAt(Math.max(view.left, PAD))).toISOString()

  const open = (e: TimelineEvent) => {
    setGroup(null)
    if (e.kind === 'claim') setClaim((c) => (c?.id === e.id ? null : e))
    else if (e.source_ref.video_item_id)
      setVideo({ id: String(e.source_ref.video_item_id), at: typeof e.source_ref.video_offset_seconds === 'number' ? e.source_ref.video_offset_seconds : undefined })
    else setRecordId(String(e.source_ref.record_id))
  }
  /** Zoom until the grouped events fill most of the screen; list them when zooming cannot separate them any more. */
  const openGroup = (p: Placed<TimelineEvent>) => {
    const [a, b] = [ms(p.events[0]), ms(p.events[p.events.length - 1])]
    const next = Math.min((view.width * 0.6) / Math.max(b - a, 1) / fitScale, maxZoom)
    if (b > a && next > zoom * 1.25) zoomTo(next, (a + b) / 2, view.width / 2)
    else setGroup(p.events)
  }

  const shadeName = claim && ['arrival', 'departure'].includes(String(claim.source_ref.event_type)) ? `${claim.source_ref.event_type} ` : ''
  const controls = (
    <div className="ml-auto flex items-center gap-2">
      {replay !== 'idle' && (
        <Button size="sm" variant="secondary" onClick={reset}>
          <RotateCcw /> Reset
        </Button>
      )}
      <Button size="sm" disabled={still || events.length === 0} title={still ? 'Your system is set to reduce motion, so all events are shown without animation.' : undefined} onClick={onReplay}>
        {replay === 'playing' ? <Pause /> : <Play />} {replay === 'playing' ? 'Pause' : replay === 'paused' ? 'Resume' : 'Replay timeline'}
      </Button>
    </div>
  )

  return (
    <div className="space-y-3">
      <Card className="overflow-hidden">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2 px-4 py-3">
          <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Show lanes">
            {present.map((l) => {
              const on = !hidden.has(l.id)
              return (
                <button
                  key={l.id}
                  type="button"
                  aria-pressed={on}
                  onClick={() => {
                    reset()
                    setHidden((s) => {
                      const n = new Set(s)
                      if (!n.delete(l.id)) n.add(l.id)
                      return n
                    })
                  }}
                  className={cn(
                    'flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-ring',
                    on ? 'border-line-strong bg-surface text-ink hover:border-brand' : 'border-line bg-canvas text-faint hover:text-ink-2',
                  )}
                >
                  <span className="size-2 rounded-full" style={{ background: on ? l.color : '#cfd7d3' }} /> {l.label}
                </button>
              )
            })}
          </div>
          {people.length > 0 && (
            <NativeSelect
              className="h-8 w-44 text-xs"
              aria-label="Person"
              value={person}
              onChange={(e) => {
                reset()
                setPerson(e.target.value)
                setClaim(null)
              }}
            >
              <option value="">All people</option>
              {people.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </NativeSelect>
          )}
          {controls}
        </div>

        <div className="flex border-t border-line">
          <div className="w-28 shrink-0 border-r border-line bg-surface sm:w-40">
            <div className="flex items-center border-b border-line px-3 text-[11.5px] tabular text-muted" style={{ height: AXIS_H }}>
              {formatDate(visibleFrom, tz)}
            </div>
            {lanes.map((l) => (
              <div key={l.id} className="flex items-center border-b border-line last:border-b-0" style={{ height: LANE_H }}>
                <span className="h-full w-1 shrink-0" style={{ background: l.color }} />
                <span className="px-3 text-[13px] font-medium leading-tight text-ink">{l.label}</span>
              </div>
            ))}
          </div>

          <div ref={scroller} className="scroll-thin min-w-0 flex-1 overflow-x-auto overflow-y-hidden" onScroll={(e) => setView((v) => ({ ...v, left: scroller.current === e.target ? scroller.current!.scrollLeft : v.left }))}>
            <div className="relative" style={{ width: Math.max(width, view.width), height: AXIS_H + Math.max(lanes.length, 1) * LANE_H }}>
              {shadeFrom !== null && <div className="absolute bottom-0 bg-ai/[0.08]" style={{ top: AXIS_H, left: x(shadeFrom), right: 0, borderLeft: '1.5px dashed #675a9e' }} />}
              <div className="absolute inset-x-0 border-b border-line" style={{ top: 0, height: AXIS_H }} />
              {ticks.map((t) => {
                const midnight = clock(t, tz, true) === '12:00:00 AM'
                return (
                  <div key={t} className={cn('absolute inset-y-0 border-l', midnight ? 'border-line-strong' : 'border-line/70')} style={{ left: x(t) }}>
                    <span className={cn('absolute top-2.5 -translate-x-1/2 whitespace-nowrap bg-surface px-1 text-[11px] tabular', midnight ? 'font-semibold text-ink' : 'text-muted', x(t) < 34 && 'translate-x-0')}>
                      {midnight ? formatDate(new Date(t).toISOString(), tz).replace(/ \d{4}$/, '') : clock(t, tz, step < 60_000)}
                    </span>
                  </div>
                )
              })}
              {lanes.map((l, i) => (
                <div key={l.id} className={cn('absolute inset-x-0', i < lanes.length - 1 && 'border-b border-line')} style={{ top: AXIS_H + i * LANE_H, height: LANE_H }}>
                  {l.id === 'cctv' && person && !events.some((e) => e.lane === 'cctv') && (
                    <p className="absolute top-1/2 -translate-y-1/2 px-6 text-xs text-muted" style={{ left: view.left }}>
                      CCTV records name nobody, unless an investigator confirmed the person in Find in CCTV. Choose All people to see them.
                    </p>
                  )}
                  {(placed.get(l.id) ?? [])
                    .filter((p) => p.x > left - SLOT && p.x < right + SLOT)
                    .map((p) => (
                      <Marker
                        key={p.events[0].id}
                        placed={p}
                        reached={reached}
                        lane={l}
                        tz={tz}
                        seconds={step < 60_000}
                        active={!!claim && p.events.some((e) => e.id === claim.id)}
                        onClick={() => (p.events.length > 1 ? openGroup(p) : open(p.events[0]))}
                      />
                    ))}
                </div>
              ))}
              {replay !== 'idle' && <div ref={line} className="pointer-events-none absolute inset-y-0 left-0 w-0.5 bg-brand" />}
              {events.length === 0 && (
                <p className="absolute inset-x-0 px-6 text-center text-[13px] text-muted" style={{ top: AXIS_H + 36, width: view.width }}>
                  {personName && data.events.every((e) => !e.person_ids.includes(person))
                    ? `Nothing about ${personName} has a clock time yet. Their claims without a time are listed below the timeline.`
                    : 'No timed events match. Turn on a lane or choose All people.'}
                </p>
              )}
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-line px-4 py-2.5 text-xs text-muted">
          {claim && shadeFrom !== null && (
            <span className="flex items-center gap-1.5 text-ink-2">
              <span className="size-3 rounded-sm border border-ai/40 bg-ai/10" /> Shaded: after the claimed {shadeName}time ({claim.source_ref.claim_code})
            </span>
          )}
          <span className="flex items-center gap-1.5">
            <span className="size-2 rounded-full bg-danger" /> Part of a potential contradiction
          </span>
          <span>~ approximate time</span>
          <span>Times in {tz} ({tzAbbrev(tz, new Date(from))})</span>
          {data.excluded_without_time.length > 0 && <span>{count(data.excluded_without_time.length, 'claim')} without a time listed below</span>}
          {data.videos_without_time.length > 0 && <span>{count(data.videos_without_time.length, 'video')} without a recording start listed below</span>}
          <div className="ml-auto flex items-center gap-1">
            <Button size="icon-sm" variant="ghost" aria-label="Zoom out" title="Zoom out" disabled={zoom <= 1} onClick={() => zoomBy(1 / 2)}>
              <ZoomOut />
            </Button>
            <Button size="icon-sm" variant="ghost" aria-label="Zoom in" title="Zoom in" disabled={zoom >= maxZoom} onClick={() => zoomBy(2)}>
              <ZoomIn />
            </Button>
            <Button size="xs" variant="secondary" disabled={zoom === 1} onClick={() => zoomTo(1, from, PAD)}>
              Fit all
            </Button>
          </div>
        </div>
      </Card>

      {claim && <ClaimDetail claim={claim} caseId={caseId} tz={tz} onClose={() => setClaim(null)} />}

      <WithoutTime data={data} caseId={caseId} person={person} />

      <Dialog open={!!group} onOpenChange={(o) => !o && setGroup(null)}>
        <DialogContent title={`${count(group?.length ?? 0, 'event')} close together`} description={group ? formatDate(group[0].start, tz) : undefined}>
          <ol className="-mx-2 divide-y divide-line">
            {group?.map((e) => (
              <li key={e.id}>
                <button type="button" onClick={() => open(e)} className="flex w-full items-start gap-3 rounded-md px-2 py-2 text-left hover:bg-canvas">
                  <span className="w-24 shrink-0 text-[13px] font-medium tabular" style={{ color: LANES.find((l) => l.id === e.lane)?.color }}>
                    {timeLabel(e, tz, true)}
                  </span>
                  <span className="min-w-0 flex-1 break-words text-[13px] text-ink">{e.label}</span>
                  {inContradiction(e) && <span className="mt-1.5 size-2 shrink-0 rounded-full bg-danger" title="Part of a potential contradiction" />}
                </button>
              </li>
            ))}
          </ol>
        </DialogContent>
      </Dialog>
      <RecordSheet recordId={recordId} tz={tz} onClose={() => setRecordId(null)} />
      {/* key: reopening the same video at another event starts the player again at that moment */}
      <EvidenceSheet key={video ? `${video.id}@${video.at ?? ''}` : 'none'} itemId={video?.id ?? null} startAt={video?.at} tz={tz} onClose={() => setVideo(null)} />
    </div>
  )
}

function Marker({ placed, reached, lane, tz, seconds, active, onClick }: { placed: Placed<TimelineEvent>; reached: number; lane: (typeof LANES)[number]; tz: string; seconds: boolean; active: boolean; onClick: () => void }) {
  const { flip, row } = placed
  // During the replay a group counts up as the line passes its events.
  const passed = placed.events.filter((e) => ms(e) <= reached)
  const faded = passed.length === 0
  const events = faded ? placed.events : passed
  const e = events[0]
  const many = events.length > 1
  const last = events[events.length - 1]
  const [a, b] = [clock(ms(e), tz, seconds), clock(ms(last), tz, seconds)]
  // "4:40 – 4:52 PM": the first AM/PM is left out when it is the same.
  const about = events.some((v) => v.kind === 'claim' && (v.precision !== 'exact' || v.time_inferred)) ? '~' : ''
  const time = !many ? timeLabel(e, tz, seconds) : a === b ? about + a : about + `${a.slice(-2) === b.slice(-2) ? a.slice(0, -3) : a} – ${b}`
  const title = many ? `${events.length} ${lane.id === 'statement' ? 'claims' : 'records'}` : e.title
  const hover = many ? (
    <span>
      <b>{time}</b> · {title}. Click to look closer.
    </span>
  ) : (
    <span>
      <b>{formatDateTime(e.start, tz, { seconds: e.kind === 'record' })}</b>
      {e.kind === 'claim' && ` (${e.time_inferred ? 'time worked out, not stated' : (PRECISION_LABEL[e.precision] ?? e.precision).toLowerCase()})`} · {e.label}
      <span className="block opacity-75">{e.source_label}</span>
    </span>
  )
  return (
    <Tooltip content={hover}>
      <button
        type="button"
        onClick={onClick}
        aria-pressed={e.kind === 'claim' && !many ? active : undefined}
        aria-label={`${time}, ${many ? title : e.label}`}
        className={cn('group absolute flex items-center gap-1.5 rounded-full text-left transition-opacity duration-300 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-ring', flip && 'flex-row-reverse text-right', faded && 'opacity-10')}
        style={{ left: flip ? placed.x + ICON / 2 - SLOT + 8 : placed.x - ICON / 2, width: SLOT - 8, top: 6 + row * ROW_H, height: ROW_H - 4 }}
      >
        <span
          className={cn('relative flex shrink-0 items-center justify-center rounded-full border-[1.5px] bg-surface group-hover:shadow-card', active && 'ring-2 ring-offset-1 ring-brand-ring')}
          style={{ width: ICON, height: ICON, borderColor: lane.color, color: many ? '#fff' : lane.color, background: many ? lane.color : undefined }}
        >
          {many ? <span className="text-[11.5px] font-semibold tabular">{events.length}</span> : <lane.icon className="size-3.5" />}
          {events.some(inContradiction) && <span className="absolute -right-0.5 -top-0.5 size-2.5 rounded-full border-2 border-surface bg-danger" />}
        </span>
        <span className="min-w-0 flex-1 leading-tight">
          <span className="block truncate text-[11px] font-semibold tabular" style={{ color: lane.color }}>
            {time}
          </span>
          <span className="block truncate text-[11.5px] text-ink">{title}</span>
        </span>
      </button>
    </Tooltip>
  )
}

function ClaimDetail({ claim, caseId, tz, onClose }: { claim: TimelineEvent; caseId: string; tz: string; onClose: () => void }) {
  return (
    <Card className="relative p-4 pr-12">
      <Button size="icon-sm" variant="ghost" className="absolute right-2.5 top-2.5" aria-label="Close claim" onClick={onClose}>
        <X />
      </Button>
      <div className="flex flex-wrap items-center gap-2">
        <MethodBadge method={claim.extraction_method} />
        {claim.time_inferred && <Badge className="bg-ai-soft text-ai">Time worked out, not stated</Badge>}
        {claim.finding_statuses
          .filter((s) => s !== 'context')
          .map((s) => (
            <Badge key={s} className={FINDING_STATUS[s as FindingStatus]?.tone}>
              {FINDING_STATUS[s as FindingStatus]?.label}
            </Badge>
          ))}
      </div>
      <p className="mt-2 text-[15px] font-medium text-ink">{claim.label}</p>
      <p className="mt-0.5 text-[13px] text-muted">{claim.detail}</p>
      <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-2 text-xs text-ink-2">
        <span className="tabular">
          {PRECISION_LABEL[claim.precision]}: {formatDateTime(claim.start, tz)} · {claim.source_label}
        </span>
        <Link to={`/cases/${caseId}/statements?id=${claim.source_ref.statement_id}`} className="inline-flex items-center gap-1 font-medium text-brand hover:underline">
          <ExternalLink className="size-3" /> Open statement
        </Link>
      </div>
    </Card>
  )
}

/** What cannot go on the clock: claims that state no time, and videos with no recording start. Never placed at a guessed time. */
function WithoutTime({ data, caseId, person }: { data: TimelineData; caseId: string; person: string }) {
  const mine = <T extends { person_ids: string[] }>(xs: T[]) => (person ? xs.filter((x) => x.person_ids.includes(person)) : xs)
  const claims = mine(data.excluded_without_time)
  // A video names nobody until an investigator confirms a person in it, so it stays in the list for every person.
  const videos = person ? data.videos_without_time.filter((v) => v.person_ids.length === 0 || v.person_ids.includes(person)) : data.videos_without_time
  if (claims.length === 0 && videos.length === 0) return null
  const name = (id: string) => data.persons.find((p) => p.id === id)?.name
  const byPerson = new Map<string, typeof claims>()
  for (const c of claims) {
    const key = (person && c.person_ids.includes(person) ? person : c.person_ids[0]) ?? ''
    byPerson.set(key, [...(byPerson.get(key) ?? []), c])
  }
  return (
    <Card className="p-4">
      <h3 className="text-[15px] font-semibold text-ink">Not on the timeline: no time known</h3>
      <p className="mt-0.5 text-[13px] text-muted">KATHAN does not guess times. These are shown here so nothing is hidden.</p>
      {videos.length > 0 && (
        <div className="mt-3">
          <p className="text-[13px] font-medium text-ink-2">Videos without a recording start time</p>
          <p className="text-xs text-muted">The upload time and the file name are not when a video was filmed. Set the recording start in the Evidence Vault (Edit) and the video appears in the Video recordings lane.</p>
          <ul className="mt-1.5 divide-y divide-line">
            {videos.map((v) => (
              <li key={v.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-1.5 text-[13px]">
                <span className="font-medium tabular text-ink">{v.evidence_code}</span>
                <span className="min-w-0 flex-1 break-words text-ink-2">
                  {v.label}
                  {v.camera && <span className="text-muted"> · {v.camera}</span>}
                </span>
                <Link to={`/cases/${caseId}/evidence?item=${v.id}`} className="inline-flex items-center gap-1 text-xs font-medium text-brand hover:underline">
                  <ExternalLink className="size-3" /> Set recording start
                </Link>
              </li>
            ))}
          </ul>
        </div>
      )}
      {[...byPerson].map(([pid, list]) => (
        <div key={pid} className="mt-3">
          <p className="text-[13px] font-medium text-ink-2">
            {name(pid) ? `${name(pid)}: ` : ''}
            {count(list.length, 'claim')} without a stated time
          </p>
          <ul className="mt-1.5 divide-y divide-line">
            {list.map((c) => (
              <li key={c.id} className="flex items-start gap-3 py-1.5 text-[13px]">
                <span className="w-14 shrink-0 font-medium tabular text-ai">{c.claim_code}</span>
                <span className="min-w-0 flex-1 break-words text-ink">{c.label}</span>
                <Link to={`/cases/${caseId}/statements?id=${c.statement_id}`} className="shrink-0 text-xs font-medium text-brand hover:underline">
                  Statement
                </Link>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </Card>
  )
}
