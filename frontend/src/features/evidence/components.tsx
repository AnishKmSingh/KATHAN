import { Download, Eye, FileUp, History, Pencil, Play, Replace, Search } from 'lucide-react'
import { Fragment, useRef, useState, type FormEvent } from 'react'
import { toast } from 'sonner'
import { ErrorState, KeyValue, LoadingBlock, ProvenanceBadge, Spinner, SyntheticBadge } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogFooter, SheetContent } from '@/components/ui/dialog'
import { Badge, Field, Input, NativeSelect, Textarea } from '@/components/ui/primitives'
import { useAction, useApi } from '@/hooks/useApi'
import { atLeast } from '@/lib/access'
import { api, downloadFile, errorMessage, VIDEO_UPLOAD_TIMEOUT } from '@/lib/api'
import { categoryForFile, categoryProblem, groupOf, hasRecords, isAudioFile, serverCategory } from '@/lib/evidenceGroups'
import { formatBytes, formatDateTime, localInputToIso, tzAbbrev, videoTime } from '@/lib/format'
import { CATEGORY_LABEL, PROCESSING_LABEL } from '@/lib/labels'
import { cn } from '@/lib/utils'
import { CATEGORIES, EVIDENCE_ACCEPT, maxUploadMb, MB } from './constants'
import { AnomalyReview } from './AnomalyReview'
import { MediaReview } from './MediaReview'
import { CustodySection } from './CustodySection'
import { EvidenceEditor, type EditorMode } from './EvidenceEditor'
import type { CaseSummary, EvidenceItem, EvidenceRecord, EvidenceVersion, RecordWithSource, VideoEvent } from '@/types/api'

/** Audio is stored under "other" by the server; here it has its own name. */
const UPLOAD_CATEGORIES = [...CATEGORIES.filter((c) => c !== 'other'), 'audio', 'other']
const uploadLabel = (category: string) => (category === 'audio' ? 'Audio evidence' : CATEGORY_LABEL[category])

