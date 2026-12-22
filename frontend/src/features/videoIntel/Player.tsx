import { ChevronLeft, ChevronRight, Download, Eye, EyeOff, Rewind, Scissors, SkipBack } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { toast } from 'sonner'
import { ErrorState, LoadingBlock, Spinner } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent } from '@/components/ui/dialog'
import { NativeSelect, Textarea } from '@/components/ui/primitives'
import { useAction, useApi } from '@/hooks/useApi'
import { api, downloadFile, errorMessage } from '@/lib/api'
import { formatDateTime } from '@/lib/format'
import { cn } from '@/lib/utils'
import { boxesAt, clock, LABEL_NAME, ordinal, percent, pictureRect, REVIEW } from '@/lib/videoIntel'
import type { VideoAppearance, VideoDetection, VideoItem, VideoJob, VideoReviewEntry, VideoReviewStatus } from '@/types/api'
import { AppearanceImage, ReviewBadge } from './parts'

const PREROLL = 3 // seconds shown before the appearance starts
const BRAND = '#087d73'

export function FootagePlayer({
  appearance,
  video,
  job,
  tz,
  canEdit,
  onClose,
  onChanged,
}: {
  appearance: VideoAppearance
  video: VideoItem
  job: VideoJob
  tz: string
  canEdit: boolean
  onClose: () => void
  onChanged: (a: VideoAppearance) => void
}) {
  const [a, setA] = useState(appearance)
  const link = useApi(() => api.post<{ token: string }>(`/evidence/${video.id}/media-link`).then((r) => r.data), [video.id])
  const src = link.data ? `${api.defaults.baseURL}/evidence/${video.id}/media?token=${encodeURIComponent(link.data.token)}` : null
  const videoRef = useRef<HTMLVideoElement>(null)
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const [failed, setFailed] = useState(false)
  const [now, setNow] = useState(Math.max(0, a.start_seconds - PREROLL))
  const [showBoxes, setShowBoxes] = useState(true)

  // Boxes are loaded two minutes at a time around the playhead.
  const bucket = Math.floor(now / 60)
  const windowStart = Math.max(0, bucket * 60 - 30)
  const boxes = useApi(
    () => api.get<VideoDetection[]>(`/video/jobs/${job.id}/detections`, { params: { start: windowStart, end: windowStart + 120 } }).then((r) => r.data),
    [job.id, windowStart],
  )
  const fps = job.stats.source_fps || job.video_info?.fps || 25
  const step = job.stats.sample_every_n_frames || 1
  const tolerance = (step / fps) * 0.6 + 0.01
  const frameW = job.video_info?.width ?? 0
  const frameH = job.video_info?.height ?? 0

  const draw = useCallback(() => {
    const v = videoRef.current
    const c = canvasRef.current
    if (!v || !c) return
    const w = v.clientWidth
    const h = v.clientHeight
    const ratio = window.devicePixelRatio || 1
    if (c.width !== Math.round(w * ratio) || c.height !== Math.round(h * ratio)) {
      c.width = Math.round(w * ratio)
      c.height = Math.round(h * ratio)
    }
    const ctx = c.getContext('2d')
    if (!ctx) return
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0)
    ctx.clearRect(0, 0, w, h)
    if (!showBoxes || !boxes.data) return
    const rect = pictureRect(w, h, frameW || v.videoWidth, frameH || v.videoHeight)
    ctx.font = '600 11px ui-sans-serif, system-ui, sans-serif'
    for (const d of boxesAt(boxes.data, v.currentTime, tolerance)) {
      const mine = d.appearance_id === a.id
      const [x1, y1, x2, y2] = d.box
      const x = rect.x + x1 * rect.scale
      const y = rect.y + y1 * rect.scale
      const bw = (x2 - x1) * rect.scale
      const bh = (y2 - y1) * rect.scale
      ctx.lineWidth = mine ? 3 : 1.5
      ctx.strokeStyle = mine ? BRAND : 'rgba(255,255,255,0.75)'
      ctx.setLineDash(mine ? [] : [4, 3])
      ctx.strokeRect(x, y, bw, bh)
      ctx.setLineDash([])
      const text = `${LABEL_NAME[d.label] ?? d.label} · track ${d.track_id} · ${percent(d.confidence)}`
      const tw = ctx.measureText(text).width + 8
      ctx.fillStyle = mine ? BRAND : 'rgba(32,41,39,0.75)'
      ctx.fillRect(x, Math.max(0, y - 17), tw, 17)
      ctx.fillStyle = '#fff'
      ctx.fillText(text, x + 4, Math.max(12, y - 5))
    }
  }, [a.id, boxes.data, frameH, frameW, showBoxes, tolerance])

  useEffect(() => {
    let raf = 0
    const loop = () => {
      draw()
      const v = videoRef.current
      if (v) setNow((prev) => (Math.abs(prev - v.currentTime) > 0.05 ? v.currentTime : prev))
      raf = requestAnimationFrame(loop)
    }
    raf = requestAnimationFrame(loop)
    return () => cancelAnimationFrame(raf)
  }, [draw])

  const seek = (t: number, play = false) => {
    const v = videoRef.current
    if (!v) return
    v.currentTime = Math.max(0, Math.min(t, v.duration || t))
    if (play) void v.play().catch(() => undefined)
  }
  const frame = (dir: number) => {
    const v = videoRef.current
    if (!v) return
    v.pause()
    seek(v.currentTime + dir / fps)
  }

  const recorded = video.recording_started_at ? new Date(new Date(video.recording_started_at).getTime() + now * 1000).toISOString() : null
  const inside = now >= a.start_seconds - tolerance && now <= a.end_seconds + tolerance

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent
        title={`${LABEL_NAME[a.label] ?? a.label} · Appearance ${a.number}`}
        description={`${video.label} · ${video.title} — ${clock(a.start_seconds)} to ${clock(a.end_seconds)} of the video`}
        className="max-w-6xl"
      >
        <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_20rem]">
          <div className="min-w-0">
            <div className="relative overflow-hidden rounded-lg bg-ink">
              {link.error || failed ? (
                <div className="p-4">
                  <ErrorState message={link.error ?? 'The video could not be played. The link may have expired, or this format needs the playable copy made by the analysis.'} onRetry={() => { setFailed(false); void link.reload() }} />
                </div>
              ) : src ? (
                <>
                  <video
                    ref={videoRef}
                    src={src}
                    controls
                    playsInline
                    preload="auto"
                    className="block aspect-video w-full bg-ink"
                    onLoadedMetadata={() => seek(Math.max(0, a.start_seconds - PREROLL), true)}
                    onError={() => setFailed(true)}
                  />
                  <canvas ref={canvasRef} className="pointer-events-none absolute inset-0 size-full" />
                </>
              ) : (
                <div className="aspect-video w-full animate-pulse bg-ink/80" />
              )}
            </div>
            <div className="mt-3 flex flex-wrap items-center gap-2">
              <Button size="sm" variant="secondary" onClick={() => seek(a.start_seconds, true)}>
                <SkipBack /> Appearance start
              </Button>
              <Button size="sm" variant="secondary" onClick={() => seek(a.start_seconds - 10, true)}>
                <Rewind /> From 10 s before
              </Button>
              <Button size="sm" variant="ghost" onClick={() => frame(-1)} title="Previous frame" aria-label="Previous frame">
                <ChevronLeft />
              </Button>
              <Button size="sm" variant="ghost" onClick={() => frame(1)} title="Next frame" aria-label="Next frame">
                <ChevronRight />
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setShowBoxes((s) => !s)}>
                {showBoxes ? <EyeOff /> : <Eye />} {showBoxes ? 'Hide boxes' : 'Show boxes'}
              </Button>
              <span className="ml-auto text-right font-mono text-xs text-ink-2 tabular">
                {clock(now)} <span className="text-faint">video time</span>
                {recorded && <span className="block text-muted">{formatDateTime(recorded, tz, { seconds: true })} recorded</span>}
              </span>
            </div>
            <p className={cn('mt-2 text-xs', inside ? 'text-brand-strong' : 'text-muted')}>
              {inside ? 'The highlighted box is this appearance.' : 'Outside this appearance. Dashed boxes are other tracked objects.'} Boxes are drawn on the analysed
              frames ({step === 1 ? 'every frame' : `every ${ordinal(step)} frame`}); between them none is shown.
            </p>
          </div>

          <div className="min-w-0 space-y-4 text-[13px]">
            <AppearanceImage appearance={a} kind="frame" className="aspect-video w-full rounded-md" />
            <div className="flex items-center justify-between gap-2">
              <ReviewBadge status={a.review_status} />
              <span className="text-xs text-muted">Confidence {percent(a.max_confidence)} (mean {percent(a.mean_confidence)})</span>
            </div>
            <p className="text-xs leading-relaxed text-muted">{a.explanation}</p>
            <Timestamps a={a} video={video} job={job} tz={tz} />
            {canEdit && <ClipMaker appearance={a} />}
            {canEdit && (
              <ReviewBox
                appearance={a}
                onSaved={(next) => {
                  setA(next)
                  onChanged(next)
                }}
              />
            )}
            <ReviewHistory appearanceId={a.id} version={`${a.review_status}${a.reviewed_at ?? ''}`} tz={tz} />
          </div>
        </div>
      </DialogContent>
    </Dialog>
  )
}

