import { Cctv, Crosshair, Film, Info, Play, RotateCcw, Settings2, Upload, X } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { toast } from 'sonner'
import { EmptyState, ErrorState, LoadingBlock, Spinner } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Card, Field, Input, NativeSelect } from '@/components/ui/primitives'
import { CasePickerPage } from '@/features/cases/CasePickerPage'
import { UploadEvidenceDialog } from '@/features/evidence/components'
import { useAction, useApi } from '@/hooks/useApi'
import { atLeast } from '@/lib/access'
import { api, errorMessage } from '@/lib/api'
import { formatBytes, formatDateTime } from '@/lib/format'
import { cn } from '@/lib/utils'
import { LABEL_NAME, OBJECT_TYPES, parseClock, SEARCH_MODES, VEHICLE_TYPES } from '@/lib/videoIntel'
import type { CaseSummary, VideoAppearance, VideoAppearancePage, VideoItem, VideoJob, VideoWorker } from '@/types/api'
import { FootagePlayer } from './Player'
import { AnalysisSummary, JobProgress, ResultCard, StatusBadge, VideoLibrary, WorkerChip } from './parts'
import { PlateSearch, TargetSearch } from './Targets'

export function VideoIntelligencePage() {
  return (
    <CasePickerPage
      title="AI Video Intelligence"
      description="Find when people and vehicles appear in CCTV footage, search for a particular vehicle by its photograph or registration number, then check each moment in the original video. Results are leads to review, not identifications."
      tab="evidence"
      render={(c) => <VideoWorkspace caseData={c} />}
    />
  )
}

function usePoll(active: boolean, fn: () => void, ms: number) {
  useEffect(() => {
    if (!active) return
    const t = setInterval(fn, ms)
    return () => clearInterval(t)
  }, [active, fn, ms])
}

function VideoWorkspace({ caseData }: { caseData: CaseSummary }) {
  const [params, setParams] = useSearchParams()
  const tz = caseData.timezone
  const canEdit = atLeast(caseData, 'analyst')
  const worker = useApi(() => api.get<VideoWorker>('/video/worker').then((r) => r.data), [])
  const videos = useApi(() => api.get<VideoItem[]>(`/video/cases/${caseData.id}/videos`).then((r) => r.data), [caseData.id])
  const [uploading, setUploading] = useState(false)
  const active = !!videos.data?.some((v) => v.active_job && ['queued', 'running'].includes(v.active_job.status))
  usePoll(active, videos.reload, 2000)
  usePoll(true, worker.reload, 15000)

  const view = params.get('view') === 'targets' ? 'targets' : 'videos'
  const setView = (v: string) =>
    setParams((p) => {
      p.set('view', v)
      return p
    })
  const selectedId = params.get('video') ?? videos.data?.[0]?.id ?? null
  const selected = videos.data?.find((v) => v.id === selectedId) ?? videos.data?.[0] ?? null
  const select = (id: string) =>
    setParams((p) => {
      p.set('video', id)
      p.delete('mode')
      return p
    })

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <div className="inline-flex rounded-lg border border-line bg-surface p-0.5" role="tablist" aria-label="View">
            {[
              { id: 'videos', label: 'Videos', icon: Film },
              { id: 'targets', label: 'Target search', icon: Crosshair },
            ].map((t) => (
              <button
                key={t.id}
                type="button"
                role="tab"
                aria-selected={view === t.id}
                onClick={() => setView(t.id)}
                className={cn('inline-flex h-8 items-center gap-1.5 rounded-md px-3 text-[13px] font-medium', view === t.id ? 'bg-brand text-white' : 'text-ink-2 hover:bg-subtle')}
              >
                <t.icon className="size-4" /> {t.label}
              </button>
            ))}
          </div>
          <WorkerChip worker={worker.data} />
        </div>
        <span className="text-xs text-muted">Everything runs on this computer. No video or image is sent to an outside service.</span>
      </div>
      {worker.data && !worker.data.online && (
        <div className="rounded-lg border border-warn/30 bg-warn-soft px-4 py-3 text-[13px] text-warn">
          The video worker is not running, so analyses will wait in the queue. Start it in Terminal, in the KATHAN folder:{' '}
          <code className="rounded bg-surface px-1.5 py-0.5 font-mono text-xs text-ink">docker compose up -d video-worker</code>
        </div>
      )}
      {view === 'targets' && videos.data && <TargetSearch caseData={caseData} videos={videos.data} />}
      {view === 'targets' && !videos.data && (videos.error ? <ErrorState message={videos.error} onRetry={videos.reload} /> : <LoadingBlock rows={3} />)}
      <div className={cn('grid items-start gap-5 lg:grid-cols-[21rem_minmax(0,1fr)]', view === 'targets' && 'hidden')}>
        <Card className="overflow-hidden lg:sticky lg:top-4">
          <div className="flex items-center justify-between gap-2 border-b border-line px-4 py-3">
            <div>
              <h2 className="text-sm font-semibold text-ink">Video library</h2>
              <p className="text-xs text-muted">CCTV / video evidence of {caseData.case_number}</p>
            </div>
            {canEdit && (
              <Button size="sm" variant="secondary" onClick={() => setUploading(true)}>
                <Upload /> Upload
              </Button>
            )}
          </div>
          {videos.error && <div className="p-4"><ErrorState message={videos.error} onRetry={videos.reload} /></div>}
          {videos.loading && !videos.data && <div className="p-4"><LoadingBlock rows={3} /></div>}
          {videos.data?.length === 0 && (
            <div className="p-4">
              <EmptyState icon={Cctv} title="No videos in this case">
                Upload CCTV footage (MP4, MOV, AVI or MKV, up to 2 GB). It is stored unchanged with a SHA-256 hash, like all evidence.
              </EmptyState>
            </div>
          )}
          {videos.data && videos.data.length > 0 && <VideoLibrary videos={videos.data} selected={selected?.id ?? null} onSelect={select} />}
        </Card>
        {selected ? (
          <VideoPanel key={selected.id} video={selected} videos={videos.data ?? []} caseId={caseData.id} tz={tz} canEdit={canEdit} onChanged={videos.reload} />
        ) : (
          videos.data && <Card className="p-10 text-center text-sm text-muted">Upload a video to begin.</Card>
        )}
      </div>
      {uploading && (
        <UploadEvidenceDialog
          caseId={caseData.id}
          tz={tz}
          category="video"
          needsReview={caseData.my_role === 'editor'}
          onClose={() => setUploading(false)}
          onUploaded={(item) => {
            setUploading(false)
            void videos.reload()
            if (item.approval_status === 'approved') select(item.id)
            else toast.info('The video waits for the case owner’s approval before it can be analysed.')
          }}
        />
      )}
    </div>
  )
}