/** Mount it to open it. `category` is preselected; the investigator can still change it. */
export function UploadEvidenceDialog({
  caseId,
  needsReview,
  defaultCaseId = '',
  tz,
  category = 'gps',
  onClose,
  onUploaded,
}: {
  needsReview?: boolean
  caseId?: string
  defaultCaseId?: string
  tz?: string
  category?: string
  onClose: () => void
  onUploaded: (item: EvidenceItem) => void
}) {
  const cases = useApi(() => (caseId ? Promise.resolve([] as CaseSummary[]) : api.get<CaseSummary[]>('/cases').then((r) => r.data)), [caseId])
  const [form, setForm] = useState({ case_id: caseId ?? defaultCaseId, category, title: '', source_description: '', camera_id: '', camera_location: '', recording_started_at: '' })
  const [chosen, setChosen] = useState(category) // what the investigator asked for, before the file decided
  const [file, setFile] = useState<File | null>(null)
  const [progress, setProgress] = useState<number | null>(null)
  const { busy, run } = useAction()
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [k]: e.target.value }))
  const video = form.category === 'video'
  const audio = !!file && isAudioFile(file.name)
  const selectedCase = cases.data?.find((c) => c.id === form.case_id)
  const pending = needsReview ?? (selectedCase?.my_role === 'editor')
  const zone = tz ?? selectedCase?.timezone ?? 'Asia/Kolkata'
  const maxMb = maxUploadMb(video)
  const tooBig = !!file && file.size > maxMb * MB
  const problem = file && categoryProblem(file.name, form.category)

  const pick = (f: File | null) => {
    setFile(f)
    if (f) setForm((x) => ({ ...x, category: categoryForFile(f.name, chosen) }))
  }

  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (!file || tooBig || problem) return
    void run(async () => {
      const body = new FormData()
      body.append('file', file)
      body.append('category', serverCategory(form.category))
      if (form.title) body.append('title', form.title)
      body.append('source_description', form.source_description)
      if (video) {
        if (form.camera_id) body.append('camera_id', form.camera_id)
        if (form.camera_location) body.append('camera_location', form.camera_location)
        const started = localInputToIso(form.recording_started_at, zone)
        if (started) body.append('recording_started_at', started)
      }
      try {
        setProgress(0)
        const { data } = await api.post<EvidenceItem>(`/cases/${form.case_id || caseId}/evidence`, body, {
          timeout: video ? VIDEO_UPLOAD_TIMEOUT : undefined,
          onUploadProgress: (p) => setProgress(p.total ? Math.round((p.loaded / p.total) * 100) : null),
        })
        const status = PROCESSING_LABEL[data.processing_status]?.label ?? data.processing_status
        if (data.processing_status === 'failed') toast.error(`${data.evidence_code}: ${status}. ${data.processing_notes.join(' ')}`)
        else if (data.approval_status === 'pending') toast.success('Sent to the case owner for approval')
        else if (data.category === 'video') toast.success(`${data.evidence_code} uploaded — video stored unchanged`)
        else if (isAudioFile(data.original_filename)) toast.success(`${data.evidence_code} uploaded — audio stored unchanged`)
        else toast.success(`${data.evidence_code} uploaded — ${data.record_count} records (${status})`)
        onUploaded(data)
        onClose()
      } catch (err) {
        toast.error(errorMessage(err))
      } finally {
        setProgress(null)
      }
    })
  }

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent wide title="Upload evidence" description="The original file is stored unchanged with a SHA-256 hash. CSV and JSON files are parsed into timed records; MP4 videos and MP3 audio are stored unchanged.">
        <form onSubmit={submit} className="grid gap-4 sm:grid-cols-2">
          {!caseId && (
            <Field label="Case" className="sm:col-span-2">
              <NativeSelect required value={form.case_id} onChange={set('case_id')}>
                <option value="" disabled>
                  Select a case
                </option>
                {(cases.data ?? []).filter((c) => atLeast(c, 'analyst')).map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.case_number} — {c.title}
                  </option>
                ))}
              </NativeSelect>
            </Field>
          )}
          <Field label="Evidence category">
            <NativeSelect
              value={form.category}
              onChange={(e) => {
                setChosen(e.target.value)
                set('category')(e)
              }}
            >
              {UPLOAD_CATEGORIES.map((c) => (
                <option key={c} value={c}>
                  {uploadLabel(c)}
                </option>
              ))}
            </NativeSelect>
          </Field>
          <Field label="Title (optional)" hint={form.title.length > 255 ? `Too long: ${form.title.length}/255 characters.` : undefined}>
            <Input value={form.title} onChange={set('title')} placeholder="Defaults to the file name" />
          </Field>
          <Field label="Source description" className="sm:col-span-2" hint="Where did this file come from? (e.g. operator CDR extract received on …)">
            <Textarea rows={2} value={form.source_description} onChange={set('source_description')} />
          </Field>
          {video && (
            <>
              <Field label="Camera ID (optional)">
                <Input maxLength={100} value={form.camera_id} onChange={set('camera_id')} placeholder="e.g. CAM-12" />
              </Field>
              <Field label="Camera location (optional)">
                <Input maxLength={255} value={form.camera_location} onChange={set('camera_location')} placeholder="e.g. Main gate" />
              </Field>
              <Field
                label={`Recording started at (optional, ${tzAbbrev(zone)})`}
                className="sm:col-span-2"
                hint="Used to place CCTV events in the video when their rows have no offset_seconds."
              >
                <Input type="datetime-local" step={1} value={form.recording_started_at} onChange={set('recording_started_at')} />
              </Field>
            </>
          )}
          <label className="flex cursor-pointer flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-line-strong bg-canvas px-4 py-7 text-center hover:border-brand sm:col-span-2">
            <FileUp className="size-6 text-muted" />
            <span className="text-sm font-medium text-ink">{file ? file.name : video ? 'Choose an MP4 video, or a CSV or JSON event list' : form.category === 'audio' ? 'Choose an MP3 file' : 'Choose a CSV, JSON, TXT, PDF, MP3 or MP4 file'}</span>
            <span className={cn('text-xs', tooBig || problem ? 'text-danger' : 'text-muted')}>
              {file
                ? problem
                  ? problem
                  : tooBig
                  ? `${formatBytes(file.size)} — larger than the ${maxMb} MB limit.`
                  : formatBytes(file.size)
                : video
                  ? 'Up to 200 MB. CCTV events whose video_filename matches this file name are linked to it.'
                  : 'Up to 25 MB (MP4 video up to 200 MB). Column names such as timestamp, device_id, latitude, caller, callee are detected automatically.'}
            </span>
            <input type="file" className="sr-only" required accept={EVIDENCE_ACCEPT} onChange={(e) => pick(e.target.files?.[0] ?? null)} />
          </label>
          {progress !== null && (
            <div className="h-1.5 overflow-hidden rounded-full bg-subtle sm:col-span-2">
              <div className="h-full bg-brand transition-all" style={{ width: `${progress}%` }} />
            </div>
          )}
          <div className="sm:col-span-2">
            <DialogFooter>
              <Button type="submit" disabled={busy || !file || tooBig || !!problem}>
                {busy && <Spinner />} {pending ? 'Submit for owner approval' : video ? 'Upload video' : audio ? 'Upload audio' : 'Upload and parse'}
              </Button>
            </DialogFooter>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  )
}