function Timestamps({ a, video, job, tz }: { a: VideoAppearance; video: VideoItem; job: VideoJob; tz: string }) {
  const rows: [string, string][] = [
    ['Video time', `${clock(a.start_seconds)} – ${clock(a.end_seconds)}`],
    ['Frames', `${a.start_frame.toLocaleString()} – ${a.end_frame.toLocaleString()} (best: ${a.best_frame.toLocaleString()})`],
    [
      'Recorded date and time',
      a.recorded_start
        ? `${formatDateTime(a.recorded_start, tz, { seconds: true })} – ${formatDateTime(a.recorded_end, tz, { seconds: true })}`
        : 'Unknown: enter the camera’s recording start in the Evidence Vault',
    ],
    ['Analysed', job.finished_at ? formatDateTime(job.finished_at, tz, { seconds: true }) : '—'],
    ['Evidence', `${video.label} · SHA-256 ${video.sha256.slice(0, 12)}…`],
  ]
  return (
    <dl className="space-y-1.5 rounded-md bg-canvas p-3 text-xs">
      {rows.map(([k, v]) => (
        <div key={k} className="grid grid-cols-[7.5rem_1fr] gap-2">
          <dt className="text-muted">{k}</dt>
          <dd className="break-words text-ink">{v}</dd>
        </div>
      ))}
      {video.recording_started_at && <p className="pt-1 text-faint">Recorded time = recording start entered by an investigator + video time. It is not read from the camera overlay.</p>}
    </dl>
  )
}

