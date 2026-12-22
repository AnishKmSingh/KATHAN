import { useState } from 'react'
import { FileUp } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogFooter } from '@/components/ui/dialog'
import { Field, Input, NativeSelect, Textarea } from '@/components/ui/primitives'
import { api, errorMessage, EXTRACTION_TIMEOUT } from '@/lib/api'
import { useAction } from '@/hooks/useApi'
import type { CaseDetail } from '@/types/api'

const roles = ['complainant', 'victim', 'witness', 'person_of_interest', 'other']
const events = ['arrival', 'departure', 'presence', 'absence', 'device_off', 'device_on', 'communication', 'no_communication', 'other']
const claim = { quote: '', summary: '', event: 'other', start: '', end: '', place: '' }
const person = { name: '', role: 'other', phones: '', devices: '' }
const reference = { title: '', source: '' }
type Account = { speaker: string; text: string; claims: (typeof claim)[] }
interface Draft {
  case_number: string; title: string; category: string; timezone: string
  date: string; location: string; description: string
  people: (typeof person)[]; statements: Account[]; references: (typeof reference)[]
}
interface Preview { draft: Draft; source: string; digest: string }

function missing(d: Draft, creating: boolean) {
  const errors: string[] = []
  if (creating) {
    if (!/^[A-Za-z0-9][A-Za-z0-9_/-]{2,49}$/.test(d.case_number.trim())) errors.push('Case ID (3-50 characters)')
    if (d.title.trim().length < 3 || d.title.trim().length > 255) errors.push('Title (3-255 characters)')
    if (d.category.trim().length < 2 || d.category.trim().length > 80) errors.push('Category (2-80 characters)')
    if (!d.timezone.trim()) errors.push('Case timezone')
    if (!d.description.trim()) errors.push('Incident description')
  }
  if (!d.date) errors.push('Incident date')
  if (!d.location.trim()) errors.push('Location')
  if (!d.people.length) errors.push('Add a person')
  if (!d.statements.length) errors.push('Add a statement')
  const names = d.people.map(p => p.name.trim().toLowerCase())
  d.people.forEach((p, i) => {
    if (!names[i] || names.indexOf(names[i]) !== i || !roles.includes(p.role)) errors.push(`Person ${i + 1}: distinct name and role`)
  })
  d.statements.forEach((s, i) => {
    if (!s.speaker || !names.includes(s.speaker.trim().toLowerCase()) || !s.text.trim() || !s.claims.length)
      errors.push(`Statement ${i + 1}: select a speaker, enter text and add a claim`)
    s.claims.forEach((a, j) => {
      if (!a.quote.trim() || !s.text.includes(a.quote.trim()) || !a.summary.trim() || !events.includes(a.event) || (a.end && !a.start))
        errors.push(`Statement ${i + 1}, claim ${j + 1}: check exact quote, summary, event and times`)
    })
  })
  if (d.references.some(r => !r.title.trim() || !r.source.trim())) errors.push('Evidence title and source')
  return errors
}

