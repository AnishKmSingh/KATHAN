import { Plus, Trash2 } from 'lucide-react'
import { useEffect, useState, type FormEvent } from 'react'
import { useNavigate } from 'react-router'
import { toast } from 'sonner'
import { ErrorState, PageHeader, Spinner } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Card, CardHeader, Field, Input, NativeSelect, Textarea } from '@/components/ui/primitives'
import { useAction, useApi } from '@/hooks/useApi'
import { api, errorMessage } from '@/lib/api'
import { PERSON_ROLE, PERSON_ROLES } from '@/lib/labels'
import type { CaseDetail } from '@/types/api'

interface PersonDraft {
  name: string
  role: string
  phone_numbers: string
  device_ids: string
}

const emptyPerson = (): PersonDraft => ({ name: '', role: 'person_of_interest', phone_numbers: '', device_ids: '' })
const splitList = (s: string) => s.split(',').map((x) => x.trim()).filter(Boolean)

export function NewCasePage() {
  const navigate = useNavigate()
  const categories = useApi(() => api.get<string[]>('/cases/categories').then((r) => r.data))
  const [form, setForm] = useState({
    case_number: '',
    title: '',
    description: '',
    category: '',
    incident_date: '',
    location: '',
    timezone: 'Asia/Kolkata',
  })
  const [persons, setPersons] = useState<PersonDraft[]>([emptyPerson()])
  const [error, setError] = useState<string | null>(null)
  const { busy, run } = useAction()

  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [k]: e.target.value }))

  // A warning only: two cases may have the same title, and the Case ID tells them apart.
  const title = form.title.trim()
  const [sameTitle, setSameTitle] = useState<{ title: string; ids: string[] }>({ title: '', ids: [] })
  useEffect(() => {
    if (title.length < 3) return
    let current = true
    const timer = setTimeout(() => {
      api
        .get<{ case_number: string }[]>('/cases/same-title', { params: { title } })
        .then((r) => current && setSameTitle({ title, ids: r.data.map((c) => c.case_number) }))
        .catch(() => {}) // the warning is optional; creating the case still works
    }, 300)
    return () => {
      current = false
      clearTimeout(timer)
    }
  }, [title])

  const submit = (e: FormEvent) => {
    e.preventDefault()
    setError(null)
    void run(async () => {
      try {
        const { data } = await api.post<CaseDetail>('/cases', {
          ...form,
          incident_date: form.incident_date || null,
          location: form.location || null,
          persons: persons
            .filter((p) => p.name.trim())
            .map((p) => ({ name: p.name.trim(), role: p.role, phone_numbers: splitList(p.phone_numbers), device_ids: splitList(p.device_ids) })),
        })
        toast.success(`Case ${data.case_number} created`)
        navigate(`/cases/${data.id}`)
      } catch (err) {
        setError(errorMessage(err))
      }
    })
  }

  return (
    <form onSubmit={submit} className="mx-auto max-w-3xl">
      <PageHeader title="Create new case" crumbs={[{ label: 'Cases', to: '/cases' }, { label: 'New case' }]} />
      <div className="space-y-5">
        <Card>
          <CardHeader title="Case details" />
          <div className="grid gap-4 p-4 sm:grid-cols-2">
            <Field label="Case ID" hint="Letters, numbers, - and /. Must be unique.">
              <Input required value={form.case_number} onChange={set('case_number')} placeholder="CASE-2026-002" pattern="[A-Za-z0-9][A-Za-z0-9_\-\/]*" />
            </Field>
            <Field label="Category">
              <NativeSelect required value={form.category} onChange={set('category')}>
                <option value="" disabled>
                  Select a category
                </option>
                {(categories.data ?? []).map((c) => (
                  <option key={c}>{c}</option>
                ))}
              </NativeSelect>
            </Field>
            <Field label="Title" className="sm:col-span-2">
              <Input required minLength={3} value={form.title} onChange={set('title')} placeholder="Short descriptive title" />
              {sameTitle.title === title && sameTitle.ids.length > 0 && (
                <p role="status" className="mt-2 rounded-md bg-warn-soft px-3 py-2 text-[13px] text-warn">
                  You can already open a case with this title: <span className="font-mono">{sameTitle.ids.join(', ')}</span>. You can still create this one.
                </p>
              )}
            </Field>
            <Field label="Description" className="sm:col-span-2">
              <Textarea rows={3} value={form.description} onChange={set('description')} placeholder="What is this investigation about?" />
            </Field>
            <Field label="Incident date">
              <Input type="date" value={form.incident_date} onChange={set('incident_date')} />
            </Field>
            <Field label="Relevant location">
              <Input value={form.location} onChange={set('location')} placeholder="Area, address or description" />
            </Field>
            <Field label="Case timezone" hint="All record and claim times are displayed in this timezone.">
              <NativeSelect value={form.timezone} onChange={set('timezone')}>
                {['Asia/Kolkata', 'UTC', 'Europe/London', 'America/New_York', 'Asia/Dubai', 'Asia/Singapore'].map((tz) => (
                  <option key={tz}>{tz}</option>
                ))}
              </NativeSelect>
            </Field>
          </div>
        </Card>

        <Card>
          <CardHeader
            title="Involved persons"
            description="Phone numbers and device IDs are used to link records. They are associations, not proof of use."
            action={
              <Button type="button" size="sm" variant="secondary" onClick={() => setPersons((p) => [...p, emptyPerson()])}>
                <Plus /> Add person
              </Button>
            }
          />
          <div className="space-y-3 p-4">
            {persons.map((p, i) => (
              <div key={i} className="grid gap-3 rounded-md border border-line bg-canvas p-3 sm:grid-cols-[1.2fr_0.9fr_1.2fr_1.2fr_auto]">
                <Input placeholder="Name" value={p.name} onChange={(e) => setPersons((all) => all.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)))} />
                <NativeSelect value={p.role} onChange={(e) => setPersons((all) => all.map((x, j) => (j === i ? { ...x, role: e.target.value } : x)))}>
                  {PERSON_ROLES.map((r) => (
                    <option key={r} value={r}>
                      {PERSON_ROLE[r].label}
                    </option>
                  ))}
                </NativeSelect>
                <Input placeholder="Phone numbers (comma-separated)" value={p.phone_numbers} onChange={(e) => setPersons((all) => all.map((x, j) => (j === i ? { ...x, phone_numbers: e.target.value } : x)))} />
                <Input placeholder="Device IDs (comma-separated)" value={p.device_ids} onChange={(e) => setPersons((all) => all.map((x, j) => (j === i ? { ...x, device_ids: e.target.value } : x)))} />
                <Button type="button" variant="ghost" size="icon" aria-label="Remove person" onClick={() => setPersons((all) => all.filter((_, j) => j !== i))}>
                  <Trash2 />
                </Button>
              </div>
            ))}
            {persons.length === 0 && <p className="text-[13px] text-muted">No persons added. You can add them later from the case overview.</p>}
            {persons.length > 0 && <p className="text-xs text-muted">Photographs are optional. Add them after creating the case, from each person’s Edit button on the case overview.</p>}
          </div>
        </Card>

        {error && <ErrorState message={error} />}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="ghost" onClick={() => navigate('/cases')}>
            Cancel
          </Button>
          <Button type="submit" disabled={busy}>
            {busy && <Spinner />} Create case
          </Button>
        </div>
      </div>
    </form>
  )
}