function VideoPanel({
  video, videos, caseId, tz, canEdit, onChanged,
}: { video: VideoItem; videos: VideoItem[]; caseId: string; tz: string; canEdit: boolean; onChanged: () => void }) {
  const job = video.active_job
  const done = video.analysis
  const live = job && (job.status === 'queued' || job.status === 'running')
  const { busy, run } = useAction()
  const cancel = () =>
    run(async () => {
      try {
        await api.post(`/video/jobs/${job!.id}/cancel`)
        onChanged()
      } catch (e) {
        toast.error(errorMessage(e))
      }
    })

  return (
    <div className="min-w-0 space-y-5">
      <Card className="p-5">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="truncate text-lg font-semibold text-ink">{video.title}</h2>
              <StatusBadge item={video} />
            </div>
            <p className="mt-1 text-xs text-muted">
              <span className="font-mono">{video.label}</span> · {video.original_filename} · {formatBytes(video.file_size)} · SHA-256{' '}
              <span className="font-mono" title={video.sha256}>{video.sha256.slice(0, 16)}…</span>
            </p>
            <p className="mt-0.5 text-xs text-muted">
              {video.camera_id ? `Camera ${video.camera_id}` : 'Camera ID not recorded'}
              {video.camera_location && ` · ${video.camera_location}`} ·{' '}
              {video.recording_started_at ? `Recording started ${formatDateTime(video.recording_started_at, tz, { seconds: true })}` : 'Recording start unknown, so only video times can be shown'}
            </p>
          </div>
          {canEdit && !live && <AnalyseControls video={video} again={!!done} onStarted={onChanged} />}
        </div>
        {live && (
          <div className="mt-5 border-t border-line pt-5">
            <div className="mb-3 flex items-center justify-between gap-2">
              <h3 className="text-sm font-semibold text-ink">{job.status === 'queued' ? 'Queued' : 'Analysing'}</h3>
              {canEdit && (
                <Button size="xs" variant="ghost" onClick={cancel} disabled={busy || job.cancel_requested}>
                  <X /> {job.cancel_requested ? 'Cancelling…' : 'Cancel'}
                </Button>
              )}
            </div>
            <JobProgress job={job} />
          </div>
        )}
        {job && (job.status === 'failed' || job.status === 'cancelled') && (
          <div className={cn('mt-5 rounded-md px-4 py-3 text-[13px]', job.status === 'failed' ? 'bg-danger-soft text-danger' : 'bg-subtle text-ink-2')}>
            {job.status === 'failed' ? <>The analysis failed: {job.error}</> : 'The last analysis was cancelled.'}
            {done && ' The results of the previous analysis are shown below.'}
          </div>
        )}
        {done && !live && (
          <div className="mt-5 border-t border-line pt-5">
            <AnalysisSummary job={done} />
          </div>
        )}
      </Card>
      {done ? (
        <SearchPanel video={video} videos={videos} caseId={caseId} job={done} tz={tz} canEdit={canEdit} />
      ) : (
        !live && (
          <Card className="p-8 text-center">
            <Film className="mx-auto size-8 text-faint" />
            <p className="mt-3 text-sm font-medium text-ink">This video has not been analysed yet</p>
            <p className="mx-auto mt-1 max-w-md text-[13px] text-muted">
              {canEdit ? 'Choose Analyse video. ' : 'Someone with the Analyst role or higher can start an analysis. '}
              The worker detects and tracks people and vehicles frame by frame and records exactly when each one is visible.
            </p>
          </Card>
        )
      )}
    </div>
  )
}

