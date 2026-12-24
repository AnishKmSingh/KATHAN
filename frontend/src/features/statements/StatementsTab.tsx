import { AlertTriangle, Check, Download, FileAudio, FileText, FileUp, FileVideo, Languages, Mic, Pencil, Plus, Settings2, Sparkles, Type } from 'lucide-react'
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router'
import { toast } from 'sonner'
import {
  EmptyState,
  ErrorState,
  HighlightedText,
  KeyValue,
  LoadingBlock,
  MethodBadge,
  ProvenanceBadge,
  Spinner,
  SyntheticBadge,
} from '@/components/common'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogFooter } from '@/components/ui/dialog'
import { Badge, Card, CardHeader, Field, Input, NativeSelect, Textarea } from '@/components/ui/primitives'
import { useCase } from '@/features/cases/CaseLayout'
import { useAction, useApi } from '@/hooks/useApi'
import { atLeast } from '@/lib/access'
import { api, downloadFile, errorMessage, EXTRACTION_TIMEOUT, TRANSCRIPTION_TIMEOUT } from '@/lib/api'
import { formatBytes, formatDate, formatDateTime, formatTime, isoToLocalInput, localInputToIso, tzAbbrev } from '@/lib/format'
import { EVENT_TYPE_LABEL, personRoleLabel } from '@/lib/labels'
import { cn } from '@/lib/utils'
import type { ExtractionResult, StatementDetail, StatementSummary, SystemConfig } from '@/types/api'
import { languageLabel, useLanguages } from '@/lib/statementLanguage'
import { ClothingCard } from './Clothing'
import { HistoryDialog, LanguageOptions, OriginalDocumentLink, OriginalPlayer, TranslationBadge, TranslationTab, VerifyOriginalButton } from './StatementLanguage'

const SOURCE_ICON = { text: Type, txt: FileText, pdf: FileText, audio: FileAudio, video: FileVideo }

const RECORDING = /\.(mp3|wav|m4a|ogg|opus|amr|flac|aac|mpga|mpeg|mp4|webm|mov|mkv)$/i

