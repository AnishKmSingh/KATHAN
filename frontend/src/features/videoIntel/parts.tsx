import { Check, CircleAlert, Clock, Cpu, Film, ImageOff, Loader2, Play, RectangleHorizontal, ShieldCheck, SkipForward } from 'lucide-react'
import { Badge } from '@/components/ui/primitives'
import { formatDateTime, humanizeSeconds } from '@/lib/format'
import { cn } from '@/lib/utils'
import { ANALYSIS_STAGES, clock, duration, LABEL_NAME, ordinal, percent, PLATE_STATUS, plateDisplay, REVIEW, stageState } from '@/lib/videoIntel'
import type { VideoAppearance, VideoItem, VideoJob, VideoReviewStatus, VideoWorker } from '@/types/api'
import { PlateEvidencePanel } from './PlateEvidence'
import { useAuthImage } from './useAuthImage'

export function AppearanceImage({ appearance, kind = 'crop', className }: { appearance: VideoAppearance; kind?: 'crop' | 'frame' | 'plate'; className?: string }) {
  const has = kind === 'crop' ? appearance.has_crop : kind === 'plate' ? appearance.has_plate_crop : appearance.has_frame
  const src = useAuthImage(has ? `/video/appearances/${appearance.id}/image?kind=${kind}` : null)
  if (src === undefined) return <div className={cn('animate-pulse bg-subtle', className)} />
  if (!src)
    return (
      <div className={cn('flex items-center justify-center bg-subtle text-faint', className)}>
        <ImageOff className="size-5" />
      </div>
    )
  const what = kind === 'plate' ? 'number plate of ' : ''
  return <img src={src} alt={`${what}${LABEL_NAME[appearance.label] ?? appearance.label}, appearance ${appearance.number}`} className={cn('bg-ink object-contain', className)} />
}

/** The plate reading of a vehicle appearance, with how sure the reading is. Nothing when plates were not read. */
export function PlateInfo({ a, compact = false }: { a: VideoAppearance; compact?: boolean }) {
  if (!a.plate_status) return null
  const s = PLATE_STATUS[a.plate_status]
  const text = a.plate_text ? plateDisplay(a.plate_text) : a.plate_partial ? `${a.plate_partial} (partial)` : null
  return (
    <div className="flex min-w-0 items-center gap-2">
      {a.has_plate_crop && !compact && <AppearanceImage appearance={a} kind="plate" className="h-8 w-24 shrink-0 rounded border border-line" />}
      <div className="min-w-0">
        {text && (
          <div className="flex items-center gap-1 font-mono text-[13px] font-semibold tracking-wide text-ink">
            <RectangleHorizontal className="size-3.5 shrink-0 text-faint" /> {text}
          </div>
        )}
        <Badge className={cn('text-[10.5px]', s.tone)} title={s.hint}>
          {s.label}
          {a.plate_text && a.plate_frames != null
            ? ` · ${a.plate_frames} frame${a.plate_frames === 1 ? '' : 's'} combined`
            : a.plate_text && a.plate_reads
              ? ` · ${a.plate_support}/${a.plate_reads} frames`
              : ''}
        </Badge>
        {a.plate_masked && a.plate_masked.includes('?') && (
          <div className="mt-0.5 font-mono text-[11px] text-warn" title="Characters the frames did not agree on are shown as ?">
            Agreed so far: {a.plate_masked}
          </div>
        )}
      </div>
    </div>
  )
}

export function WorkerChip({ worker }: { worker: VideoWorker | null }) {
  if (!worker) return null
  if (!worker.online)
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full bg-warn-soft px-2.5 py-1 text-xs font-medium text-warn" title="Start it with: docker compose up -d video-worker">
        <CircleAlert className="size-3.5" /> Video worker not running
      </span>
    )
  const d = worker.details
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full bg-brand-soft px-2.5 py-1 text-xs font-medium text-brand-strong" title={`Ultralytics ${d.ultralytics ?? ''}, PyTorch ${d.torch ?? ''}`}>
      <span className="relative flex size-2">
        <span className="absolute inline-flex size-full animate-ping rounded-full bg-brand opacity-50" />
        <span className="relative inline-flex size-2 rounded-full bg-brand" />
      </span>
      Video worker online · {(d.device ?? 'cpu').toUpperCase()} · {d.model ?? 'model'}
      {worker.queued_jobs > 0 && <span className="text-brand"> · {worker.queued_jobs} queued</span>}
    </span>
  )
}