function ClipMaker({ appearance }: { appearance: VideoAppearance }) {
  const [around, setAround] = useState('5')
  const [job, setJob] = useState<VideoJob | null>(null)
  const { busy, run } = useAction()

  useEffect(() => {
    if (!job || job.status === 'completed' || job.status === 'failed' || job.status === 'cancelled') return
    const t = setTimeout(() => {
      void api.get<VideoJob>(`/video/jobs/${job.id}`).then((r) => setJob(r.data)).catch(() => undefined)
    }, 1500)
    return () => clearTimeout(t)
  }, [job])

  const start = () =>
    run(async () => {
      try {
        const r = await api.post<VideoJob>(`/video/appearances/${appearance.id}/clip`, { before: Number(around), after: Number(around) })
        setJob(r.data)
      } catch (e) {
        toast.error(errorMessage(e))
      }
    })

  return (
    <div className="rounded-md border border-line p-3">
      <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-ink">
        <Scissors className="size-3.5" /> Extract a clip
      </div>
      {!job || job.status === 'failed' || job.status === 'cancelled' ? (
        <div className="flex items-center gap-2">
          <NativeSelect value={around} onChange={(e) => setAround(e.target.value)} className="h-8 flex-1 text-xs" aria-label="Seconds around the appearance">
            <option value="2">2 s before and after</option>
            <option value="5">5 s before and after</option>
            <option value="15">15 s before and after</option>
            <option value="30">30 s before and after</option>
          </NativeSelect>
          <Button size="sm" onClick={start} disabled={busy}>
            {busy ? <Spinner /> : 'Extract'}
          </Button>
        </div>
      ) : job.status === 'completed' ? (
        <div className="space-y-2">
          <Button size="sm" className="w-full" onClick={() => void downloadFile(`/video/jobs/${job.id}/clip`, 'clip.mp4').catch((e) => toast.error(errorMessage(e)))}>
            <Download /> Download clip ({clock(job.params.start ?? 0)} – {clock(job.params.end ?? 0)})
          </Button>
          <p className="break-all text-[11px] text-faint">Clip SHA-256 {job.output_sha256}</p>
        </div>
      ) : (
        <p className="flex items-center gap-2 text-xs text-muted">
          <Spinner /> {job.status === 'queued' ? 'Waiting for the video worker…' : 'Cutting the clip…'}
        </p>
      )}
      {job?.error && <p className="mt-2 text-xs text-danger">{job.error}</p>}
      <p className="mt-2 text-[11px] leading-relaxed text-faint">A new MP4 file is made. The original evidence is not changed, and the request and download are recorded in the audit log.</p>
    </div>
  )
}