function AddStatementDialog({ onCreated }: { onCreated: (id: string) => void }) {
  const { caseData: c } = useCase()
  const [open, setOpen] = useState(false)
  const [mode, setMode] = useState<'text' | 'file'>('text')
  const [form, setForm] = useState({ title: '', person_id: '', text: '', statement_date: '', reference_date: c.incident_date ?? '', language: '' })
  const [file, setFile] = useState<File | null>(null)
  const [progress, setProgress] = useState<number | null>(null)
  const { busy, run } = useAction()
  const config = useApi(() => api.get<SystemConfig>('/system/config').then((r) => r.data))
  const languages = useLanguages()
  const sarvam = config.data?.translation?.configured ?? false
  // With Sarvam the language can be detected; without it, the old English / Hindi choice stays.
  const language = form.language || (sarvam ? 'auto' : 'en')
  const recording = mode === 'file' && RECORDING.test(file?.name ?? '')
  const willTranscribe = recording && config.data?.speech_to_text.configured
  const viaSarvam = config.data?.speech_to_text.provider === 'sarvam'
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [k]: e.target.value }))

  const submit = (e: FormEvent) => {
    e.preventDefault()
    void run(async () => {
      const body = new FormData()
      body.append('title', form.title)
      if (form.person_id) body.append('person_id', form.person_id)
      if (form.reference_date) body.append('reference_date', form.reference_date)
      const recorded = localInputToIso(form.statement_date, c.timezone)
      if (recorded) body.append('statement_date', recorded)
      body.append('language', language)
      if (mode === 'text') body.append('text', form.text)
      else if (file) body.append('file', file)
      try {
        setProgress(0)
        const { data } = await api.post<StatementDetail>(`/cases/${c.id}/statements`, body, {
          timeout: willTranscribe && !viaSarvam ? TRANSCRIPTION_TIMEOUT : undefined,
          onUploadProgress: (p) => setProgress(p.total ? Math.round((p.loaded / p.total) * 100) : null),
        })
        toast.success('Statement added')
        if (data.transcription_status === 'processing') toast.info('Transcribing the recording with Sarvam AI. The statement updates by itself when it is done.')
        else if (data.translation_status === 'pending' || data.translation_status === 'processing') toast.info('Translating into English with Sarvam AI…')
        if (data.transcription_status === 'unavailable') toast.info('Speech-to-text is not configured. Enter the transcript manually.')
        if (data.transcription_status === 'failed') toast.warning('The recording was saved but not transcribed. See the statement for the reason.')
        setOpen(false)
        setForm((f) => ({ ...f, title: '', text: '' }))
        setFile(null)
        onCreated(data.id)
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
        <Plus /> Add statement
      </Button>
      <DialogContent wide title="Add statement" description="The original file is preserved unchanged; extracted text is stored separately for review.">
        <form onSubmit={submit} className="space-y-4">
          <div className="inline-flex rounded-md border border-line bg-canvas p-0.5">
            {(
              [
                ['text', 'Type or paste text', Type],
                ['file', 'Upload file (TXT, PDF, audio, video)', FileUp],
              ] as const
            ).map(([m, label, Icon]) => (
              <button
                type="button"
                key={m}
                onClick={() => setMode(m)}
                className={cn('flex items-center gap-1.5 rounded px-3 py-1.5 text-[13px] font-medium', mode === m ? 'bg-surface text-ink shadow-card' : 'text-muted')}
              >
                <Icon className="size-3.5" /> {label}
              </button>
            ))}
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field
              label="Title"
              hint={form.title.length > 255 ? `Too long: ${form.title.length}/255 characters. Use a short title; the statement itself goes in the text box or file.` : undefined}
            >
              <Input required aria-invalid={form.title.length > 255} value={form.title} onChange={set('title')} placeholder="e.g. Statement of Arjun" />
            </Field>
            <Field label="Statement given by">
              <NativeSelect value={form.person_id} onChange={set('person_id')}>
                <option value="">Not attributed</option>
                {c.persons.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name} ({personRoleLabel(p.role)})
                  </option>
                ))}
              </NativeSelect>
            </Field>
            <Field label="Date the described events happened" hint="Used to place clock times like “11 PM” on a date. Marked as inferred.">
              <Input type="date" value={form.reference_date} onChange={set('reference_date')} />
            </Field>
            <Field label={`Statement recorded on (optional, ${tzAbbrev(c.timezone)})`} hint="When the person gave this statement.">
              <Input type="datetime-local" value={form.statement_date} onChange={set('statement_date')} />
            </Field>
            <Field label="Language" hint={sarvam ? 'Detected automatically, or choose it. Haryanvi and other dialects: choose Hindi or detection; dialect accuracy is not verified.' : undefined}>
              <NativeSelect value={language} onChange={set('language')}>
                {sarvam && languages.length > 0 ? (
                  <LanguageOptions list={languages} auto />
                ) : (
                  <>
                    <option value="en">English</option>
                    <option value="hi">Hindi</option>
                  </>
                )}
              </NativeSelect>
            </Field>
          </div>
          {mode === 'text' ? (
            <Field label="Statement text">
              <Textarea required rows={7} value={form.text} onChange={set('text')} placeholder="Paste or type the statement exactly as given." />
            </Field>
          ) : (
            <label className="flex cursor-pointer flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-line-strong bg-canvas px-4 py-8 text-center hover:border-brand">
              <FileUp className="size-6 text-muted" />
              <span className="text-sm font-medium text-ink">{file ? file.name : 'Choose a file'}</span>
              <span className="text-xs text-muted">
                {file ? formatBytes(file.size) : 'TXT, PDF, MP3, WAV, M4A, OGG, OPUS, AMR, MP4, WEBM, MOV — up to 25 MB'}
              </span>
              <input
                type="file"
                className="sr-only"
                required
                accept=".txt,.pdf,.mp3,.wav,.m4a,.ogg,.opus,.amr,.flac,.aac,.mpga,.mpeg,.mp4,.webm,.mov,.mkv"
                onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              />
            </label>
          )}
          {recording && config.data && (
            <p className="rounded-md bg-subtle px-3 py-2 text-[13px] text-ink-2">
              {willTranscribe
                ? viaSarvam
                  ? 'This recording will be sent to Sarvam AI (a paid service) to be written down in its original language and script, then translated into English. Recordings over 30 seconds go through Sarvam’s batch service and can take several minutes. The original stays in KATHAN unchanged; check the transcript and translation against it.'
                  : 'This recording will be sent to OpenAI to be turned into text (a paid service). The original stays in KATHAN, and you must check the transcript against it.'
                : 'Speech-to-text is off, so you will type the transcript yourself after uploading.'}
            </p>
          )}
          {!recording && sarvam && language !== 'en-IN' && language !== 'en' && (
            <p className="rounded-md bg-subtle px-3 py-2 text-[13px] text-ink-2">
              The statement text (not the file) will be sent to Sarvam AI (a paid service) to detect its language and translate it into English. The original text is kept exactly as given.
            </p>
          )}
          {progress !== null && (
            <div className="h-1.5 overflow-hidden rounded-full bg-subtle">
              <div className="h-full bg-brand transition-all" style={{ width: `${progress}%` }} />
            </div>
          )}
          {progress === 100 && willTranscribe && !viaSarvam && (
            <p role="status" className="text-[13px] text-muted">
              Uploaded. Transcribing the recording — this can take a few minutes, please keep this window open.
            </p>
          )}
          <DialogFooter>
            <Button type="button" variant="ghost" onClick={() => setOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={busy}>
              {busy && <Spinner />} Add statement
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

/** Correct a statement's details. The text and the preserved original file are not changed here. */
function EditStatementDialog({ st, onSaved }: { st: StatementDetail; onSaved: (data: StatementDetail, claimsAffected: boolean) => void }) {
  const { caseData: c } = useCase()
  const [open, setOpen] = useState(false)
  const initial = () => ({
    title: st.title,
    person_id: st.person_id ?? '',
    statement_date: isoToLocalInput(st.statement_date, c.timezone),
    reference_date: st.reference_date ?? '',
    language: st.language ?? '',
  })
  const [form, setForm] = useState(initial)
  const { busy, run } = useAction()
  const languages = useLanguages()
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [k]: e.target.value }))
  const was = initial()
  // Claims carry the speaker and dates worked out at extraction, so these two changes need a re-extraction.
  const claimsAffected = st.claims.length > 0 && (form.reference_date !== was.reference_date || form.person_id !== was.person_id)
  const unchanged = (Object.keys(form) as (keyof typeof form)[]).every((k) => form[k] === was[k])

  const submit = (e: FormEvent) => {
    e.preventDefault()
    void run(async () => {
      try {
        const { data } = await api.patch<StatementDetail>(`/statements/${st.id}`, {
          title: form.title,
          person_id: form.person_id || null,
          statement_date: localInputToIso(form.statement_date, c.timezone),
          reference_date: form.reference_date || null,
          language: form.language || null,
        })
        setOpen(false)
        onSaved(data, claimsAffected)
      } catch (err) {
        toast.error(errorMessage(err))
      }
    })
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        if (o) setForm(initial())
        setOpen(o)
      }}
    >
      <Button
        size="sm"
        variant="secondary"
        onClick={() => {
          setForm(initial())
          setOpen(true)
        }}
      >
        <Settings2 /> Edit details
      </Button>
      <DialogContent title="Edit statement details" description="Correct the title, who gave it, its dates or language. Each change is recorded in the audit log with its old and new value.">
        <form onSubmit={submit} className="grid gap-4 sm:grid-cols-2">
          <Field label="Title" className="sm:col-span-2">
            <Input required maxLength={255} value={form.title} onChange={set('title')} />
          </Field>
          <Field label="Statement given by" className="sm:col-span-2">
            <NativeSelect value={form.person_id} onChange={set('person_id')}>
              <option value="">Not attributed</option>
              {c.persons.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name} ({personRoleLabel(p.role)})
                </option>
              ))}
            </NativeSelect>
          </Field>
          <Field label="Date the described events happened" hint="Places clock times like “11 PM” on a date.">
            <Input type="date" value={form.reference_date} onChange={set('reference_date')} />
          </Field>
          <Field label={`Statement recorded on (${tzAbbrev(c.timezone)})`} hint="When the person gave this statement.">
            <Input type="datetime-local" value={form.statement_date} onChange={set('statement_date')} />
          </Field>
          <Field label="Language">
            <NativeSelect value={form.language} onChange={set('language')}>
              <option value="">Not set</option>
              {languages.length > 0 ? (
                <LanguageOptions list={languages} current={form.language || undefined} />
              ) : (
                <>
                  <option value="en">English</option>
                  <option value="hi">Hindi</option>
                  {form.language && !['en', 'hi'].includes(form.language) && <option value={form.language}>{form.language}</option>}
                </>
              )}
            </NativeSelect>
          </Field>
          {claimsAffected && (
            <p className="flex gap-2 rounded-md bg-warn-soft px-3 py-2.5 text-[13px] leading-relaxed text-warn sm:col-span-2">
              <AlertTriangle className="mt-0.5 size-4 shrink-0" />
              <span>
                This statement already has {st.claims.length} claim(s), worked out with the old {form.person_id !== was.person_id ? 'speaker' : 'date'}. After saving, re-extract the claims so
                they use the corrected details. Claims you have already reviewed are kept.
              </span>
            </p>
          )}
          <div className="sm:col-span-2">
            <DialogFooter>
              <Button type="button" variant="ghost" onClick={() => setOpen(false)}>
                Cancel
              </Button>
              <Button type="submit" disabled={busy || unchanged}>
                {busy && <Spinner />} Save changes
              </Button>
            </DialogFooter>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  )
}

