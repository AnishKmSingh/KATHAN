import { AlertTriangle, Check, FileText, History, Languages, Pencil, Play, RefreshCw, ShieldCheck, Sparkles } from 'lucide-react'
import { useEffect, useState } from 'react'
import { toast } from 'sonner'
import { Spinner } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogFooter } from '@/components/ui/dialog'
import { Badge, Field, Input, NativeSelect, Textarea } from '@/components/ui/primitives'
import { useCase } from '@/features/cases/CaseLayout'
import { useAction, useApi } from '@/hooks/useApi'
import { api, downloadFile, errorMessage } from '@/lib/api'
import { formatDateTime } from '@/lib/format'
import { cn } from '@/lib/utils'
import { languageLabel, MACHINE_TRANSLATION_LABEL, useLanguages } from '@/lib/statementLanguage'
import type { IntegrityResult, LanguageOption, StatementDetail, StatementVersion } from '@/types/api'

/** Language choice: automatic detection, or one of the supported languages. */
export function LanguageOptions({ list, auto, current }: { list: LanguageOption[]; auto?: boolean; current?: string }) {
  const codes = new Set(list.map((l) => l.code))
  return (
    <>
      {auto && <option value="auto">Detect automatically</option>}
      {list.map((l) => (
        <option key={l.code} value={l.code}>
          {l.name}
        </option>
      ))}
      {current && current !== 'auto' && !codes.has(current) && <option value={current}>{languageLabel(current, list)}</option>}
    </>
  )
}