function AnalyseControls({ video, again, onStarted }: { video: VideoItem; again: boolean; onStarted: () => void }) {
  const [open, setOpen] = useState(false)
  const [form, setForm] = useState({ sample_fps: '5', model: 'yolo26n.pt', image_size: '960' })
  const { busy, run } = useAction()
  const start = () =>
    run(async () => {
      try {
        await api.post<VideoJob>(`/video/videos/${video.id}/analyse`, {
          sample_fps: Number(form.sample_fps), model: form.model, image_size: Number(form.image_size),
        })
        setOpen(false)
        onStarted()
      } catch (e) {
        toast.error(errorMessage(e))
      }
    })
  return (
    <div className="flex flex-col items-end gap-2">
      <div className="flex gap-2">
        <Button size="sm" variant="ghost" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
          <Settings2 /> Settings
        </Button>
        <Button size="sm" onClick={start} disabled={busy}>
          {busy ? <Spinner /> : again ? <RotateCcw /> : <Play />} {again ? 'Analyse again' : 'Analyse video'}
        </Button>
      </div>
      {open && (
        <div className="grid w-full max-w-xl gap-3 rounded-md border border-line bg-canvas p-3 sm:grid-cols-3">
          <Field label="Frames analysed per second" hint="More finds brief appearances; slower.">
            <NativeSelect value={form.sample_fps} onChange={(e) => setForm({ ...form, sample_fps: e.target.value })}>
              <option value="2">2 per second</option>
              <option value="5">5 per second</option>
              <option value="10">10 per second</option>
              <option value="15">15 per second</option>
            </NativeSelect>
          </Field>
          <Field label="Model" hint="Larger: more accurate, slower.">
            <NativeSelect value={form.model} onChange={(e) => setForm({ ...form, model: e.target.value })}>
              <option value="yolo26n.pt">YOLO26 nano (fastest)</option>
              <option value="yolo26s.pt">YOLO26 small</option>
              <option value="yolo26m.pt">YOLO26 medium</option>
            </NativeSelect>
          </Field>
          <Field label="Detector resolution" hint="Higher finds small, distant objects.">
            <NativeSelect value={form.image_size} onChange={(e) => setForm({ ...form, image_size: e.target.value })}>
              <option value="640">640 px</option>
              <option value="960">960 px</option>
              <option value="1280">1280 px</option>
            </NativeSelect>
          </Field>
          <p className="text-[11px] text-muted sm:col-span-3">A model other than nano is downloaded once (official Ultralytics release) the first time it is used. Only the model file is downloaded; no evidence leaves this computer.</p>
        </div>
      )}
    </div>
  )
}

const PAGE = 48