export function StatusBadge({ item }: { item: VideoItem }) {
  const job = item.active_job ?? item.analysis
  if (!job) return <Badge className="bg-subtle text-muted">Not analysed</Badge>
  const map: Record<string, [string, string]> = {
    queued: ['Queued', 'bg-info-soft text-info'],
    running: ['Analysing', 'bg-brand-soft text-brand-strong'],
    completed: ['Analysed', 'bg-ok-soft text-ok'],
    failed: ['Failed', 'bg-danger-soft text-danger'],
    cancelled: ['Cancelled', 'bg-subtle text-muted'],
  }
  const [label, tone] = map[job.status]
  return (
    <Badge className={tone}>
      {job.status === 'running' && <Loader2 className="animate-spin" />}
      {label}
      {job.status === 'running' && job.percent != null && ` ${Math.floor(job.percent)}%`}
    </Badge>
  )
}

export function VideoLibrary({ videos, selected, onSelect }: { videos: VideoItem[]; selected: string | null; onSelect: (id: string) => void }) {
  return (
    <ul className="divide-y divide-line">
      {videos.map((v) => {
        const info = v.analysis?.video_info ?? v.active_job?.video_info
        return (
          <li key={v.id}>
            <button
              type="button"
              onClick={() => onSelect(v.id)}
              className={cn(
                'flex w-full gap-3 px-4 py-3 text-left transition-colors hover:bg-canvas',
                selected === v.id && 'bg-brand-soft/60 shadow-[inset_3px_0_0] shadow-brand hover:bg-brand-soft/60',
              )}
            >
              <span className={cn('mt-0.5 flex size-9 shrink-0 items-center justify-center rounded-md', selected === v.id ? 'bg-brand text-white' : 'bg-subtle text-muted')}>
                <Film className="size-4" />
              </span>
              <span className="min-w-0 flex-1">
                <span className="flex items-start justify-between gap-2">
                  <span className="truncate text-[13px] font-semibold text-ink">{v.title}</span>
                  <StatusBadge item={v} />
                </span>
                <span className="mt-0.5 block truncate text-xs text-muted">
                  <span className="font-mono">{v.label}</span> · {v.file_type.toUpperCase()}
                  {info?.duration_seconds != null && ` · ${duration(info.duration_seconds)}`}
                  {info?.width ? ` · ${info.width}×${info.height}` : ''}
                </span>
                <span className="mt-0.5 block truncate text-xs text-faint">
                  {v.camera_id ? `Camera ${v.camera_id}` : 'Camera not recorded'} · uploaded {formatDateTime(v.created_at, Intl.DateTimeFormat().resolvedOptions().timeZone, { date: true })}
                </span>
              </span>
            </button>
          </li>
        )
      })}
    </ul>
  )
}