/** Downloads the stored original. The server records it in the chain of custody. */
function DownloadButton({ item }: { item: EvidenceItem }) {
  const { busy, run } = useAction()
  const download = () =>
    run(async () => {
      try {
        await downloadFile(`/evidence/${item.id}/file`, item.original_filename)
      } catch {
        toast.error('The original file could not be downloaded.')
      }
    })
  return (
    <Button size="icon-sm" variant="ghost" title="Download original" aria-label={`Download ${item.evidence_code}`} disabled={busy} onClick={() => void download()}>
      {busy ? <Spinner /> : <Download />}
    </Button>
  )
}

/** The individual items of one category. Lines up in columns when there is room, and stacks when there is not. */
export function EvidenceTable({
  items,
  tz,
  showCase,
  onOpen,
  canReview,
  onReviewed,
  canEdit,
  onEdit,
}: {
  items: EvidenceItem[]
  tz: string | ((item: EvidenceItem) => string)
  showCase?: boolean
  onOpen: (item: EvidenceItem) => void
  canReview: (item: EvidenceItem) => boolean
  onReviewed: () => void
  canEdit?: (item: EvidenceItem) => boolean
  onEdit?: (item: EvidenceItem) => void
}) {
  return (
    <ul className="@container divide-y divide-line text-[13px]">
      {items.map((item) => {
        const zone = typeof tz === 'function' ? tz(item) : tz
        const [from, to] = item.period_from || item.period_to ? [item.period_from, item.period_to] : [item.earliest_timestamp, item.latest_timestamp]
        const video = item.category === 'video'
        return (
          <li
            key={item.id}
            data-evidence={item.id}
            className="grid cursor-pointer grid-cols-[minmax(0,1fr)_auto] items-start gap-x-4 gap-y-2 px-4 py-3 hover:bg-canvas @3xl:grid-cols-[minmax(0,1.2fr)_minmax(0,1.3fr)_7.5rem_auto]"
            onClick={() => onOpen(item)}
          >
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                {item.approval_status === 'pending' && <Badge className="bg-warn-soft text-warn">Waiting for approval</Badge>}
                <span className="font-mono text-xs text-muted">{item.evidence_code}</span>
                {showCase && <span className="font-mono text-xs text-muted">{item.case_number}</span>}
                {item.version > 1 && <Badge className="bg-brand-soft text-brand-strong">v{item.version}</Badge>}
                {item.is_synthetic && <SyntheticBadge />}
              </div>
              <p className="mt-0.5 font-medium break-words text-ink">{item.title}</p>
              <p className="mt-0.5 text-xs break-all text-muted">
                {item.original_filename} · {formatBytes(item.file_size)}
              </p>
            </div>
            <dl className="col-span-2 row-start-2 grid grid-cols-[5.5rem_minmax(0,1fr)] gap-x-2 gap-y-0.5 text-xs text-ink-2 @3xl:col-span-1 @3xl:row-start-auto">
              <dt className="text-muted">Uploaded</dt>
              <dd className="tabular">{formatDateTime(item.created_at, zone)}</dd>
              {(from || to) && (
                <>
                  <dt className="text-muted">Source period</dt>
                  <dd className="tabular">
                    {formatDateTime(from, zone)} → {formatDateTime(to, zone)}
                  </dd>
                </>
              )}
              <dt className="text-muted">SHA-256</dt>
              <dd className="font-mono" title="Open the item to see the full hash">
                {item.sha256.slice(0, 12)}…
              </dd>
            </dl>
            <div className="col-span-2 row-start-3 flex flex-wrap items-center gap-2 @3xl:col-span-1 @3xl:row-start-auto @3xl:flex-col @3xl:items-start @3xl:gap-1">
              <Badge className={PROCESSING_LABEL[item.processing_status]?.tone}>{PROCESSING_LABEL[item.processing_status]?.label ?? item.processing_status}</Badge>
              {hasRecords(item) && (
                <span className="text-xs tabular text-ink-2">
                  {item.record_count} {item.record_count === 1 ? 'record' : 'records'}
                </span>
              )}
              {item.rejected_row_count > 0 && <span className="text-xs text-warn">{item.rejected_row_count} rejected</span>}
            </div>
            <div className="col-start-2 row-start-1 flex justify-end @3xl:col-start-auto @3xl:row-start-auto" onClick={(e) => e.stopPropagation()}>
              <Button size="icon-sm" variant="ghost" title={video ? 'Play video' : 'View details'} aria-label={`${video ? 'Play' : 'View'} ${item.evidence_code}`} onClick={() => onOpen(item)}>
                {video ? <Play /> : <Eye />}
              </Button>
              <DownloadButton item={item} />
              {item.is_current && onEdit && canEdit?.(item) && (
                <Button size="icon-sm" variant="ghost" title="Edit evidence" aria-label={`Edit evidence ${item.evidence_code}`} onClick={() => onEdit(item)}>
                  <Pencil />
                </Button>
              )}
            </div>
            {item.approval_status === 'pending' && canReview(item) && (
              <div className="col-span-full cursor-default" onClick={(event) => event.stopPropagation()}>
                <ReviewEvidence compact item={item} onDone={onReviewed} />
              </div>
            )}
          </li>
        )
      })}
    </ul>
  )
}