function SearchPanel({
  video, videos, caseId, job, tz, canEdit,
}: { video: VideoItem; videos: VideoItem[]; caseId: string; job: VideoJob; tz: string; canEdit: boolean }) {
  const [params, setParams] = useSearchParams()
  const mode = params.get('mode') ?? 'person'
  const setMode = (m: string) =>
    setParams((p) => {
      p.set('mode', m)
      return p
    })
  const [vehicleType, setVehicleType] = useState('')
  const [objectType, setObjectType] = useState('')
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [minConf, setMinConf] = useState('0')
  const [review, setReview] = useState('')
  const [sort, setSort] = useState('time')
  const [limit, setLimit] = useState(PAGE)
  const [open, setOpen] = useState<VideoAppearance | null>(null)
  const modeInfo = SEARCH_MODES.find((m) => m.id === mode) ?? SEARCH_MODES[0]
  const start = parseClock(from)
  const end = parseClock(to)
  const badTime = (from.trim() && start === null) || (to.trim() && end === null)

  const query = useMemo(() => {
    const q: Record<string, string | number> = { sort, limit, min_confidence: Number(minConf) }
    if (mode === 'person') q.category = 'person'
    if (mode === 'vehicle') q.category = 'vehicle'
    if (mode === 'vehicle' && vehicleType) q.label = vehicleType
    if (mode === 'object') q.category = 'object'
    if (mode === 'object' && objectType) q.label = objectType
    if (start !== null) q.start = start
    if (end !== null) q.end = end
    if (review) q.review_status = review
    return q
  }, [end, limit, minConf, mode, objectType, review, sort, start, vehicleType])
  const results = useApi(
    () => (modeInfo.available && mode !== 'plate' && !badTime ? api.get<VideoAppearancePage>(`/video/jobs/${job.id}/appearances`, { params: query }).then((r) => r.data) : Promise.resolve(null)),
    [job.id, JSON.stringify(query), modeInfo.available, badTime],
  )
  const counts = job.counts
  const people = counts.person ?? 0
  const vehicles = VEHICLE_TYPES.reduce((n, v) => n + (counts[v.id] ?? 0), 0)
  const objects = OBJECT_TYPES.reduce((n, o) => n + (counts[o.id] ?? 0), 0)
  const searchedObjects = job.stats.model?.classes?.includes('laptop') ?? false
  const noun =
    mode === 'person' ? 'person'
    : mode === 'object' ? (objectType ? (LABEL_NAME[objectType] ?? objectType).toLowerCase() : 'object')
    : vehicleType ? (LABEL_NAME[vehicleType] ?? vehicleType).toLowerCase() : 'vehicle'

  return (
    <Card className="p-5">
      <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-ink">Search this video</h2>
          <p className="text-xs text-muted">
            {people} person, {vehicles} vehicle and {objects} object appearance{people + vehicles + objects === 1 ? '' : 's'} were found by the analysis.
          </p>
        </div>
      </div>
      <div className="scroll-thin -mx-1 mb-4 flex gap-1.5 overflow-x-auto px-1 pb-1" role="tablist" aria-label="Search for">
        {SEARCH_MODES.map((m) => (
          <button
            key={m.id}
            type="button"
            role="tab"
            aria-selected={mode === m.id}
            onClick={() => setMode(m.id)}
            className={cn(
              'inline-flex h-9 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full border px-3.5 text-[13px] font-medium transition-colors',
              mode === m.id ? 'border-brand bg-brand text-white' : 'border-line bg-surface text-ink-2 hover:border-brand/40 hover:text-ink',
              !m.available && mode !== m.id && 'text-faint',
            )}
          >
            <m.icon className="size-4" /> {m.label}
            {!m.available && !m.onPersonCard && <span className={cn('rounded px-1 text-[10px] uppercase', mode === m.id ? 'bg-white/20' : 'bg-subtle')}>Next stage</span>}
          </button>
        ))}
      </div>

      {mode === 'plate' ? (
        <PlateSearch caseId={caseId} videos={videos} onlyVideo={video.id} tz={tz} canEdit={canEdit} />
      ) : !modeInfo.available ? (
        <div className="flex gap-3 rounded-lg border border-line bg-canvas p-4 text-[13px] text-ink-2">
          <Info className="mt-0.5 size-4 shrink-0 text-brand" />
          <div>
            <p className="font-medium text-ink">{modeInfo.onPersonCard ? 'Face search by reference photo' : `${modeInfo.label} search is not available yet`}</p>
            <p className="mt-1 text-muted">{modeInfo.note}</p>
            {modeInfo.onPersonCard && <Link to={`/cases/${caseId}/overview`} className="mt-2 inline-block font-medium text-brand hover:underline">Open the case overview</Link>}
          </div>
        </div>
      ) : (
        <>
          {mode === 'object' && !searchedObjects && (
            <div className="mb-3 flex gap-2 rounded-md border border-warn/40 bg-warn-soft px-3 py-2 text-[13px] text-warn">
              <Info className="mt-0.5 size-4 shrink-0" />
              This video was analysed before KATHAN looked for objects. Analyse it again to find laptops, bags, chairs and phones.
            </div>
          )}
          {mode === 'object' && (
            <div className="mb-3 flex flex-wrap gap-1.5">
              {[{ id: '', label: 'All objects' }, ...OBJECT_TYPES].map((o) => (
                <button
                  key={o.id || 'all'}
                  type="button"
                  onClick={() => { setObjectType(o.id); setLimit(PAGE) }}
                  className={cn(
                    'inline-flex h-8 items-center gap-1.5 rounded-md border px-2.5 text-xs font-medium',
                    objectType === o.id ? 'border-brand bg-brand-soft text-brand-strong' : 'border-line text-ink-2 hover:bg-subtle',
                  )}
                >
                  {o.label} <span className="text-faint">{o.id ? (counts[o.id] ?? 0) : objects}</span>
                </button>
              ))}
            </div>
          )}
          {mode === 'vehicle' && (
            <div className="mb-3 flex flex-wrap gap-1.5">
              {[{ id: '', label: 'All vehicles', icon: null as null | (typeof VEHICLE_TYPES)[number]['icon'] }, ...VEHICLE_TYPES].map((v) => {
                const n = v.id ? (counts[v.id] ?? 0) : vehicles
                return (
                  <button
                    key={v.id || 'all'}
                    type="button"
                    onClick={() => { setVehicleType(v.id); setLimit(PAGE) }}
                    className={cn(
                      'inline-flex h-8 items-center gap-1.5 rounded-md border px-2.5 text-xs font-medium',
                      vehicleType === v.id ? 'border-brand bg-brand-soft text-brand-strong' : 'border-line text-ink-2 hover:bg-subtle',
                    )}
                  >
                    {v.icon && <v.icon className="size-3.5" />} {v.label} <span className="text-faint">{n}</span>
                  </button>
                )
              })}
            </div>
          )}
          <div className="mb-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
            <Field label="From (video time)">
              <Input value={from} onChange={(e) => { setFrom(e.target.value); setLimit(PAGE) }} placeholder="e.g. 2:30" className={cn(from && start === null && 'border-danger')} />
            </Field>
            <Field label="To (video time)">
              <Input value={to} onChange={(e) => { setTo(e.target.value); setLimit(PAGE) }} placeholder="e.g. 10:00" className={cn(to && end === null && 'border-danger')} />
            </Field>
            <Field label="Detector confidence">
              <NativeSelect value={minConf} onChange={(e) => { setMinConf(e.target.value); setLimit(PAGE) }}>
                <option value="0">Any</option>
                <option value="0.3">30% or more</option>
                <option value="0.5">50% or more</option>
                <option value="0.7">70% or more</option>
              </NativeSelect>
            </Field>
            <Field label="Review">
              <NativeSelect value={review} onChange={(e) => { setReview(e.target.value); setLimit(PAGE) }}>
                <option value="">All</option>
                <option value="unreviewed">Not reviewed</option>
                <option value="needs_review">Requires review</option>
                <option value="confirmed">Investigator confirmed</option>
                <option value="rejected">Rejected</option>
              </NativeSelect>
            </Field>
            <Field label="Sort by">
              <NativeSelect value={sort} onChange={(e) => setSort(e.target.value)}>
                <option value="time">Time in video</option>
                <option value="confidence">Confidence</option>
                <option value="duration">Longest visible</option>
              </NativeSelect>
            </Field>
          </div>
          {badTime && <p className="mb-3 text-xs text-danger">Write times as minutes:seconds (2:30) or seconds (150).</p>}
          {results.error && <ErrorState message={results.error} onRetry={results.reload} />}
          {results.loading && !results.data && <LoadingBlock rows={3} />}
          {results.data && (
            <>
              <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
                <p className="text-[13px] font-medium text-ink">
                  {results.data.total === 0
                    ? `No ${noun} appearances match.`
                    : `${results.data.total} ${noun} appearance${results.data.total === 1 ? '' : 's'} found`}
                </p>
                <p className="text-xs text-muted">One object can have several appearances if it left the view for more than 2 s.</p>
              </div>
              <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
                {results.data.items.map((a) => (
                  <ResultCard key={a.id} a={a} tz={tz} onOpen={() => setOpen(a)} />
                ))}
              </div>
              {results.data.total > results.data.items.length && (
                <div className="mt-4 text-center">
                  <Button variant="secondary" size="sm" onClick={() => setLimit((l) => l + PAGE)} disabled={results.loading}>
                    {results.loading ? <Spinner /> : `Show more (${results.data.total - results.data.items.length} left)`}
                  </Button>
                </div>
              )}
            </>
          )}
        </>
      )}
      {open && (
        <FootagePlayer
          appearance={open}
          video={video}
          job={job}
          tz={tz}
          canEdit={canEdit}
          onClose={() => setOpen(null)}
          onChanged={(next) => {
            setOpen(next)
            results.setData((d) => (d ? { ...d, items: d.items.map((x) => (x.id === next.id ? next : x)) } : d))
          }}
        />
      )}
    </Card>
  )
}
