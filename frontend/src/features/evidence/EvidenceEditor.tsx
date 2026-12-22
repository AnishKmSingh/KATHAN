import { FileUp, Replace, TriangleAlert } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { toast } from 'sonner'
import { Spinner } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogFooter } from '@/components/ui/dialog'
import { Field, Input, NativeSelect, Textarea } from '@/components/ui/primitives'
import { useAction } from '@/hooks/useApi'
import { api, errorMessage, VIDEO_UPLOAD_TIMEOUT } from '@/lib/api'
import { isVideoFile } from '@/lib/evidenceGroups'
import { formatBytes, isoToLocalInput, localInputToIso, tzAbbrev } from '@/lib/format'
import { CATEGORY_LABEL } from '@/lib/labels'
import { cn } from '@/lib/utils'
import type { EvidenceItem } from '@/types/api'
import { CATEGORIES, EVIDENCE_ACCEPT, maxUploadMb, MB } from './constants'

export type EditorMode = 'edit' | 'replace'

/** Corrects one evidence item: its details, or a wrong file. Rendered only while open. */
export function EvidenceEditor({ item, tz, mode, onMode, onClose, onSaved }: { item: EvidenceItem; tz: string; mode: EditorMode; onMode: (m: EditorMode) => void; onClose: () => void; onSaved: (item: EvidenceItem) => void }) {
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      {mode === 'edit' ? (
        <EditDetails item={item} tz={tz} onReplace={() => onMode('replace')} onClose={onClose} onSaved={onSaved} />
      ) : (
        <ReplaceFile item={item} onClose={onClose} onSaved={onSaved} />
      )}
    </Dialog>
  )
}

function EditDetails({ item, tz, onReplace, onClose, onSaved }: { item: EvidenceItem; tz: string; onReplace: () => void; onClose: () => void; onSaved: (item: EvidenceItem) => void }) {
  const initial = {
    title: item.title,
    category: item.category as string,
    source_description: item.source_description,
    period_from: isoToLocalInput(item.period_from, tz),
    period_to: isoToLocalInput(item.period_to, tz),
    camera_id: item.camera_id ?? '',
    camera_location: item.camera_location ?? '',
    recording_started_at: isoToLocalInput(item.recording_started_at, tz),
  }
  type Key = keyof typeof initial
  const [form, setForm] = useState(initial)
  const { busy, run } = useAction()
  const set = (k: Key) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [k]: e.target.value }))
  const video = item.category === 'video'
  // Only what was changed is sent, so a time shown without its seconds is not rewritten.
  const changed = (Object.keys(form) as Key[]).filter((k) => form[k] !== initial[k])
  const rowsReread = changed.includes('category') && ['csv', 'json'].includes(item.file_type)

  const submit = (e: FormEvent) => {
    e.preventDefault()
    void run(async () => {
      const isTime = (k: Key) => k === 'period_from' || k === 'period_to' || k === 'recording_started_at'
      try {
        const { data } = await api.patch<EvidenceItem>(`/evidence/${item.id}`, Object.fromEntries(changed.map((k) => [k, isTime(k) ? localInputToIso(form[k], tz) : form[k]])))
        toast.success(`${item.evidence_code} details updated`)
        onSaved(data)
        onClose()
      } catch (err) {
        toast.error(errorMessage(err))
      }
    })
  }

  return (
    <DialogContent wide title={`Edit evidence ${item.evidence_code}`} description="Corrects the details only. The original file and its hash are not changed. Every change is recorded in the Chain of Custody.">
      <form onSubmit={submit} className="grid gap-4 sm:grid-cols-2">
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-md bg-canvas px-3 py-2.5 sm:col-span-2">
          <p className="min-w-0 text-[13px] text-ink-2">
            File: <span className="font-medium break-all text-ink">{item.original_filename}</span>
            <span className="block text-xs text-muted">Is this the wrong file? Upload the correct one instead.</span>
          </p>
          <Button type="button" size="sm" variant="secondary" onClick={onReplace}>
            <Replace /> Replace File
          </Button>
        </div>
        <Field label="Title">
          <Input required maxLength={255} value={form.title} onChange={set('title')} />
        </Field>
        <Field label="Evidence category" hint={video ? 'A video file always belongs here.' : rowsReread ? 'The rows will be read again from the original file.' : undefined}>
          <NativeSelect value={form.category} onChange={set('category')} disabled={video}>
            {CATEGORIES.filter((c) => video || c !== 'video').map((c) => (
              <option key={c} value={c}>
                {CATEGORY_LABEL[c]}
              </option>
            ))}
          </NativeSelect>
        </Field>
        <Field label="Source description" className="sm:col-span-2" hint="What this file is and where it came from.">
          <Textarea rows={2} maxLength={5000} value={form.source_description} onChange={set('source_description')} />
        </Field>
        <Field label={`Source period from (${tzAbbrev(tz)})`}>
          <Input type="datetime-local" value={form.period_from} onChange={set('period_from')} />
        </Field>
        <Field label={`Source period to (${tzAbbrev(tz)})`}>
          <Input type="datetime-local" min={form.period_from || undefined} value={form.period_to} onChange={set('period_to')} />
        </Field>
        {item.earliest_timestamp && <p className="-mt-2 text-xs text-muted sm:col-span-2">The analysis always uses the times written in the file’s rows, not the period entered here.</p>}
        {video && (
          <>
            <Field label="Camera ID">
              <Input maxLength={100} value={form.camera_id} onChange={set('camera_id')} />
            </Field>
            <Field label="Camera location">
              <Input maxLength={255} value={form.camera_location} onChange={set('camera_location')} />
            </Field>
            <Field label={`Recording started at (${tzAbbrev(tz)})`}>
              <Input type="datetime-local" value={form.recording_started_at} onChange={set('recording_started_at')} />
            </Field>
          </>
        )}
        <div className="sm:col-span-2">
          <DialogFooter>
            <Button type="button" variant="secondary" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" disabled={busy || changed.length === 0}>
              {busy && <Spinner />} Save changes
            </Button>
          </DialogFooter>
        </div>
      </form>
    </DialogContent>
  )
}