function StatementPanel({ id, onChanged }: { id: string; onChanged: () => void }) {
  const { caseData: c, reloadCase } = useCase()
  const canEdit = atLeast(c, 'editor')
  const { data: st, error, loading, reload, setData } = useApi(() => api.get<StatementDetail>(`/statements/${id}`).then((r) => r.data), [id])
  const config = useApi(() => api.get<SystemConfig>('/system/config').then((r) => r.data))
  const [activeClaim, setActiveClaim] = useState<string | null>(null)
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState('')
  const [tab, setTab] = useState<'original' | 'translation'>('original')
  const extract = useAction()
  const save = useAction()
  const transcribe = useAction()
  const languages = useLanguages()
  const processing = st?.processing ?? false
  const wasProcessing = useRef(false)

  useEffect(() => {
    setEditing(false)
    setTab('original')
  }, [id])

  // Sarvam work runs in the background: refresh quietly until it is done.
  useEffect(() => {
    if (!processing) {
      if (wasProcessing.current) onChanged()
      wasProcessing.current = false
      return
    }
    wasProcessing.current = true
    const timer = window.setInterval(() => {
      api
        .get<StatementDetail>(`/statements/${id}`)
        .then((r) => setData(r.data))
        .catch(() => undefined)
    }, 4000)
    return () => window.clearInterval(timer)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [processing, id])

  if (error) return <ErrorState message={error} onRetry={reload} />
  if (loading || !st) return <LoadingBlock rows={6} />
  const Icon = SOURCE_ICON[st.source_type] ?? FileText
  const transcribing = st.transcription_status === 'processing'
  const needsTranscript = (st.source_type === 'audio' || st.source_type === 'video') && !st.text && !transcribing
  const llm = config.data?.llm
  const sttProvider = config.data?.speech_to_text.provider === 'sarvam' ? 'Sarvam AI' : 'OpenAI'
  const translationConfigured = config.data?.translation?.configured ?? false
  const langName = languageLabel(st.language, languages)

  const runExtraction = () =>
    extract.run(async () => {
      try {
        const { data } = await api.post<ExtractionResult>(`/statements/${st.id}/extract-claims`, null, { timeout: EXTRACTION_TIMEOUT })
        toast.success(`${data.claims_created} claims extracted — ${data.method_label}`)
        data.warnings.forEach((w) => toast.warning(w))
        await reload()
        onChanged()
        void reloadCase()
      } catch (err) {
        toast.error(errorMessage(err))
        await reload()
      }
    })

  const runTranscription = () =>
    transcribe.run(async () => {
      try {
        const { data } = await api.post<StatementDetail>(`/statements/${st.id}/transcribe`, null, { timeout: TRANSCRIPTION_TIMEOUT })
        setData(data)
        if (data.transcription_status === 'processing') toast.info('Transcribing with Sarvam AI. The statement updates by itself.')
        else if (data.transcription_status === 'completed') toast.success('Recording transcribed. Check the text against the recording.')
        else toast.error(data.transcription_error ?? 'The recording could not be transcribed.')
        onChanged()
      } catch (err) {
        toast.error(errorMessage(err))
        await reload()
      }
    })

  const markChecked = () =>
    save.run(async () => {
      try {
        setData((await api.patch<StatementDetail>(`/statements/${st.id}`, { text_reviewed: true })).data)
        toast.success('Transcript marked as checked')
        onChanged()
      } catch (err) {
        toast.error(errorMessage(err))
      }
    })

  const saveText = () =>
    save.run(async () => {
      try {
        const { data } = await api.patch<StatementDetail>(`/statements/${st.id}`, { text: draft, text_reviewed: true })
        setData(data)
        setEditing(false)
        toast.success('Text saved. Re-run claim extraction to update claims.')
        onChanged()
      } catch (err) {
        toast.error(errorMessage(err))
      }
    })

  return (
    <div className="space-y-4">
      <Card>
        <div className="flex flex-wrap items-start justify-between gap-3 border-b border-line px-4 py-3">
          <div className="flex min-w-0 items-start gap-3">
            <div className="rounded-md bg-subtle p-2 text-muted">
              <Icon className="size-4" />
            </div>
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="text-[15px] font-semibold text-ink">{st.title}</h3>
                {st.is_synthetic && <SyntheticBadge />}
              </div>
              <p className="mt-0.5 text-xs text-muted">
                {st.person_name ? `Given by ${st.person_name}` : 'Not attributed'} · {st.source_type.toUpperCase()}
                {langName && ` · ${langName}${st.language_source === 'detected' ? ' (detected)' : ''}`}
                {st.statement_date && ` · recorded ${formatDateTime(st.statement_date, c.timezone)}`}
                {st.reference_date && ` · events on ${formatDate(st.reference_date)}`}
              </p>
            </div>
          </div>
          <div className="flex flex-wrap gap-2">
            {canEdit && (
              <EditStatementDialog
                st={st}
                onSaved={(data, claimsAffected) => {
                  setData(data)
                  onChanged()
                  if (claimsAffected) {
                    toast.success('Statement details saved', {
                      description: 'Re-extract the claims so they use the corrected details.',
                      action: { label: 'Re-extract', onClick: () => void runExtraction() },
                      duration: 15000,
                    })
                  } else toast.success('Statement details saved')
                }}
              />
            )}
            {st.original_filename && (
              <Button size="sm" variant="secondary" onClick={() => void downloadFile(`/statements/${st.id}/file`, st.original_filename ?? 'statement')}>
                <Download /> Original
              </Button>
            )}
            <HistoryDialog st={st} />
            {canEdit && !needsTranscript && !transcribing && !editing && tab === 'original' && (
              <Button
                size="sm"
                variant="secondary"
                onClick={() => {
                  setDraft(st.text)
                  setEditing(true)
                }}
              >
                <Pencil /> Review text
              </Button>
            )}
          </div>
        </div>

        <div role="tablist" aria-label="Statement version" className="scroll-thin flex overflow-x-auto border-b border-line px-2">
          {(
            [
              ['original', 'Original Statement', FileText],
              ['translation', 'English Translation', Languages],
            ] as const
          ).map(([t, label, TabIcon]) => (
            <button
              key={t}
              type="button"
              role="tab"
              aria-selected={tab === t}
              onClick={() => setTab(t)}
              className={cn(
                '-mb-px flex shrink-0 items-center gap-2 whitespace-nowrap border-b-2 px-3 py-3 text-[13.5px] font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-brand-ring',
                tab === t ? 'border-brand text-brand-strong' : 'border-transparent text-ink-2 hover:text-ink',
              )}
            >
              <TabIcon className="size-4" /> {label}
              {t === 'translation' && <TranslationBadge st={st} />}
            </button>
          ))}
        </div>

        <div className="space-y-4 p-4">
          <OriginalPlayer key={st.id} st={st} />
          <OriginalDocumentLink st={st} />
          {tab === 'translation' ? (
            <TranslationTab key={st.id} st={st} canEdit={canEdit} translationConfigured={translationConfigured} onChanged={(data) => { setData(data); onChanged() }} />
          ) : (
          <>
          {transcribing && (
            <p role="status" className="flex items-center gap-2 rounded-md bg-subtle px-3 py-2 text-[13px] text-ink-2">
              <Spinner /> Transcribing the recording with Sarvam AI in its original language. Long recordings can take several minutes; this page updates by itself.
            </p>
          )}
          {!st.text && (st.transcription_status === 'unavailable' || st.transcription_status === 'failed') && (
            <div className="flex gap-3 rounded-md border border-warn/20 bg-warn-soft px-3 py-2.5 text-[13px] text-warn">
              <Mic className="mt-0.5 size-4 shrink-0" />
              <div className="min-w-0 flex-1">
                <p className="font-medium">
                  {st.transcription_status === 'unavailable' ? 'Not transcribed — speech-to-text is not configured.' : 'Transcription failed.'}
                </p>
                <p className="mt-0.5 text-warn/90">{st.transcription_error} The recording itself is preserved. KATHAN never generates a transcript it did not obtain.</p>
                {canEdit && config.data?.speech_to_text.configured && (
                  <div className="mt-2.5 flex flex-wrap items-center gap-x-3 gap-y-1.5">
                    <Button size="sm" variant="secondary" onClick={() => void runTranscription()} disabled={transcribe.busy}>
                      {transcribe.busy ? <Spinner /> : <Mic />} {transcribe.busy ? 'Transcribing…' : 'Transcribe recording'}
                    </Button>
                    <span className="text-xs">Sends the recording to {sttProvider} (a paid service).</span>
                  </div>
                )}
              </div>
            </div>
          )}
          {st.text_status === 'transcribed' && !st.text_reviewed && !editing && (
            <div className="flex flex-wrap items-center gap-3 rounded-md border border-warn/20 bg-warn-soft px-3 py-2.5 text-[13px] text-warn">
              <AlertTriangle className="size-4 shrink-0" />
              <p className="min-w-0 flex-1 basis-60">
                <span className="font-medium">Written by a machine — not checked yet.</span> Speech-to-text can mishear words or add words nobody said. Compare it with the original recording.
              </p>
              {canEdit && (
                <Button size="sm" variant="secondary" onClick={() => void markChecked()} disabled={save.busy}>
                  <Check /> Mark as checked
                </Button>
              )}
            </div>
          )}
          {st.text_warning && (
            <div className="flex gap-2 rounded-md border border-warn/20 bg-warn-soft px-3 py-2.5 text-[13px] text-warn">
              <AlertTriangle className="mt-0.5 size-4 shrink-0" /> <span>{st.text_warning}</span>
            </div>
          )}
          {st.extraction_error && st.source_type === 'pdf' && !st.text && (
            <div className="rounded-md bg-warn-soft px-3 py-2 text-[13px] text-warn">{st.extraction_error}</div>
          )}

          {transcribing ? null : needsTranscript && !canEdit ? (
            <p className="text-[13px] text-muted">No transcript yet. An Editor of this case can add one.</p>
          ) : needsTranscript || editing ? (
            <div className="space-y-2">
              <Field label={needsTranscript ? 'Manual transcript' : 'Statement text (review / correct extraction)'} hint="Editing the text does not change the preserved original file.">
                <Textarea rows={8} value={editing ? draft : draft} onChange={(e) => setDraft(e.target.value)} onFocus={() => !editing && setEditing(true)} />
              </Field>
              <div className="flex justify-end gap-2">
                {editing && !needsTranscript && (
                  <Button size="sm" variant="ghost" onClick={() => setEditing(false)}>
                    Cancel
                  </Button>
                )}
                <Button size="sm" onClick={() => void saveText()} disabled={save.busy || !draft.trim()}>
                  {save.busy && <Spinner />} Save text
                </Button>
              </div>
            </div>
          ) : (
            <div className="rounded-md border border-line bg-canvas px-4 py-3">
              <HighlightedText
                text={st.text}
                spans={st.claims.filter((cl) => cl.review_status !== 'rejected').map((cl) => ({ id: cl.id, start: cl.char_start, end: cl.char_end, label: cl.claim_code }))}
                activeId={activeClaim}
                onSelect={setActiveClaim}
              />
            </div>
          )}

          {st.transcript_segments.length > 0 && (
            <details className="text-[13px]">
              <summary className="cursor-pointer text-muted">Transcript segments with timestamps ({st.transcript_segments.length})</summary>
              <ul className="mt-2 space-y-1">
                {st.transcript_segments.map((s, i) => (
                  <li key={i} className="flex gap-3">
                    <span className="w-24 shrink-0 font-mono text-xs text-muted">
                      {s.start?.toFixed(1)}s – {s.end?.toFixed(1)}s
                    </span>
                    <span>{s.text}</span>
                  </li>
                ))}
              </ul>
            </details>
          )}

          </>
          )}

          <KeyValue
            className="border-t border-line pt-3"
            items={[
              ['Text status', <Badge key="status" className="bg-subtle text-ink-2">{st.text_status}{st.text_reviewed ? ' · reviewed' : ''}</Badge>],
              [
                'Language',
                langName
                  ? `${langName}${st.language_source === 'detected' ? ' · detected automatically' : st.language_source === 'manual' ? ' · chosen by investigator' : ''}${st.language_confidence != null ? ` (${Math.round(st.language_confidence * 100)}% by the speech model)` : ''}`
                  : 'Not set',
              ],
              ['Translation', `${st.translation_status.replace('_', ' ')}${st.translation_reviewed ? ' · reviewed' : st.translation_text ? ' · pending review' : ''}${st.translation_provider ? ` (${st.translation_provider})` : ''}`],
              ...(st.text_reviewed_by ? ([['Original text reviewed by', `${st.text_reviewed_by}${st.text_reviewed_at ? `, ${formatDateTime(st.text_reviewed_at, c.timezone)}` : ''}`]] as [string, string][]) : []),
              ...(st.source_type === 'audio' || st.source_type === 'video'
                ? ([['Transcription', `${st.transcription_status}${st.transcription_provider ? ` (${st.transcription_provider})` : ''}`]] as [string, string][])
                : []),
              ...(st.original_filename
                ? ([
                    ['Original file', `${st.original_filename} · ${formatBytes(st.file_size)}`],
                    [
                      'SHA-256',
                      <span key="sha" className="flex flex-col gap-1">
                        <span className="font-mono text-xs break-all">{st.sha256}</span>
                        <VerifyOriginalButton key={st.id} st={st} />
                      </span>,
                    ],
                  ] as [string, ReactNode][])
                : ([['Source', 'Entered as text by investigator']] as [string, string][])),
            ]}
          />
        </div>
      </Card>

      <ClothingCard key={st.id} st={st} c={c} canEdit={canEdit} />

      <Card>
        <CardHeader
          title="Claims extracted from this statement"
          description={
            llm?.configured
              ? `AI extraction via ${llm.provider} (${llm.model}). Results must be reviewed.`
              : 'No LLM API key configured — the clearly labelled rule-based fallback will be used (no AI).'
          }
          action={
            canEdit && (
              <Button size="sm" onClick={() => void runExtraction()} disabled={extract.busy || !st.text}>
                {extract.busy ? <Spinner /> : <Sparkles />} {st.claims.length ? 'Re-extract' : 'Extract claims'}
              </Button>
            )
          }
        />
        {st.extraction_status === 'failed' && st.extraction_error && (
          <div className="mx-4 mt-3 flex gap-2 rounded-md bg-danger-soft px-3 py-2 text-[13px] text-danger">
            <AlertTriangle className="mt-0.5 size-4 shrink-0" /> AI extraction failed: {st.extraction_error}
          </div>
        )}
        {st.claims.length === 0 ? (
          <p className="px-4 py-6 text-center text-[13px] text-muted">No claims yet. Extract claims to split the statement into checkable assertions.</p>
        ) : (
          <ul className="divide-y divide-line">
            {st.claims.map((cl) => (
              <li
                key={cl.id}
                onMouseEnter={() => setActiveClaim(cl.id)}
                className={cn('flex items-start gap-3 px-4 py-2.5', activeClaim === cl.id && 'bg-brand-soft/40', cl.review_status === 'rejected' && 'opacity-50')}
              >
                <span className="mt-0.5 font-mono text-xs font-semibold text-brand">{cl.claim_code}</span>
                <div className="min-w-0 flex-1">
                  <p className="text-[13.5px] text-ink">{cl.normalized_claim}</p>
                  <p className="mt-0.5 text-xs text-muted">
                    {EVENT_TYPE_LABEL[cl.event_type] ?? cl.event_type}
                    {cl.time_start && ` · ${formatTime(cl.time_start, c.timezone)}`}
                    {cl.inferred_fields.includes('time_start') && ' (time inferred)'}
                  </p>
                </div>
                <MethodBadge method={cl.extraction_method} />
                <Badge className="bg-subtle text-ink-2">{cl.review_status}</Badge>
              </li>
            ))}
          </ul>
        )}
        {st.claims.length > 0 && (
          <div className="border-t border-line px-4 py-2.5 text-right">
            <Link to="../claims" className="text-xs font-medium text-brand hover:underline">
              {canEdit ? 'Review, edit, accept or reject claims →' : 'See the claims in detail →'}
            </Link>
          </div>
        )}
      </Card>
    </div>
  )
}

export function StatementsTab() {
  const { caseData: c, reloadCase } = useCase()
  const [params, setParams] = useSearchParams()
  const { data, error, loading, reload } = useApi(() => api.get<StatementSummary[]>(`/cases/${c.id}/statements`).then((r) => r.data), [c.id])
  const selected = params.get('id') ?? data?.[0]?.id ?? null
  const select = (id: string) => setParams({ id }, { replace: true })

  return (
    <div>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <p className="text-[13px] text-muted">Statements are the starting point: each is split into structured, source-linked claims.</p>
        {atLeast(c, 'editor') && (
          <AddStatementDialog
            onCreated={(id) => {
              void reload()
              void reloadCase() // refreshes the counts on the tabs
              select(id)
            }}
          />
        )}
      </div>
      {error && <ErrorState message={error} onRetry={reload} />}
      {loading && !data && <LoadingBlock />}
      {data && data.length === 0 && <EmptyState icon={FileText} title="No statements yet">Add a written statement or upload a TXT, PDF, audio or video file.</EmptyState>}
      {data && data.length > 0 && (
        <div className="grid grid-cols-[minmax(0,1fr)] gap-6 lg:grid-cols-[300px_minmax(0,1fr)]">
          <ul className="space-y-1.5">
            {data.map((s) => {
              const Icon = SOURCE_ICON[s.source_type] ?? FileText
              return (
                <li key={s.id}>
                  <button
                    onClick={() => select(s.id)}
                    className={cn(
                      'w-full rounded-lg border px-3 py-2.5 text-left transition-colors',
                      selected === s.id ? 'border-brand/40 bg-surface shadow-card ring-1 ring-brand/20' : 'border-transparent hover:bg-surface',
                    )}
                  >
                    <div className="flex items-center gap-2">
                      <Icon className="size-3.5 text-muted" />
                      <span className="truncate text-[13.5px] font-semibold text-ink">{s.title}</span>
                    </div>
                    <p className="mt-1 text-xs text-muted">
                      {s.person_name ?? 'Unattributed'} · {s.claim_count} claims
                    </p>
                    <div className="mt-1.5 flex flex-wrap gap-1">
                      {s.extraction_method ? <MethodBadge method={s.extraction_method} /> : <ProvenanceBadge kind="none" />}
                      {(s.transcription_status === 'unavailable' || s.transcription_status === 'failed') && s.text_status === 'pending' && (
                        <Badge className="bg-warn-soft text-warn">Transcript needed</Badge>
                      )}
                      {s.transcription_status === 'processing' && <Badge className="bg-subtle text-ink-2">Transcribing…</Badge>}
                      {s.text_status === 'transcribed' && !s.text_reviewed && <Badge className="bg-warn-soft text-warn">Check transcript</Badge>}
                      <TranslationBadge st={s} />
                    </div>
                  </button>
                </li>
              )
            })}
          </ul>
          {selected && <StatementPanel id={selected} onChanged={reload} />}
        </div>
      )}
    </div>
  )
}