/** The original recording (render with key={statement id}), loaded only when the investigator asks to play it (it is fetched with their session). */
export function OriginalPlayer({ st }: { st: StatementDetail }) {
  const [src, setSrc] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => () => void (src && URL.revokeObjectURL(src)), [src])
  if (!st.original_filename || (st.source_type !== 'audio' && st.source_type !== 'video')) return null
  const load = async () => {
    setBusy(true)
    try {
      const r = await api.get<Blob>(`/statements/${st.id}/file`, { responseType: 'blob', timeout: 300_000 })
      setSrc(URL.createObjectURL(r.data))
    } catch (err) {
      toast.error(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="rounded-md border border-line bg-canvas px-3 py-2.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-[13px] font-medium text-ink">Original recording</p>
        <span className="truncate text-xs text-muted">{st.original_filename} · preserved unchanged</span>
      </div>
      {src ? (
        st.source_type === 'video' ? (
          <video controls src={src} className="mt-2 max-h-72 w-full rounded bg-black" />
        ) : (
          <audio controls src={src} className="mt-2 w-full" />
        )
      ) : (
        <Button size="sm" variant="secondary" className="mt-2" onClick={() => void load()} disabled={busy}>
          {busy ? <Spinner /> : <Play />} Play original
        </Button>
      )}
    </div>
  )
}

/** A written original (TXT / PDF) is one click away from its translation. */
export function OriginalDocumentLink({ st }: { st: StatementDetail }) {
  if (!st.original_filename || (st.source_type !== 'pdf' && st.source_type !== 'txt')) return null
  return (
    <button
      type="button"
      onClick={() => void downloadFile(`/statements/${st.id}/file`, st.original_filename ?? 'statement')}
      className="inline-flex items-center gap-1.5 text-xs font-medium text-brand hover:underline"
    >
      <FileText className="size-3.5" /> Open original document ({st.original_filename})
    </button>
  )
}

export function TranslationBadge({ st }: { st: { translation_status: string; translation_reviewed: boolean } }) {
  if (st.translation_status === 'processing' || st.translation_status === 'pending') return <Badge className="bg-subtle text-ink-2">Translating…</Badge>
  if (st.translation_status === 'completed' && !st.translation_reviewed) return <Badge className="bg-warn-soft text-warn">Translation pending review</Badge>
  if (st.translation_status === 'completed') return <Badge className="bg-ok-soft text-ok">Translation reviewed</Badge>
  if (['failed', 'needs_language', 'on_hold'].includes(st.translation_status)) return <Badge className="bg-warn-soft text-warn">Translation needed</Badge>
  return null
}

/** English Translation tab: the original beside the translation, review and correction. */
export function TranslationTab({
  st,
  canEdit,
  translationConfigured,
  onChanged,
}: {
  st: StatementDetail
  canEdit: boolean
  translationConfigured: boolean
  onChanged: (data: StatementDetail) => void
}) {
  const languages = useLanguages()
  const tz = useCase().caseData.timezone
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState('')
  const [note, setNote] = useState('')
  const [lang, setLang] = useState('')
  const save = useAction()
  const translate = useAction()

  const saveTranslation = (reviewed: boolean, text?: string) =>
    save.run(async () => {
      try {
        const { data } = await api.patch<StatementDetail>(`/statements/${st.id}/translation`, { text, reviewed, note: note || null })
        onChanged(data)
        setEditing(false)
        setNote('')
        toast.success(reviewed ? 'Translation saved as reviewed' : 'Translation saved (not yet reviewed)')
      } catch (err) {
        toast.error(errorMessage(err))
      }
    })

  const runTranslation = (replaceReviewed = false) =>
    translate.run(async () => {
      if (st.translation_reviewed && !replaceReviewed) {
        if (!window.confirm('The current translation was reviewed by an investigator. Replace it with a new machine translation? The reviewed version stays in the edit history.')) return
        replaceReviewed = true
      }
      try {
        const { data } = await api.post<StatementDetail>(`/statements/${st.id}/translate`, { language: lang || null, replace_reviewed: replaceReviewed })
        onChanged(data)
        toast.info('Translating with Sarvam AI…')
      } catch (err) {
        toast.error(errorMessage(err))
      }
    })

  const english = st.language === 'en-IN' || st.language === 'en'
  const working = st.translation_status === 'processing' || st.translation_status === 'pending'

  if (english && st.translation_status !== 'completed')
    return <p className="text-[13px] text-muted">This statement is in English, so it needs no translation. The original is on the Original Statement tab.</p>

  if (!st.text)
    return <p className="text-[13px] text-muted">There is no original-language text yet. Once the recording is transcribed (or the text is entered), it can be translated.</p>

  const chooser = canEdit && translationConfigured && (
    <div className="flex flex-wrap items-end gap-2">
      <Field label="Statement language" className="min-w-52">
        <NativeSelect value={lang || st.language || ''} onChange={(e) => setLang(e.target.value)}>
          {!st.language && <option value="">Choose…</option>}
          <LanguageOptions list={languages} current={st.language ?? undefined} />
        </NativeSelect>
      </Field>
      <Button size="sm" variant="secondary" disabled={translate.busy || working || !(lang || st.language)} onClick={() => void runTranslation()}>
        {translate.busy ? <Spinner /> : st.translation_text ? <RefreshCw /> : <Languages />} {st.translation_text ? 'Translate again' : 'Translate into English'}
      </Button>
      <span className="text-xs text-muted">Sends the text (not the file) to Sarvam AI, a paid service.</span>
    </div>
  )

  return (
    <div className="space-y-3">
      {working && (
        <p role="status" className="flex items-center gap-2 rounded-md bg-subtle px-3 py-2 text-[13px] text-ink-2">
          <Spinner /> Translating into English with Sarvam AI. This page updates by itself.
        </p>
      )}
      {['failed', 'needs_language', 'unavailable', 'on_hold'].includes(st.translation_status) && (
        <div className="flex gap-2 rounded-md border border-warn/20 bg-warn-soft px-3 py-2.5 text-[13px] text-warn">
          <AlertTriangle className="mt-0.5 size-4 shrink-0" />
          <div>
            <p className="font-medium">
              {st.translation_status === 'needs_language'
                ? 'Choose the language to translate from.'
                : st.translation_status === 'unavailable'
                  ? 'Translation is not configured.'
                  : st.translation_status === 'on_hold'
                    ? 'Translation is on hold until the extracted text is checked.'
                    : 'Translation failed.'}
            </p>
            {st.translation_error && <p className="mt-0.5 text-warn/90">{st.translation_error} The original statement is unchanged.</p>}
          </div>
        </div>
      )}
      {st.translation_text && (
        <div
          className={cn(
            'flex flex-wrap items-center gap-2 rounded-md border px-3 py-2 text-[13px]',
            st.translation_reviewed ? 'border-ok/25 bg-ok-soft text-ok' : 'border-warn/20 bg-warn-soft text-warn',
          )}
        >
          {st.translation_reviewed ? <ShieldCheck className="size-4 shrink-0" /> : <Sparkles className="size-4 shrink-0" />}
          <span className="font-medium">{st.translation_label ?? MACHINE_TRANSLATION_LABEL}</span>
          <span className="basis-full text-xs opacity-90">
            {st.translation_reviewed
              ? `Reviewed by ${st.translation_reviewed_by ?? 'an investigator'}${st.translation_reviewed_at ? ` on ${formatDateTime(st.translation_reviewed_at, tz)}` : ''}. This is a working translation, not a certified translation.`
              : `Machine translation (${st.translation_provider ?? 'unknown'})${st.translated_at ? `, ${formatDateTime(st.translated_at, tz)}` : ''}. It can be wrong: check it against the original before relying on it. Never present it as a certified translation.`}
          </span>
        </div>
      )}
      {st.translation_outdated && (
        <p className="flex gap-2 rounded-md bg-warn-soft px-3 py-2 text-[13px] text-warn">
          <AlertTriangle className="mt-0.5 size-4 shrink-0" /> The original text was corrected after this translation was made. Translate again, or correct the translation by hand.
        </p>
      )}

      <div className="grid gap-3 lg:grid-cols-2">
        <section className="min-w-0">
          <p className="mb-1.5 text-xs font-medium text-muted">
            Original ({languageLabel(st.language, languages) ?? 'language not set'})
          </p>
          <div lang={st.language ?? undefined} className="max-h-[28rem] overflow-y-auto whitespace-pre-wrap rounded-md border border-line bg-canvas px-4 py-3 text-[13.5px] leading-relaxed text-ink">
            {st.text}
          </div>
        </section>
        <section className="min-w-0">
          <p className="mb-1.5 text-xs font-medium text-muted">English translation</p>
          {editing ? (
            <div className="space-y-2">
              <Textarea rows={12} value={draft} onChange={(e) => setDraft(e.target.value)} aria-label="English translation" />
              <Input value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} placeholder="What did you correct? (optional, kept in the edit history)" />
              <div className="flex flex-wrap justify-end gap-2">
                <Button size="sm" variant="ghost" onClick={() => setEditing(false)}>
                  Cancel
                </Button>
                <Button size="sm" variant="secondary" disabled={save.busy || !draft.trim()} onClick={() => void saveTranslation(false, draft)}>
                  Save draft
                </Button>
                <Button size="sm" disabled={save.busy || !draft.trim()} onClick={() => void saveTranslation(true, draft)}>
                  {save.busy && <Spinner />} Save as reviewed
                </Button>
              </div>
            </div>
          ) : st.translation_text ? (
            <div lang="en" className="max-h-[28rem] overflow-y-auto whitespace-pre-wrap rounded-md border border-line bg-surface px-4 py-3 text-[13.5px] leading-relaxed text-ink">
              {st.translation_text}
            </div>
          ) : (
            <p className="rounded-md border border-dashed border-line px-4 py-6 text-center text-[13px] text-muted">No English translation yet.</p>
          )}
        </section>
      </div>

      {canEdit && !editing && (
        <div className="flex flex-wrap items-center gap-2 border-t border-line pt-3">
          {st.translation_text && (
            <Button
              size="sm"
              variant="secondary"
              disabled={working}
              onClick={() => {
                setDraft(st.translation_text)
                setEditing(true)
              }}
            >
              <Pencil /> Correct translation
            </Button>
          )}
          {st.translation_text && !st.translation_reviewed && (
            <Button size="sm" variant="secondary" disabled={save.busy || working} onClick={() => void saveTranslation(true)}>
              <Check /> Mark as reviewed
            </Button>
          )}
          {!st.translation_text && !translationConfigured && (
            <Button
              size="sm"
              variant="secondary"
              onClick={() => {
                setDraft('')
                setEditing(true)
              }}
            >
              <Pencil /> Enter a translation by hand
            </Button>
          )}
        </div>
      )}
      {chooser}
    </div>
  )
}