export function JobProgress({ job }: { job: VideoJob }) {
  const live = job.status === 'queued' || job.status === 'running'
  return (
    <div className="space-y-4">
      <ol className="space-y-2">
        {ANALYSIS_STAGES.map((s) => {
          const state = live || job.status === 'completed' ? stageState(job, s.id) : 'todo'
          return (
            <li key={s.id} className="flex items-center gap-2.5 text-[13px]">
              <span
                className={cn(
                  'flex size-5 shrink-0 items-center justify-center rounded-full border',
                  state === 'done' && 'border-brand bg-brand text-white',
                  state === 'current' && 'border-brand text-brand',
                  state === 'skipped' && 'border-line text-faint',
                  state === 'todo' && 'border-line text-transparent',
                )}
              >
                {state === 'done' ? <Check className="size-3" /> : state === 'current' ? <Loader2 className="size-3 animate-spin" /> : state === 'skipped' ? <SkipForward className="size-3" /> : null}
              </span>
              <span className={cn(state === 'current' ? 'font-medium text-ink' : state === 'done' ? 'text-ink-2' : 'text-faint')}>
                {s.id === 'detecting' && job.settings.recognition ? 'Extracting frames, detecting, tracking and reading number plates' : s.label}
                {state === 'skipped' && s.id === 'preparing_playback' && <span className="text-faint"> — not needed, the original plays in browsers</span>}
              </span>
            </li>
          )
        })}
      </ol>
      {job.status === 'running' && job.stage === 'detecting' && (
        <div>
          <div className="mb-1.5 flex flex-wrap items-baseline justify-between gap-2 text-xs text-muted">
            <span>
              Frame {job.frames_read.toLocaleString()}
              {job.frames_total ? ` of ${job.frames_total.toLocaleString()}` : ' (total not reported by the file)'} · {job.frames_analysed.toLocaleString()} analysed
            </span>
            <span className="tabular">
              {job.percent != null && `${job.percent.toFixed(1)}%`}
              {job.seconds_remaining != null ? ` · about ${humanizeSeconds(job.seconds_remaining)} left for detection` : job.percent != null ? ' · measuring speed…' : ''}
            </span>
          </div>
          {job.percent != null ? (
            <div className="h-2 overflow-hidden rounded-full bg-subtle">
              <div className="h-full rounded-full bg-brand transition-[width] duration-700" style={{ width: `${job.percent}%` }} />
            </div>
          ) : (
            <div className="h-2 overflow-hidden rounded-full bg-subtle">
              <div className="h-full w-1/3 animate-pulse rounded-full bg-brand/50" />
            </div>
          )}
        </div>
      )}
      {job.attempts > 1 && live && <p className="text-xs text-warn">Restarted after an interruption (attempt {job.attempts}). Results of the interrupted run were discarded.</p>}
    </div>
  )
}

export function AnalysisSummary({ job }: { job: VideoJob }) {
  const s = job.stats
  const info = job.video_info
  return (
    <div className="grid grid-cols-2 gap-x-6 gap-y-3 text-[13px] sm:grid-cols-4">
      <Fact icon={Film} label="Video" value={info ? `${duration(info.duration_seconds)} · ${info.width}×${info.height} · ${info.fps ? info.fps.toFixed(info.fps % 1 ? 2 : 0) : '?'} fps` : '—'} />
      <Fact icon={Cpu} label="Model" value={`${s.model?.weights ?? job.settings.model} + ${s.model?.tracker ?? 'ByteTrack'} · ${s.model?.device?.toUpperCase() ?? 'CPU'}`} />
      <Fact
        icon={Clock}
        label="Processing (measured)"
        value={s.processing_seconds != null ? `${duration(s.processing_seconds)} · ${s.frames_analysed_per_second ?? '?'} frames/s` : '—'}
        hint={s.frames_analysed != null ? `${s.frames_analysed.toLocaleString()} of ${(s.frames_read ?? 0).toLocaleString()} frames analysed (${s.sample_every_n_frames === 1 ? 'every frame' : `every ${ordinal(s.sample_every_n_frames ?? 0)} frame`})` : undefined}
      />
      <Fact
        icon={ShieldCheck}
        label="Original evidence"
        value={job.hash_before_ok && job.hash_after_ok ? 'Unchanged (SHA-256 checked before and after)' : 'Not verified'}
        hint={job.has_playable_copy ? 'Playing a browser copy; the original is kept as uploaded.' : undefined}
      />
      {job.settings.recognition ? (
        <Fact
          icon={RectangleHorizontal}
          label="Number plates (measured)"
          value={`${s.plates_read ?? 0} read · ${(s.plates_seen ?? 0) - (s.plates_read ?? 0)} found but not legible`}
          hint={`${s.appearances_recognised ?? 0} vehicle appearances checked for plates and fingerprinted for target search${s.recognition_seconds != null ? ` (${duration(s.recognition_seconds)})` : ''}`}
        />
      ) : (
        <Fact icon={RectangleHorizontal} label="Number plates" value="Not read in this analysis" hint="It ran before plate reading was added. Analyse again to include plates and target search." />
      )}
    </div>
  )
}

