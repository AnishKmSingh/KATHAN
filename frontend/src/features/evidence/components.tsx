import { Download, FileUp, Search, ShieldCheck, Upload } from 'lucide-react'
import { Fragment, useState, type FormEvent } from 'react'
import { toast } from 'sonner'
import { CategoryIcon, ErrorState, KeyValue, LoadingBlock, ProvenanceBadge, Spinner, SyntheticBadge } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogFooter, SheetContent } from '@/components/ui/dialog'
import { Badge, Field, Input, NativeSelect, Textarea } from '@/components/ui/primitives'
import { useAction, useApi } from '@/hooks/useApi'
import { atLeast } from '@/lib/access'
import { api, downloadFile, errorMessage } from '@/lib/api'
import { formatBytes, formatDateTime } from '@/lib/format'
import { CATEGORY_LABEL, PROCESSING_LABEL } from '@/lib/labels'
import { cn } from '@/lib/utils'
import type { CaseSummary, EvidenceItem, EvidenceRecord, RecordWithSource } from '@/types/api'

export const CATEGORIES = ['gps', 'call', 'wifi', 'device', 'cctv', 'other'] as const

export function UploadEvidenceDialog({ caseId, onUploaded }: { caseId?: string; onUploaded: () => void }) {
  const [open, setOpen] = useState(false)
  const cases = useApi(() => (caseId ? Promise.resolve([] as CaseSummary[]) : api.get<CaseSummary[]>('/cases').then((r) => r.data)), [caseId])
  const [form, setForm] = useState({ case_id: caseId ?? '', category: 'gps', title: '', source_description: '' })
  const [file, setFile] = useState<File | null>(null)
  const [progress, setProgress] = useState<number | null>(null)
  const { busy, run } = useAction()
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [k]: e.target.value }))

  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (!file) return
    void run(async () => {
      const body = new FormData()
      body.append('file', file)
      body.append('category', form.category)
      if (form.title) body.append('title', form.title)
      body.append('source_description', form.source_description)
      try {
        setProgress(0)
        const { data } = await api.post<EvidenceItem>(`/cases/${form.case_id || caseId}/evidence`, body, {
          onUploadProgress: (p) => setProgress(p.total ? Math.round((p.loaded / p.total) * 100) : null),
        })
        const status = PROCESSING_LABEL[data.processing_status]?.label ?? data.processing_status
        if (data.processing_status === 'failed') toast.error(`${data.evidence_code}: ${status}. ${data.processing_notes.join(' ')}`)
        else toast.success(`${data.evidence_code} uploaded — ${data.record_count} records (${status})`)
        setOpen(false)
        setFile(null)
        setForm((f) => ({ ...f, title: '', source_description: '' }))
        onUploaded()
      } catch (err) {
        toast.error(errorMessage(err))
      } finally {
        setProgress(null)
      }
    })
  }

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <Button onClick={() => setOpen(true)}>
        <Upload /> Upload evidence
      </Button>
      <DialogContent wide title="Upload evidence" description="The original file is stored unchanged with a SHA-256 hash. CSV and JSON files are parsed into timed records.">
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
            <NativeSelect value={form.category} onChange={set('category')}>
              {CATEGORIES.map((c) => (
                <option key={c} value={c}>
                  {CATEGORY_LABEL[c]}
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
          <label className="flex cursor-pointer flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-line-strong bg-canvas px-4 py-7 text-center hover:border-brand sm:col-span-2">
            <FileUp className="size-6 text-muted" />
            <span className="text-sm font-medium text-ink">{file ? file.name : 'Choose a CSV, JSON, TXT or PDF file'}</span>
            <span className="text-xs text-muted">{file ? formatBytes(file.size) : 'Up to 25 MB. Column names such as timestamp, device_id, latitude, caller, callee are detected automatically.'}</span>
            <input type="file" className="sr-only" required accept=".csv,.json,.txt,.pdf" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
          </label>
          {progress !== null && (
            <div className="h-1.5 overflow-hidden rounded-full bg-subtle sm:col-span-2">
              <div className="h-full bg-brand transition-all" style={{ width: `${progress}%` }} />
            </div>
          )}
          <div className="sm:col-span-2">
            <DialogFooter>
              <Button type="submit" disabled={busy || !file}>
                {busy && <Spinner />} Upload and parse
              </Button>
            </DialogFooter>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  )
}

export function EvidenceTable({
  items,
  tz,
  showCase,
  onOpen,
}: {
  items: EvidenceItem[]
  tz: string | ((item: EvidenceItem) => string)
  showCase?: boolean
  onOpen: (item: EvidenceItem) => void
}) {
  const zone = (item: EvidenceItem) => (typeof tz === 'function' ? tz(item) : tz)
  return (
    <table className="w-full min-w-[820px] text-left text-[13px]">
      <thead className="border-b border-line bg-canvas text-xs text-muted">
        <tr>
          <th className="px-4 py-2.5 font-medium">Evidence</th>
          {showCase && <th className="px-3 py-2.5 font-medium">Case</th>}
          <th className="px-3 py-2.5 font-medium">Category</th>
          <th className="px-3 py-2.5 font-medium">Records</th>
          <th className="px-3 py-2.5 font-medium">Source period</th>
          <th className="px-3 py-2.5 font-medium">File</th>
          <th className="px-3 py-2.5 font-medium">Status</th>
        </tr>
      </thead>
      <tbody className="divide-y divide-line">
        {items.map((item) => (
          <tr key={item.id} className="cursor-pointer hover:bg-canvas" onClick={() => onOpen(item)}>
            <td className="px-4 py-3">
              <div className="flex items-center gap-2">
                <span className="font-mono text-xs text-muted">{item.evidence_code}</span>
                {item.is_synthetic && <SyntheticBadge />}
              </div>
              <p className="mt-0.5 font-medium text-ink">{item.title}</p>
            </td>
            {showCase && <td className="px-3 py-3 font-mono text-xs text-ink-2">{item.case_number}</td>}
            <td className="px-3 py-3">
              <span className="flex items-center gap-1.5 text-ink-2">
                <CategoryIcon category={item.category} className="text-muted" /> {CATEGORY_LABEL[item.category]}
              </span>
            </td>
            <td className="px-3 py-3 tabular text-ink-2">
              {item.record_count}
              {item.rejected_row_count > 0 && <span className="ml-1 text-xs text-warn">({item.rejected_row_count} rejected)</span>}
            </td>
            <td className="px-3 py-3 tabular text-xs text-ink-2">
              {item.earliest_timestamp ? (
                <>
                  {formatDateTime(item.earliest_timestamp, zone(item))}
                  <br />→ {formatDateTime(item.latest_timestamp, zone(item))}
                </>
              ) : (
                '—'
              )}
            </td>
            <td className="px-3 py-3 text-xs text-muted">
              {item.original_filename}
              <br />
              {formatBytes(item.file_size)} · <span className="font-mono">{item.sha256.slice(0, 10)}…</span>
            </td>
            <td className="px-3 py-3">
              <Badge className={PROCESSING_LABEL[item.processing_status]?.tone}>{PROCESSING_LABEL[item.processing_status]?.label ?? item.processing_status}</Badge>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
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

export function EvidenceSheet({ itemId, tz, onClose }: { itemId: string | null; tz: string; onClose: () => void }) {
  const item = useApi(() => (itemId ? api.get<EvidenceItem>(`/evidence/${itemId}`).then((r) => r.data) : Promise.resolve(null)), [itemId])
  const [q, setQ] = useState('')
  const [page, setPage] = useState(0)
  const [openRow, setOpenRow] = useState<string | null>(null)
  const records = useApi(
    () =>
      itemId
        ? api.get<{ total: number; items: EvidenceRecord[] }>(`/evidence/${itemId}/records`, { params: { q: q || undefined, limit: 50, offset: page * 50 } }).then((r) => r.data)
        : Promise.resolve(null),
    [itemId, q, page],
  )
  const it = item.data
  return (
    <Dialog open={!!itemId} onOpenChange={(o) => !o && onClose()}>
      <SheetContent
        className="max-w-3xl"
        title={it ? `${it.evidence_code} · ${it.title}` : 'Evidence'}
        description={it ? <span className="flex items-center gap-2"><ProvenanceBadge kind="source" /> Imported data — shown exactly as parsed from the original file.</span> : undefined}
      >
        {item.error && <ErrorState message={item.error} />}
        {!it ? (
          <LoadingBlock />
        ) : (
          <div className="space-y-5">
            <div className="flex flex-wrap gap-2">
              <Button size="sm" variant="secondary" onClick={() => void downloadFile(`/evidence/${it.id}/file`, it.original_filename)}>
                <Download /> Download original
              </Button>
              {it.is_synthetic && <SyntheticBadge />}
            </div>
            <KeyValue
              items={[
                ['Category', CATEGORY_LABEL[it.category]],
                ['Source', it.source_description || '—'],
                ['Original file', `${it.original_filename} (${it.file_type.toUpperCase()}, ${formatBytes(it.file_size)})`],
                [
                  'SHA-256',
                  <span key="sha" className="flex items-start gap-1.5">
                    <ShieldCheck className="mt-0.5 size-3.5 shrink-0 text-brand" />
                    <span className="font-mono text-xs break-all">{it.sha256}</span>
                  </span>,
                ],
                ['Uploaded', `${formatDateTime(it.created_at, tz)} by ${it.uploaded_by_name ?? '—'}`],
                ['Processing', `${PROCESSING_LABEL[it.processing_status]?.label} · ${it.record_count} records · ${it.rejected_row_count} rejected rows`],
                ['Source period', it.earliest_timestamp ? `${formatDateTime(it.earliest_timestamp, tz, { seconds: true })} → ${formatDateTime(it.latest_timestamp, tz, { seconds: true })}` : '—'],
              ]}
            />
            <p className="text-xs text-muted">A hash shows whether the stored copy has changed since upload. It does not by itself establish authenticity or chain of custody.</p>
            {it.processing_notes.length > 0 && (
              <ul className="space-y-1 rounded-md bg-canvas px-3 py-2 text-xs text-ink-2">
                {it.processing_notes.map((n, i) => (
                  <li key={i}>• {n}</li>
                ))}
              </ul>
            )}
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