const ORIGIN_LABEL = (origin: string) =>
  origin.startsWith('machine:')
    ? `Machine (${origin.slice(8)})`
    : origin.startsWith('extracted:')
      ? `Extracted from ${origin.slice(10).toUpperCase()}`
      : origin === 'typed'
        ? 'Typed when added'
        : 'Investigator'

/** Every saved version of the original text and of the translation, newest first. */
export function HistoryDialog({ st }: { st: StatementDetail }) {
  const [open, setOpen] = useState(false)
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <Button size="sm" variant="secondary" onClick={() => setOpen(true)}>
        <History /> Edit history
      </Button>
      <DialogContent wide title="Edit history" description="Every version of the original-language text and of the English translation. Versions are only added, never changed or removed.">
        {open && <HistoryList id={st.id} />}
        <DialogFooter>
          <Button variant="ghost" onClick={() => setOpen(false)}>
            Close
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function HistoryList({ id }: { id: string }) {
  const tz = useCase().caseData.timezone
  const { data, error, loading } = useApi(() => api.get<StatementVersion[]>(`/statements/${id}/versions`).then((r) => r.data), [id])
  if (error) return <p className="text-[13px] text-danger">{error}</p>
  if (loading || !data) return <Spinner />
  if (data.length === 0) return <p className="text-[13px] text-muted">No versions recorded yet. The first correction or review will start the history.</p>
  const sorted = [...data].sort((a, b) => b.created_at.localeCompare(a.created_at))
  return (
    <ul className="scroll-thin max-h-[60vh] space-y-2 overflow-y-auto">
      {sorted.map((v) => (
        <li key={v.id} className="rounded-md border border-line px-3 py-2">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <Badge className="bg-subtle text-ink-2">{v.kind === 'original' ? 'Original text' : 'English translation'} · v{v.version}</Badge>
            <span className="font-medium text-ink">{ORIGIN_LABEL(v.origin)}</span>
            {v.reviewed && <Badge className="bg-ok-soft text-ok">Reviewed</Badge>}
            {v.kind === 'translation' && v.origin.startsWith('machine:') && <Badge className="bg-warn-soft text-warn">{MACHINE_TRANSLATION_LABEL}</Badge>}
            <span className="ml-auto text-muted">
              {formatDateTime(v.created_at, tz)}
              {v.created_by && ` · ${v.created_by}`}
            </span>
          </div>
          {v.note && <p className="mt-1 text-xs text-ink-2">{v.note}</p>}
          <details className="mt-1">
            <summary className="cursor-pointer text-xs text-muted">Show text ({v.text.length} characters)</summary>
            <p className="mt-1 whitespace-pre-wrap text-[13px] text-ink">{v.text}</p>
            <p className="mt-1 font-mono text-[11px] break-all text-faint">SHA-256 {v.text_sha256}</p>
          </details>
        </li>
      ))}
    </ul>
  )
}

/** Recompute the SHA-256 of the stored original and compare it with the one recorded at upload. */
export function VerifyOriginalButton({ st }: { st: StatementDetail }) {
  const [result, setResult] = useState<IntegrityResult | null>(null)
  const check = useAction()
  if (!st.sha256) return null
  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <Button
        size="sm"
        variant="ghost"
        className="h-7 px-2 text-xs text-brand"
        disabled={check.busy}
        onClick={() =>
          void check.run(async () => {
            try {
              setResult((await api.post<IntegrityResult>(`/statements/${st.id}/verify-original`)).data)
            } catch (err) {
              toast.error(errorMessage(err))
            }
          })
        }
      >
        {check.busy ? <Spinner /> : <ShieldCheck />} Verify original
      </Button>
      {result && (
        <Badge className={result.result === 'intact' ? 'bg-ok-soft text-ok' : 'bg-danger-soft text-danger'}>
          {result.result === 'intact' ? 'Matches the hash recorded at upload' : result.result === 'missing' ? 'Stored file is missing' : 'Stored file has CHANGED'}
        </Badge>
      )}
    </span>
  )
}
