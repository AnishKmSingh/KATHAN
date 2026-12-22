import { CircleHelp, Download, Eye, Pencil, Replace, ShieldAlert, ShieldCheck, ShieldX, Upload, type LucideIcon } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'
import { ErrorState, KeyValue, LoadingBlock, Spinner } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/primitives'
import { useAction, useApi } from '@/hooks/useApi'
import { api, downloadFile, errorMessage } from '@/lib/api'
import { formatBytes, formatDateTime } from '@/lib/format'
import { CATEGORY_LABEL } from '@/lib/labels'
import { cn } from '@/lib/utils'
import type { Custody, CustodyEvent, EvidenceItem } from '@/types/api'

const ACTION: Record<string, { label: string; icon: LucideIcon }> = {
  'evidence.approved': { label: 'Approved', icon: ShieldCheck },
  'evidence.rejected': { label: 'Rejected', icon: ShieldX },
  'evidence.uploaded': { label: 'Uploaded', icon: Upload },
  'evidence.viewed': { label: 'Viewed', icon: Eye },
  'evidence.downloaded': { label: 'Original downloaded', icon: Download },
  'evidence.edited': { label: 'Details edited', icon: Pencil },
  'evidence.superseded': { label: 'File superseded by a new version', icon: Replace },
  'evidence.integrity_checked': { label: 'Integrity checked', icon: ShieldCheck },
}

type Tone = { label: string; tone: string }
const NEUTRAL = 'bg-subtle text-ink-2'
const RESULT: Record<string, Tone> = {
  stored: { label: 'Stored and hashed', tone: NEUTRAL },
  opened: { label: 'Opened', tone: NEUTRAL },
  file_sent: { label: 'File sent', tone: NEUTRAL },
  updated: { label: 'Saved', tone: NEUTRAL },
  superseded: { label: 'Kept as previous version', tone: NEUTRAL },
  failed: { label: 'Failed', tone: 'bg-danger-soft text-danger' },
  verified: { label: 'Verified', tone: 'bg-ok-soft text-ok' },
  mismatch: { label: 'Mismatch', tone: 'bg-danger-soft text-danger' },
  unavailable: { label: 'Unavailable', tone: 'bg-warn-soft text-warn' },
}

const STATUS: Record<string, { icon: LucideIcon; text: string; box: string }> = {
  verified: { icon: ShieldCheck, text: 'The stored file matches the hash recorded at upload.', box: 'border-ok/25 bg-ok-soft text-ok' },
  mismatch: { icon: ShieldX, text: 'The stored file is different from the one that was uploaded. Do not rely on it until this is explained.', box: 'border-danger/25 bg-danger-soft text-danger' },
  unavailable: { icon: ShieldAlert, text: 'The check could not be completed, so the file is not verified.', box: 'border-warn/25 bg-warn-soft text-warn' },
}
const UNCHECKED = { icon: CircleHelp, text: 'Nobody has checked the stored file yet.', box: 'border-line bg-canvas text-ink-2' }

const FIELD: Record<string, string> = {
  title: 'Title',
  source_description: 'Source description',
  category: 'Category',
  period_from: 'Source period from',
  period_to: 'Source period to',
  camera_id: 'Camera ID',
  camera_location: 'Camera location',
  recording_started_at: 'Recording start',
}

function shown(field: string, value: string | null, when: (iso: string) => string) {
  if (!value) return 'empty'
  if (['period_from', 'period_to', 'recording_started_at'].includes(field)) return when(value)
  if (field === 'category') return CATEGORY_LABEL[value as keyof typeof CATEGORY_LABEL] ?? value
  return `“${value}”`
}

const RECENT = 6