function ReplaceFile({ item, onClose, onSaved }: { item: EvidenceItem; onClose: () => void; onSaved: (item: EvidenceItem) => void }) {
  const [file, setFile] = useState<File | null>(null)
  const [category, setCategory] = useState<string>(item.category)
  const [reason, setReason] = useState('')
  const [confirming, setConfirming] = useState(false)
  const [progress, setProgress] = useState<number | null>(null)
  const { busy, run } = useAction()
  const video = file ? isVideoFile(file.name) : item.category === 'video'
  const tooBig = !!file && file.size > maxUploadMb(video) * MB

  const pick = (f: File | null) => {
    setFile(f)
    if (!f) return
    const mp4 = isVideoFile(f.name)
    if (mp4) setCategory('video')
    else if (category === 'video') setCategory(item.category === 'video' ? 'other' : item.category)
  }

  const replace = () =>
    run(async () => {
      if (!file) return
      const body = new FormData()
      body.append('file', file)
      body.append('category', category)
      body.append('reason', reason)
      body.append('confirm', 'true')
      try {
        setProgress(0)
        const { data } = await api.post<EvidenceItem>(`/evidence/${item.id}/replace`, body, {
          timeout: video ? VIDEO_UPLOAD_TIMEOUT : undefined,
          onUploadProgress: (p) => setProgress(p.total ? Math.round((p.loaded / p.total) * 100) : null),
        })
        if (data.processing_status === 'failed') toast.error(`${data.evidence_code} version ${data.version} is stored, but no records could be read. ${data.processing_notes.join(' ')}`)
        else toast.success(`${data.evidence_code} now uses ${data.original_filename} (version ${data.version})`)
        onSaved(data)
        onClose()
      } catch (err) {
        toast.error(errorMessage(err))
        setConfirming(false)
      } finally {
        setProgress(null)
      }
    })

  if (confirming && file)
    return (
      <DialogContent title={`Replace the file of ${item.evidence_code}?`} description="Please check this before you continue.">
        <div className="space-y-4 text-[13px] text-ink-2">
          <div className="flex items-start gap-2.5 rounded-md border border-warn/25 bg-warn-soft px-3 py-2.5 text-warn">
            <TriangleAlert className="mt-0.5 size-4 shrink-0" />
            <p>The existing file will be superseded. It is not deleted: it stays available as a previous version.</p>
          </div>
          <dl className="space-y-2">
            <FileLine label={`Version ${item.version}, superseded`} name={item.original_filename} size={item.file_size} />
            <FileLine label={`Version ${item.version + 1}, current`} name={file.name} size={file.size} note={CATEGORY_LABEL[category as keyof typeof CATEGORY_LABEL]} />
          </dl>
          <p>
            <span className="text-muted">Reason:</span> {reason.trim()}
          </p>
          <ul className="list-disc space-y-1 pl-4 text-xs text-muted">
            <li>The new file gets its own SHA-256 hash and custody history.</li>
            <li>Existing findings still refer to the old file. Run the analysis again to use the new one.</li>
            {(item.period_from || item.period_to || item.recording_started_at) && <li>The entered source period and recording start belong to the old file and are not copied.</li>}
          </ul>
          {progress !== null && (
            <div className="h-1.5 overflow-hidden rounded-full bg-subtle">
              <div className="h-full bg-brand transition-all" style={{ width: `${progress}%` }} />
            </div>
          )}
        </div>
        <DialogFooter>
          <Button variant="secondary" disabled={busy} onClick={() => setConfirming(false)}>
            Back
          </Button>
          <Button disabled={busy} onClick={() => void replace()}>
            {busy ? <Spinner /> : <Replace />} Replace File
          </Button>
        </DialogFooter>
      </DialogContent>
    )

  return (
    <DialogContent title={`Replace the file of ${item.evidence_code}`} description={`Current file: ${item.original_filename} (version ${item.version})`}>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          if (file && !tooBig) setConfirming(true)
        }}
        className="space-y-4"
      >
        <label className="flex cursor-pointer flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-line-strong bg-canvas px-4 py-6 text-center focus-within:border-brand hover:border-brand">
          <FileUp className="size-6 text-muted" />
          <span className="text-sm font-medium break-all text-ink">{file ? file.name : 'Choose the correct file'}</span>
          <span className={cn('text-xs', tooBig ? 'text-danger' : 'text-muted')}>
            {!file ? 'CSV, JSON, TXT, PDF or MP3 up to 25 MB, video (MP4, MOV, AVI, MKV) up to 2 GB' : tooBig ? `${formatBytes(file.size)}, larger than the ${maxUploadMb(video)} MB limit` : formatBytes(file.size)}
          </span>
          <input type="file" className="sr-only" accept={EVIDENCE_ACCEPT} onChange={(e) => pick(e.target.files?.[0] ?? null)} />
        </label>
        <Field label="Evidence category">
          <NativeSelect value={category} onChange={(e) => setCategory(e.target.value)} disabled={video}>
            {CATEGORIES.filter((c) => video || c !== 'video').map((c) => (
              <option key={c} value={c}>
                {CATEGORY_LABEL[c]}
              </option>
            ))}
          </NativeSelect>
        </Field>
        <Field label="Reason for replacement" hint="Recorded in the Chain of Custody and the Audit Log.">
          <Textarea rows={2} required minLength={5} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. The call records of another number were uploaded by mistake" />
        </Field>
        <DialogFooter>
          <Button type="button" variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" disabled={!file || tooBig || reason.trim().length < 5}>
            Continue
          </Button>
        </DialogFooter>
      </form>
    </DialogContent>
  )
}

function FileLine({ label, name, size, note }: { label: string; name: string; size: number; note?: string }) {
  return (
    <div className="rounded-md border border-line px-3 py-2">
      <dt className="text-xs text-muted">{label}</dt>
      <dd className="break-all text-ink">
        {name} <span className="text-xs text-muted">· {formatBytes(size)}{note && ` · ${note}`}</span>
      </dd>
    </div>
  )
}