function Fact({ icon: Icon, label, value, hint }: { icon: typeof Film; label: string; value: string; hint?: string }) {
  return (
    <div className="min-w-0">
      <div className="flex items-center gap-1.5 text-[11px] font-medium uppercase tracking-wide text-faint">
        <Icon className="size-3.5" /> {label}
      </div>
      <div className="mt-0.5 text-ink">{value}</div>
      {hint && <div className="text-xs text-muted">{hint}</div>}
    </div>
  )
}

export function ReviewBadge({ status }: { status: VideoReviewStatus }) {
  return <Badge className={REVIEW[status].tone}>{REVIEW[status].label}</Badge>
}

export function ResultCard({ a, tz, onOpen }: { a: VideoAppearance; tz: string; onOpen: () => void }) {
  const span = a.end_seconds > a.start_seconds ? `${clock(a.start_seconds)} – ${clock(a.end_seconds)}` : clock(a.start_seconds)
  return (
    <article className="group flex flex-col overflow-hidden rounded-lg border border-line bg-surface shadow-card transition-shadow hover:shadow-pop">
      <button type="button" onClick={onOpen} className="relative block aspect-[4/3] w-full overflow-hidden bg-ink" aria-label={`View footage of appearance ${a.number}`}>
        <AppearanceImage appearance={a} className="size-full" />
        <span className="absolute left-2 top-2 rounded bg-ink/75 px-1.5 py-0.5 font-mono text-[11px] font-semibold text-white">#{a.number}</span>
        <span className="absolute bottom-2 right-2 flex items-center gap-1 rounded bg-ink/75 px-1.5 py-0.5 font-mono text-[11px] text-white">
          <Play className="size-3" /> {clock(a.start_seconds)}
        </span>
      </button>
      <div className="flex flex-1 flex-col gap-2 p-3">
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0">
            <div className="text-[13px] font-semibold text-ink">
              {LABEL_NAME[a.label] ?? a.label} · Appearance {a.number}
            </div>
            <div className="font-mono text-xs text-ink-2 tabular">{span}</div>
            {a.recorded_start && <div className="text-xs text-muted">{formatDateTime(a.recorded_start, tz, { seconds: true })} (recorded time)</div>}
          </div>
          <ReviewBadge status={a.review_status} />
        </div>
        <PlateInfo a={a} />
        {a.plate_evidence && a.plate_evidence !== 'insufficient' && <PlateEvidencePanel a={a} />}
        <div className="flex flex-wrap gap-1.5 text-[11.5px]">
          <Badge className="bg-subtle text-ink-2" title="Links detections within this analysis only. It is not an identity.">Track {a.track_id}</Badge>
          {a.colour && <Badge className="bg-subtle text-ink-2" title="Dominant colour of the vehicle's middle, from pixel statistics. Lighting changes how colours look.">Looks {a.colour}</Badge>}
          <Badge className="bg-subtle text-ink-2" title="Highest detector confidence for this appearance">Confidence {percent(a.max_confidence)}</Badge>
          <Badge className="bg-subtle text-ink-2">{a.detection_count} frames</Badge>
        </div>
        <p className="line-clamp-3 text-xs leading-relaxed text-muted">{a.explanation}</p>
        <button
          type="button"
          onClick={onOpen}
          className="mt-auto inline-flex h-8 items-center justify-center gap-1.5 rounded-md bg-brand-strong text-[13px] font-medium text-white hover:bg-brand"
        >
          <Play className="size-3.5" /> View footage
        </button>
      </div>
    </article>
  )
}