export function CustodySection({ item, tz }: { item: EvidenceItem; tz: string }) {
  const { data, error, reload, setData } = useApi(() => api.get<Custody>(`/evidence/${item.id}/custody`).then((r) => r.data), [item.id])
  const verify = useAction()
  const download = useAction()
  const when = (iso: string) => formatDateTime(iso, tz, { seconds: true })

  const onVerify = () =>
    verify.run(async () => {
      try {
        // Hashing a large video takes a while; the server answers when it is done.
        setData((await api.post<Custody>(`/evidence/${item.id}/verify`, undefined, { timeout: 0 })).data)
      } catch (e) {
        toast.error(`The file was not verified. ${errorMessage(e)}`)
      }
    })

  const onDownload = () =>
    download.run(async () => {
      try {
        await downloadFile(`/evidence/${item.id}/file`, item.original_filename)
      } catch {
        toast.error('The original file could not be downloaded.')
      }
      void reload()
    })

  const check = data?.last_check
  const status = (check && STATUS[check.result]) || UNCHECKED

  return (
    <section aria-labelledby="custody-title" className="rounded-lg border border-line bg-surface">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-3">
        <h4 id="custody-title" className="text-sm font-semibold text-ink">
          Evidence Integrity & Chain of Custody
        </h4>
        <div className="flex gap-2">
          <Button size="sm" variant="secondary" disabled={download.busy} onClick={() => void onDownload()}>
            {download.busy ? <Spinner /> : <Download />} Download original
          </Button>
          <Button size="sm" disabled={verify.busy} onClick={() => void onVerify()}>
            {verify.busy ? <Spinner /> : <ShieldCheck />} {verify.busy ? 'Checking…' : 'Verify Integrity'}
          </Button>
        </div>
      </header>

      <div className="space-y-4 p-4">
        {data && (
          <div role="status" className={cn('flex items-start gap-2.5 rounded-md border px-3 py-2.5', status.box)}>
            <status.icon className="mt-0.5 size-4 shrink-0" />
            <div className="min-w-0 text-[13px]">
              <p>
                <span className="font-semibold">{check ? (RESULT[check.result]?.label ?? check.result) : 'Not verified yet'}.</span> {status.text}
              </p>
              {check && (
                <p className="mt-0.5 text-xs text-ink-2">
                  Last checked {when(check.created_at)} by {check.actor_name}
                  {check.reason && ` · ${check.reason}`}
                </p>
              )}
              {check?.result === 'mismatch' && check.sha256 && <p className="mt-1 font-mono text-xs break-all text-ink-2">Hash now: {check.sha256}</p>}
            </div>
          </div>
        )}

        <KeyValue
          items={[
            ['Evidence ID', <span key="code" className="font-mono text-xs">{item.evidence_code}, version {item.version}</span>],
            ['Original filename', <span key="name" className="break-all">{item.original_filename}</span>],
            ['File type and size', `${item.file_type.toUpperCase()}, ${formatBytes(item.file_size)}`],
            ['Uploaded', when(item.created_at)],
            ['Uploaded by', item.uploaded_by_name ?? '—'],
            ['SHA-256 at upload', <span key="sha" className="font-mono text-xs break-all">{item.sha256}</span>],
          ]}
        />

        <div>
          <div className="mb-2 flex flex-wrap items-baseline justify-between gap-x-3">
            <h5 className="text-[13px] font-semibold text-ink">Chain of Custody</h5>
            <span className="text-xs text-muted">File handling only, oldest first. Times in {tz}</span>
          </div>
          {error ? <ErrorState message={error} onRetry={reload} /> : !data ? <LoadingBlock rows={2} /> : <History data={data} when={when} />}
        </div>

        <p className="border-t border-line pt-3 text-xs leading-relaxed text-muted">
          A matching hash shows that the stored file is the same as the one uploaded. It does not prove that the file was authentic before upload, or that it was collected lawfully.
        </p>
      </div>
    </section>
  )
}

function History({ data, when }: { data: Custody; when: (iso: string) => string }) {
  const [all, setAll] = useState(false)
  const hidden = all ? 0 : Math.max(0, data.events.length - RECENT)
  return (
    <>
      {!data.tracked_from_upload && (
        <p className="mb-2 text-xs text-muted">This item was uploaded before KATHAN recorded views and downloads, so earlier ones are missing here.</p>
      )}
      {data.events.length === 0 && <p className="text-xs text-muted">No handling events are recorded for this item.</p>}
      {hidden > 0 && (
        <Button size="xs" variant="secondary" className="mb-2" onClick={() => setAll(true)}>
          Show {hidden} earlier {hidden === 1 ? 'event' : 'events'}
        </Button>
      )}
      <ol className={cn('divide-y divide-line', all && 'scroll-thin max-h-96 overflow-y-auto')}>
        {data.events.slice(hidden).map((e) => (
          <Row key={e.id} e={e} when={when} />
        ))}
      </ol>
    </>
  )
}

function Row({ e, when }: { e: CustodyEvent; when: (iso: string) => string }) {
  const action = ACTION[e.action] ?? { label: e.action, icon: CircleHelp }
  const result = RESULT[e.result] ?? { label: e.result, tone: NEUTRAL }
  return (
    <li className="flex items-start gap-3 py-2">
      <span className="mt-0.5 rounded-md bg-brand-soft p-1.5 text-brand-strong">
        <action.icon className="size-3.5" />
      </span>
      <div className="min-w-0 flex-1 text-[13px]">
        <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-ink">
          <span className="font-medium">{action.label}</span>
          <Badge className={result.tone}>{result.label}</Badge>
        </p>
        <p className="text-xs text-muted">
          {e.actor_name}
          {e.investigator_id && <span className="font-mono"> · {e.investigator_id}</span>}
          {e.reason && ` · ${e.reason}`}
        </p>
        {e.changes.map((c) => (
          <p key={c.field} className="text-xs break-words text-ink-2">
            {FIELD[c.field] ?? c.field}: {shown(c.field, c.before, when)} → {shown(c.field, c.after, when)}
          </p>
        ))}
      </div>
      <time dateTime={e.created_at} className="shrink-0 pt-0.5 text-xs tabular text-muted">
        {when(e.created_at)}
      </time>
    </li>
  )
}