export function DocumentImport({ c, saved }: { c?: CaseDetail; saved: (id: string) => void }) {
  const [open, setOpen] = useState(false)
  const [file, setFile] = useState<File>()
  const [preview, setPreview] = useState<Preview>()
  const [consent, setConsent] = useState(false)
  const [confirmed, setConfirmed] = useState(false)
  const [error, setError] = useState('')
  const { busy, run } = useAction()
  const d = preview?.draft
  const issues = d ? missing(d, !c) : []
  function change(fn: (draft: Draft) => void) {
    if (!preview) return
    const draft = structuredClone(preview.draft)
    fn(draft)
    setPreview({ ...preview, draft })
    setConfirmed(false)
    setError('')
  }
  function close() {
    setOpen(false)
    setPreview(undefined)
    setFile(undefined)
    setConsent(false)
    setConfirmed(false)
    setError('')
  }
  const submit = (manual = false) => run(async () => {
    if (!file) return
    setError('')
    const body = new FormData()
    body.append('file', file)
    if (preview) {
      body.append('draft', JSON.stringify(preview.draft))
      body.append('digest', preview.digest)
    } else if (manual) body.append('manual', 'true')
    else body.append('consent', String(consent))
    try {
      const { data } = await api.post(c ? `/cases/${c.id}/document-import` : '/cases/document-import', body, { timeout: EXTRACTION_TIMEOUT })
      if (!preview) setPreview(data)
      else {
        toast.success(`${data.statements} statements and ${data.claims} claims imported. ${data.evidence_code} awaits owner approval.`)
        close()
        saved(data.case_id)
      }
    } catch (e) { setError(errorMessage(e)) }
  })
  const section = 'space-y-3 rounded-lg border border-line p-4'
  return (
    <div className={c ? "flex flex-wrap items-center justify-between gap-3 rounded-xl border border-line bg-surface p-4" : undefined}>
      {c && <div><h3 className="font-semibold">Import a case document</h3>
        <p className="text-sm text-muted">Review people, statements, claims and evidence references before saving.</p></div>}
      <Button variant="secondary" onClick={() => setOpen(true)}><FileUp /> {c ? 'Upload document' : 'Upload case document'}</Button>
      <Dialog open={open} onOpenChange={v => {
        if (!v && !busy && (!preview || window.confirm('Discard this unsaved review?'))) close()
      }}>
        <DialogContent wide title={d ? 'Check extracted details' : 'Import a document'} description={c ? c.case_number + ' - ' + c.title : 'Review the document before creating a new active case. You will be the owner.'}>
          <fieldset disabled={busy} className="space-y-4 text-sm">
            {!d ? <>
              <Field label="Searchable PDF or UTF-8 TXT" hint="Up to 8 MB, 80 pages and 50,000 characters. Use OCR first for scans.">
                <Input type="file" accept=".pdf,.txt" onChange={e => { setFile(e.target.files?.[0]); setError('') }} />
              </Field>
              {!c && <p className="text-muted">Review locally fills labelled KATHAN case templates without sending data to Groq. For other documents, enter details manually or choose AI extraction.</p>}
              <label className="flex items-start gap-2"><input type="checkbox" checked={consent} onChange={e => setConsent(e.target.checked)} />
                I am authorised to send this document's text to Groq. Use only permitted data.</label>
            </> : <>
              <details><summary className="cursor-pointer font-semibold text-brand">Compare with original text</summary>
                <pre className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap bg-subtle p-3 text-xs">{preview?.source}</pre>
              </details>
              {!!issues.length && <p className="rounded bg-warn-soft p-3 text-warn">Missing or invalid details. Enter or correct these fields: {issues.join(' · ')}</p>}
              <div className="grid gap-3 sm:grid-cols-2">
                {!c && <>
                  <Field label="Case ID" hint="Unique ID using letters, digits, underscores, hyphens or slashes.">
                    <Input value={d.case_number} onChange={e => change(x => { x.case_number = e.target.value })} />
                  </Field>
                  <Field label="Title"><Input value={d.title} onChange={e => change(x => { x.title = e.target.value })} /></Field>
                  <Field label="Category"><Input value={d.category} onChange={e => change(x => { x.category = e.target.value })} /></Field>
                  <Field label="Case timezone"><Input placeholder="Asia/Kolkata" value={d.timezone} onChange={e => change(x => { x.timezone = e.target.value })} /></Field>
                </>}
                <Field label="Incident date"><Input type="date" readOnly={!!c?.incident_date} value={d.date} onChange={e => change(x => { x.date = e.target.value })} /></Field>
                <Field label="Location"><Input readOnly={!!c?.location} value={d.location} onChange={e => change(x => { x.location = e.target.value })} /></Field>
              </div>
              <Field label="Incident description" hint={c ? 'Existing case details are preserved.' : undefined}><Textarea readOnly={!!c?.description} value={d.description} onChange={e => change(x => { x.description = e.target.value })} /></Field>
              <h3 className="font-semibold">People</h3>
              {d.people.map((p, i) => {
                const existing = c?.persons.find(row => row.name.toLowerCase() === p.name.trim().toLowerCase())
                return <div key={i} className={section}>
                  <div className="grid gap-2 sm:grid-cols-2">
                    <Field label="Full name"><Input value={p.name} onChange={e => change(x => { x.people[i].name = e.target.value })} /></Field>
                    <Field label="Role"><NativeSelect disabled={!!existing} value={existing?.role ?? p.role} onChange={e => change(x => { x.people[i].role = e.target.value })}>
                      {roles.map(r => <option key={r} value={r}>{r.replaceAll('_', ' ')}</option>)}
                    </NativeSelect></Field>
                    {!existing && <>
                      <Field label="Phones, comma separated"><Input value={p.phones} onChange={e => change(x => { x.people[i].phones = e.target.value })} /></Field>
                      <Field label="Device IDs, comma separated"><Input value={p.devices} onChange={e => change(x => { x.people[i].devices = e.target.value })} /></Field>
                    </>}
                  </div>
                  {existing && <p className="text-xs text-muted">Links to the existing person. Confirm the identity. Saved identifiers remain unchanged.</p>}
                  <Button size="sm" variant="ghost" onClick={() => change(x => x.people.splice(i, 1))}>Remove person</Button>
                </div>
              })}
              <Button size="sm" variant="secondary" onClick={() => change(x => x.people.push({ ...person }))}>Add person</Button>
              <h3 className="font-semibold">Statements and claims</h3>
              {d.statements.map((s, i) => {
                const update = (fn: (a: Account) => void) => change(x => fn(x.statements[i]))
                return <div key={i} className={section}>
                  <Field label={`Statement ${i + 1} given by`}><NativeSelect value={s.speaker} onChange={e => update(a => { a.speaker = e.target.value })}>
                    <option value="">Choose a listed person</option>{d.people.map((p, k) => <option key={k} value={p.name}>{p.name}</option>)}
                  </NativeSelect></Field>
                  <Field label="Statement text"><Textarea rows={4} value={s.text} onChange={e => update(a => { a.text = e.target.value })} /></Field>
                  {s.claims.map((a, j) => {
                    const set = (key: keyof typeof claim, value: string) => update(row => { row.claims[j][key] = value })
                    return <div key={j} className="space-y-2 rounded bg-subtle p-3">
                      <Field label={`Claim ${j + 1} - exact quote from statement`}><Textarea value={a.quote} onChange={e => set('quote', e.target.value)} /></Field>
                      <Field label="Claim summary"><Input value={a.summary} onChange={e => set('summary', e.target.value)} /></Field>
                      <div className="grid gap-2 sm:grid-cols-2">
                        <Field label="Event"><NativeSelect value={a.event} onChange={e => set('event', e.target.value)}>{events.map(v => <option key={v} value={v}>{v.replaceAll('_', ' ')}</option>)}</NativeSelect></Field>
                        <Field label="Place"><Input value={a.place} onChange={e => set('place', e.target.value)} /></Field>
                        <Field label="Start (case time)"><Input type="time" value={a.start} onChange={e => set('start', e.target.value)} /></Field>
                        <Field label="End"><Input type="time" value={a.end} onChange={e => set('end', e.target.value)} /></Field>
                      </div>
                      <Button size="sm" variant="ghost" onClick={() => update(row => row.claims.splice(j, 1))}>Remove claim</Button>
                    </div>
                  })}
                  <Button size="sm" variant="secondary" onClick={() => update(a => a.claims.push({ ...claim }))}>Add claim</Button>
                  <Button size="sm" variant="ghost" onClick={() => change(x => x.statements.splice(i, 1))}>Remove statement</Button>
                </div>
              })}
              <Button size="sm" variant="secondary" onClick={() => change(x => x.statements.push({ speaker: '', text: '', claims: [] }))}>Add statement</Button>
              <h3 className="font-semibold">Evidence mentioned in the document</h3>
              {!d.references.length && <p className="text-warn">No evidence references listed. Add any missing sources below.</p>}
              <p className="text-muted">These entries go into the original document's evidence description. Upload the actual recordings or logs separately.</p>
              {d.references.map((r, i) => <div key={i} className={section}>
                <Field label="Evidence title"><Input value={r.title} onChange={e => change(x => { x.references[i].title = e.target.value })} /></Field>
                <Field label="Source"><Input value={r.source} onChange={e => change(x => { x.references[i].source = e.target.value })} /></Field>
                <Button size="sm" variant="ghost" onClick={() => change(x => x.references.splice(i, 1))}>Remove reference</Button>
              </div>)}
              <Button size="sm" variant="secondary" onClick={() => change(x => x.references.push({ ...reference }))}>Add reference</Button>
              <label className="flex items-start gap-2"><input type="checkbox" checked={confirmed} onChange={e => setConfirmed(e.target.checked)} />
                I checked the source and attribution. People, statements and claims will appear immediately. Only the original evidence document waits for owner approval.</label>
            </>}
            {error && <p role="alert" className="text-danger">{error}</p>}
          </fieldset>
          <DialogFooter>
            {!d && <Button variant="secondary" disabled={busy || !file} onClick={() => submit(true)}>{c ? 'Review manually' : 'Review locally'}</Button>}
            <Button disabled={busy || !file || (d ? !confirmed || !!issues.length : !consent)} onClick={() => submit()}>
            {busy ? 'Working...' : d ? (c ? 'Import and request approval' : 'Create case and import') : 'Extract and preview'}
          </Button></DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