export function RawRecord({ raw }: { raw: Record<string, unknown> }) {
  return (
    <div className="overflow-hidden rounded-md border border-line">
      <table className="w-full text-left text-xs">
        <tbody className="divide-y divide-line">
          {Object.entries(raw).map(([k, v]) => (
            <tr key={k}>
              <td className="w-40 bg-canvas px-2.5 py-1.5 font-mono text-muted">{k}</td>
              <td className="break-all px-2.5 py-1.5 font-mono text-ink">{typeof v === 'object' ? JSON.stringify(v) : String(v)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

/** The stored video with its linked CCTV events. Clicking an event plays the video from that moment. */
function VideoPlayer({ item, tz, startAt }: { item: EvidenceItem; tz: string; startAt?: number }) {
  // The player cannot send the sign-in header, so it gets a short-lived link for this one video.
  const link = useApi(() => api.post<{ token: string }>(`/evidence/${item.id}/media-link`).then((r) => r.data), [item.id])
  const events = useApi(() => api.get<VideoEvent[]>(`/evidence/${item.id}/video-events`).then((r) => r.data), [item.id])
  const ref = useRef<HTMLVideoElement>(null)
  const [failed, setFailed] = useState(false)
  const src = link.data ? `${api.defaults.baseURL}/evidence/${item.id}/media?token=${encodeURIComponent(link.data.token)}` : null

  const seek = (seconds: number) => {
    const v = ref.current
    if (!v) return
    v.currentTime = seconds
    void v.play().catch(() => undefined) // the browser may refuse autoplay; the position is still set
  }

  return (
    <div className="grid gap-4 md:grid-cols-[minmax(0,1fr)_15rem]">
      <div>
        {link.error || failed ? (
          <ErrorState
            message={link.error ?? 'The video could not be played. The link may have expired.'}
            onRetry={() => {
              setFailed(false)
              void link.reload()
            }}
          />
        ) : src ? (
          <video
            ref={ref}
            key={src}
            src={src}
            controls
            preload="metadata"
            playsInline
            className="aspect-video w-full rounded-md bg-ink"
            onLoadedMetadata={() => startAt !== undefined && seek(startAt)}
            onError={() => setFailed(true)}
          />
        ) : (
          <div className="aspect-video w-full animate-pulse rounded-md bg-subtle" />
        )}
        <p className="mt-2 text-xs text-muted">Original playback. Optional AI review uses sampled frames and cannot establish identity.</p>
      </div>
      <div className="min-w-0">
        <h4 className="mb-2 text-[13px] font-semibold text-ink">Linked CCTV events</h4>
        {events.loading && !events.data ? (
          <LoadingBlock rows={3} />
        ) : !events.data?.length ? (
          <p className="rounded-md bg-canvas px-3 py-3 text-xs leading-relaxed text-muted">
            None yet. Upload CCTV metadata with a <span className="font-mono">video_filename</span> of <span className="font-mono break-all">{item.original_filename}</span> to link its events here.
          </p>
        ) : (
          <ol className="scroll-thin max-h-80 space-y-1 overflow-y-auto">
            {events.data.map((e) => {
              const at = e.offset_seconds
              return (
                <li key={e.record_id}>
                  <button
                    type="button"
                    disabled={at === null}
                    onClick={() => at !== null && seek(at)}
                    title={at === null ? 'No offset_seconds and no recording start time, so the moment in the video is unknown.' : `Play from ${videoTime(at)}`}
                    className="flex w-full items-start gap-2 rounded-md px-2 py-1.5 text-left hover:bg-canvas disabled:cursor-default disabled:opacity-60 disabled:hover:bg-transparent"
                  >
                    <span className="mt-0.5 flex shrink-0 items-center gap-1 rounded bg-brand-soft px-1.5 py-0.5 font-mono text-[11px] tabular text-brand-strong">
                      <Play className="size-2.5" /> {at === null ? '—' : videoTime(at)}
                    </span>
                    <span className="min-w-0 text-xs">
                      <span className="block text-ink">{e.description ?? 'CCTV event'}</span>
                      <span className="block text-muted">
                        {e.event_id && <span className="font-mono">{e.event_id} · </span>}
                        {formatDateTime(e.timestamp, tz, { seconds: true })} · {e.evidence_code} row {e.row_index}
                      </span>
                    </span>
                  </button>
                </li>
              )
            })}
          </ol>
        )}
      </div>
    </div>
  )
}

/** Every version of the item, newest first. Shown once a file has been replaced. */
function Versions({ item, tz, onOpen }: { item: EvidenceItem; tz: string; onOpen: (id: string) => void }) {
  const { data, error, reload } = useApi(() => api.get<EvidenceVersion[]>(`/evidence/${item.id}/versions`).then((r) => r.data), [item.id])
  if (error) return <ErrorState message={error} onRetry={reload} />
  if (!data) return <LoadingBlock rows={2} />
  const shown = data.find((v) => v.id === item.id)
  const current = data.find((v) => v.is_current)
  return (
    <section aria-label="Versions" className="space-y-3">
      {shown && !shown.is_current && (
        <div role="status" className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-warn/25 bg-warn-soft px-3 py-2.5 text-[13px]">
          <div className="min-w-0">
            <p className="font-medium text-warn">This is a previous version. It is kept unchanged and is not used in new analysis.</p>
            <p className="mt-0.5 text-xs text-ink-2">
              Replaced {formatDateTime(shown.replaced_at, tz)} by {shown.replaced_by_name ?? '—'}
              {shown.replaced_reason && ` · ${shown.replaced_reason}`}
            </p>
          </div>
          {current && (
            <Button size="sm" variant="secondary" onClick={() => onOpen(current.id)}>
              Open current version
            </Button>
          )}
        </div>
      )}
      <div>
        <h4 className="mb-2 flex items-center gap-1.5 text-[13px] font-semibold text-ink">
          <History className="size-3.5 text-muted" /> Versions
        </h4>
        <ol className="divide-y divide-line rounded-md border border-line">
          {data.map((v) => (
            <li key={v.id} className={cn('flex items-center gap-3 px-3 py-2', v.id === item.id && 'bg-canvas')}>
              <Badge className={cn('shrink-0', v.is_current ? 'bg-brand-soft text-brand-strong' : 'bg-subtle text-ink-2')}>{`v${v.version}${v.is_current ? ' · Current' : ''}`}</Badge>
              <div className="min-w-0 flex-1 text-[13px]">
                <p className="break-all text-ink">{v.original_filename}</p>
                <p className="text-xs text-muted">
                  {formatDateTime(v.uploaded_at, tz)} · {v.uploaded_by_name ?? '—'} · <span className="font-mono">{v.sha256.slice(0, 10)}…</span>
                </p>
              </div>
              {v.id === item.id ? (
                <span className="shrink-0 text-xs text-muted">Shown here</span>
              ) : (
                <Button size="xs" variant="secondary" onClick={() => onOpen(v.id)}>
                  View
                </Button>
              )}
            </li>
          ))}
        </ol>
      </div>
    </section>
  )
}

function ReviewEvidence({ item, onDone, compact = false }: { item: EvidenceItem; onDone: () => void; compact?: boolean }) {
  const [reason, setReason] = useState<string | null>(null)
  const { busy, run } = useAction()
  const decide = (approve: boolean) => run(async () => {
    try {
      await api.post(`/evidence/${item.id}/decision`, { approve, note: reason ?? '' })
      toast.success(approve ? 'Evidence approved' : 'Evidence rejected')
      onDone()
    } catch (error) {
      toast.error(errorMessage(error))
    }
  })
  return (
    <div className={compact ? 'space-y-2' : 'space-y-3 rounded-md border border-line bg-subtle p-4 text-sm'}>
      <p className={compact ? 'text-xs text-muted' : undefined}>
        Submitted by {item.uploaded_by_name ?? 'an editor'}
        {!compact && '. This file stays out of analysis until approved.'}
      </p>
      {reason !== null && (
        <Textarea aria-label="Reason for rejection" placeholder="Reason for rejection (5 to 500 characters)"
          maxLength={500} value={reason} onChange={(event) => setReason(event.target.value)} />
      )}
      <div className="flex gap-2">
        {reason === null ? (
          <>
            <Button size="sm" disabled={busy} onClick={() => decide(true)}>Approve</Button>
            <Button size="sm" variant="secondary" disabled={busy} onClick={() => setReason('')}>Reject</Button>
          </>
        ) : (
          <>
            <Button size="sm" disabled={busy || reason.trim().length < 5} onClick={() => decide(false)}>Confirm rejection</Button>
            <Button size="sm" variant="secondary" disabled={busy} onClick={() => setReason(null)}>Cancel</Button>
          </>
        )}
      </div>
    </div>
  )
}

export function EvidenceSheet({
  itemId: openedId,
  tz,
  onClose,
  startAt,
  reviewCaseId,
  canEdit = false,
  onChanged,
}: {
  itemId: string | null
  tz: string
  onClose: () => void
  startAt?: number
  reviewCaseId?: string
  canEdit?: boolean
  onChanged?: () => void
}) {
  // Another version of the opened item can be shown without the page knowing about it.
  const [version, setVersion] = useState<{ of: string; id: string } | null>(null)
  const itemId = version && version.of === openedId ? version.id : openedId
  const [editor, setEditor] = useState<EditorMode | null>(null)
  const [revision, setRevision] = useState(0)
  const showVersion = (id: string) => {
    if (openedId) setVersion({ of: openedId, id })
    setPage(0)
    setQ('')
  }
  const close = () => {
    setVersion(null)
    setEditor(null)
    onClose()
  }
  const item = useApi(() => (itemId ? api.get<EvidenceItem>(`/evidence/${itemId}`).then((r) => r.data) : Promise.resolve(null)), [itemId])
  const [q, setQ] = useState('')
  const [page, setPage] = useState(0)
  const [openRow, setOpenRow] = useState<string | null>(null)
  const records = useApi(
    () =>
      itemId
        ? api.get<{ total: number; items: EvidenceRecord[] }>(`/evidence/${itemId}/records`, { params: { q: q || undefined, limit: 50, offset: page * 50 } }).then((r) => r.data)
        : Promise.resolve(null),
    [itemId, q, page, revision],
  )
  const it = item.data
  return (
    <Dialog open={!!itemId} onOpenChange={(o) => !o && close()}>
      <SheetContent
        className={it?.category === 'video' ? 'max-w-5xl' : 'max-w-3xl'}
        title={it ? `${it.evidence_code} · ${it.title}` : 'Evidence'}
        description={
          it ? (
            <span className="flex items-center gap-2">
              <ProvenanceBadge kind="source" /> {it.category === 'video' ? 'Original video, stored unchanged.' : 'Imported data — shown exactly as parsed from the original file.'}
            </span>
          ) : undefined
        }
      >
        {item.error && <ErrorState message={item.error} />}
        {!it ? (
          <LoadingBlock />
        ) : (
          <div className="space-y-5">
            <div className="flex flex-wrap items-center gap-2">
              <Badge className={it.is_current ? 'bg-brand-soft text-brand-strong' : 'bg-warn-soft text-warn'}>
                Version {it.version} · {it.approval_status === 'pending' ? 'Waiting for approval' : it.approval_status === 'rejected' ? 'Rejected' : it.is_current ? 'Current version' : 'Previous version'}
              </Badge>
              {it.is_synthetic && <SyntheticBadge />}
              {canEdit && it.is_current && (
                <div className="ml-auto flex gap-2">
                  <Button size="sm" variant="secondary" onClick={() => setEditor('edit')}>
                    <Pencil /> Edit Evidence
                  </Button>
                  <Button size="sm" variant="secondary" onClick={() => setEditor('replace')}>
                    <Replace /> Replace File
                  </Button>
                </div>
              )}
            </div>
            {reviewCaseId === it.case_id && it.approval_status === 'pending' && (
              <ReviewEvidence key={it.id} item={it} onDone={() => { onChanged?.(); close() }} />
            )}
            {it.approval_status === 'approved' && (it.version > 1 || !it.is_current) && <Versions key={it.id} item={it} tz={tz} onOpen={showVersion} />}
            {canEdit && it.is_current && it.approval_status === 'approved' && (it.category === 'video' || isAudioFile(it.original_filename)) && (
              <MediaReview key={it.id} item={it} />
            )}
            {canEdit && it.is_current && it.approval_status === 'approved' && it.category === 'video' && (
              <AnomalyReview key={it.id} item={it} />
            )}
            {it.category === 'video' && <VideoPlayer item={it} tz={tz} startAt={startAt} />}
            <KeyValue
              items={[
                ['Category', groupOf(it) === 'audio' ? 'Audio evidence' : CATEGORY_LABEL[it.category]],
                ...(it.category === 'video'
                  ? ([
                      ['Camera', [it.camera_id, it.camera_location].filter(Boolean).join(' · ') || '—'],
                      ['Recording started', it.recording_started_at ? `${formatDateTime(it.recording_started_at, tz, { seconds: true })} (${tz})` : '—'],
                    ] as [string, string][])
                  : []),
                ['Source', it.source_description || '—'],
                [
                  'Processing',
                  it.category === 'video'
                    ? (PROCESSING_LABEL[it.processing_status]?.label ?? it.processing_status)
                    : `${PROCESSING_LABEL[it.processing_status]?.label} · ${it.record_count} records · ${it.rejected_row_count} rejected rows`,
                ],
                ...(it.period_from || it.period_to
                  ? ([['Source period', `${formatDateTime(it.period_from, tz)} → ${formatDateTime(it.period_to, tz)} (entered by an investigator)`]] as [string, string][])
                  : []),
                ...(it.category === 'video' || ((it.period_from || it.period_to) && !it.earliest_timestamp)
                  ? []
                  : ([[it.period_from || it.period_to ? 'Times in the file' : 'Source period', it.earliest_timestamp ? `${formatDateTime(it.earliest_timestamp, tz, { seconds: true })} → ${formatDateTime(it.latest_timestamp, tz, { seconds: true })}` : '—']] as [string, string][])),
              ]}
            />
            {it.processing_notes.length > 0 && (
              <ul className="space-y-1 rounded-md bg-canvas px-3 py-2 text-xs text-ink-2">
                {it.processing_notes.map((n, i) => (
                  <li key={i}>• {n}</li>
                ))}
              </ul>
            )}
            <CustodySection key={`${it.id}:${revision}`} item={it} tz={tz} />
            {it.text_preview && (
              <div>
                <h4 className="mb-2 text-[13px] font-semibold text-ink">Document text</h4>
                <pre className="max-h-80 overflow-auto whitespace-pre-wrap rounded-md border border-line bg-canvas p-3 text-xs text-ink-2">{it.text_preview}</pre>
              </div>
            )}
            {it.record_count > 0 && (
              <div>
                <div className="mb-2 flex items-center justify-between gap-3">
                  <h4 className="text-[13px] font-semibold text-ink">Parsed records</h4>
                  <div className="relative w-64">
                    <Search className="pointer-events-none absolute left-2.5 top-2 size-4 text-faint" />
                    <Input className="h-8 pl-8 text-xs" placeholder="Search records" value={q} onChange={(e) => { setPage(0); setQ(e.target.value) }} />
                  </div>
                </div>
                {records.loading && !records.data ? (
                  <LoadingBlock rows={3} />
                ) : (
                  <div className="overflow-hidden rounded-md border border-line">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-canvas text-muted">
                        <tr>
                          <th className="px-2.5 py-2 font-medium">Row</th>
                          <th className="px-2.5 py-2 font-medium">Time ({tz})</th>
                          <th className="px-2.5 py-2 font-medium">Details</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-line">
                        {records.data?.items.map((r) => (
                          <Fragment key={r.id}>
                            <tr className="cursor-pointer hover:bg-canvas" onClick={() => setOpenRow(openRow === r.id ? null : r.id)}>
                              <td className="px-2.5 py-2 font-mono text-muted">{r.row_index}</td>
                              <td className="px-2.5 py-2 tabular text-ink">{formatDateTime(r.timestamp, tz, { seconds: true })}</td>
                              <td className="px-2.5 py-2 text-ink-2">
                                <RecordSummary r={r} />
                                {r.parse_warnings.length > 0 && <span className="ml-1.5 text-warn">⚠ {r.parse_warnings.join(' ')}</span>}
                              </td>
                            </tr>
                            {openRow === r.id && (
                              <tr>
                                <td colSpan={3} className="bg-canvas px-2.5 py-2">
                                  <p className="mb-1.5 text-[11px] text-muted">Original row as recorded in the source file:</p>
                                  <RawRecord raw={r.raw} />
                                </td>
                              </tr>
                            )}
                          </Fragment>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
                {records.data && records.data.total > 50 && (
                  <div className="mt-2 flex items-center justify-end gap-2 text-xs text-muted">
                    {page * 50 + 1}–{Math.min((page + 1) * 50, records.data.total)} of {records.data.total}
                    <Button size="xs" variant="secondary" disabled={page === 0} onClick={() => setPage((p) => p - 1)}>Prev</Button>
                    <Button size="xs" variant="secondary" disabled={(page + 1) * 50 >= records.data.total} onClick={() => setPage((p) => p + 1)}>Next</Button>
                  </div>
                )}
              </div>
            )}
            {editor && (
              <EvidenceEditor
                item={it}
                tz={tz}
                mode={editor}
                onMode={setEditor}
                onClose={() => setEditor(null)}
                onSaved={(saved) => {
                  item.setData(saved)
                  if (saved.id !== it.id) showVersion(saved.id)
                  setRevision((n) => n + 1)
                  onChanged?.()
                }}
              />
            )}
          </div>
        )}
      </SheetContent>
    </Dialog>
  )
}

export function RecordSummary({ r, className }: { r: EvidenceRecord; className?: string }) {
  let text: string
  switch (r.record_type) {
    case 'location':
      text = `${r.device_id ?? '?'} @ ${r.latitude?.toFixed(5)}, ${r.longitude?.toFixed(5)}${r.accuracy_m ? ` (±${r.accuracy_m} m)` : ''}`
      break
    case 'call':
    case 'sms':
      text = `${r.direction ?? ''} ${r.record_type === 'sms' ? 'SMS' : 'call'} ${r.phone_from} → ${r.phone_to}${r.duration_seconds ? `, ${r.duration_seconds} s` : ''}`
      break
    case 'wifi':
      text = `${r.device_id} ${r.event} ${r.location_label}`
      break
    case 'device_event':
      text = `${r.device_id}: ${r.event}${r.description ? ` — ${r.description}` : ''}`
      break
    case 'cctv':
      text = `${r.device_id}: ${r.description ?? r.event}`
      break
    default:
      text = r.description ?? r.event ?? 'Record'
  }
  return <span className={cn(className)}>{text}</span>
}

/** Right-side inspector for a single evidence record (used from analysis, timeline, network). */
export function RecordSheet({ recordId, tz, onClose }: { recordId: string | null; tz: string; onClose: () => void }) {
  const { data: r, error } = useApi(() => (recordId ? api.get<RecordWithSource>(`/records/${recordId}`).then((x) => x.data) : Promise.resolve(null)), [recordId])
  return (
    <Dialog open={!!recordId} onOpenChange={(o) => !o && onClose()}>
      <SheetContent title={r ? `${r.evidence_code} · row ${r.row_index}` : 'Source record'} description={r ? `${r.evidence_title} — ${r.original_filename}` : undefined}>
        {error && <ErrorState message={error} />}
        {!r ? (
          <LoadingBlock />
        ) : (
          <div className="space-y-4">
            <div className="flex flex-wrap gap-2">
              <ProvenanceBadge kind="source" />
              {r.is_synthetic && <SyntheticBadge />}
            </div>
            <KeyValue
              items={[
                ['Type', r.record_type],
                ['Timestamp', `${formatDateTime(r.timestamp, tz, { seconds: true })} (${tz})`],
                ['As written in source', <span key="source" className="font-mono text-xs">{r.timestamp_text}</span>],
                ['Summary', <RecordSummary key="summary" r={r} />],
              ]}
            />
            {r.parse_warnings.length > 0 && <p className="rounded-md bg-warn-soft px-3 py-2 text-xs text-warn">{r.parse_warnings.join(' ')}</p>}
            <div>
              <p className="mb-1.5 text-xs font-medium text-muted">Original row (unchanged)</p>
              <RawRecord raw={r.raw} />
            </div>
            <Button size="sm" variant="secondary" onClick={() => void downloadFile(`/evidence/${r.evidence_item_id}/file`, r.original_filename)}>
              <Download /> Download original file
            </Button>
          </div>
        )}
      </SheetContent>
    </Dialog>
  )
}