const DECISIONS: { status: VideoReviewStatus; label: string; className: string }[] = [
  { status: 'confirmed', label: 'Confirm', className: 'border-ok/40 text-ok hover:bg-ok-soft' },
  { status: 'needs_review', label: 'Requires review', className: 'border-warn/40 text-warn hover:bg-warn-soft' },
  { status: 'rejected', label: 'Reject', className: 'border-danger/40 text-danger hover:bg-danger-soft' },
]

function ReviewBox({ appearance, onSaved }: { appearance: VideoAppearance; onSaved: (a: VideoAppearance) => void }) {
  const [note, setNote] = useState('')
  const { busy, run } = useAction()
  const save = (status: VideoReviewStatus) =>
    run(async () => {
      try {
        const r = await api.post<VideoAppearance>(`/video/appearances/${appearance.id}/review`, { status, note })
        setNote('')
        onSaved(r.data)
        toast.success(`Marked as ${REVIEW[status].label.toLowerCase()}`)
      } catch (e) {
        toast.error(errorMessage(e))
      }
    })
  return (
    <div className="rounded-md border border-line p-3">
      <div className="mb-1 text-xs font-semibold text-ink">Investigator review</div>
      <p className="mb-2 text-[11px] leading-relaxed text-muted">
        Is this a correct detection, relevant to the case? A detection and its confidence are not an identification.
      </p>
      <Textarea value={note} onChange={(e) => setNote(e.target.value)} rows={2} maxLength={1000} placeholder="Note (optional): what you checked" className="mb-2 text-xs" />
      <div className="grid grid-cols-3 gap-1.5">
        {DECISIONS.map((d) => (
          <button
            key={d.status}
            type="button"
            disabled={busy || appearance.review_status === d.status}
            onClick={() => void save(d.status)}
            className={cn('h-8 rounded-md border text-xs font-medium transition-colors disabled:opacity-40', d.className)}
          >
            {d.label}
          </button>
        ))}
      </div>
    </div>
  )
}

function ReviewHistory({ appearanceId, version, tz }: { appearanceId: string; version: string; tz: string }) {
  const history = useApi(() => api.get<VideoReviewEntry[]>(`/video/appearances/${appearanceId}/reviews`).then((r) => r.data), [appearanceId, version])
  if (history.loading && !history.data) return <LoadingBlock rows={1} />
  if (!history.data?.length) return null
  return (
    <div>
      <div className="mb-1.5 text-xs font-semibold text-ink">Review history</div>
      <ol className="space-y-1.5">
        {history.data.map((h, i) => (
          <li key={i} className="text-xs text-muted">
            <span className="text-ink">{h.by}</span>: {h.to ? REVIEW[h.to].label : '—'} · {formatDateTime(h.at, tz)}
            {h.note && <span className="block italic">“{h.note}”</span>}
          </li>
        ))}
      </ol>
    </div>
  )
}
