import { Check, ImagePlus, MapPin, Pencil, Plus, ScanFace, Trash2, Undo2, X } from 'lucide-react'
import { useRef, useState, type FormEvent, type ReactNode } from 'react'
import { Link } from 'react-router'
import { toast } from 'sonner'
import { KeyValue, Spinner } from '@/components/common'
import { PersonAvatar } from '@/components/PersonAvatar'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogFooter } from '@/components/ui/dialog'
import { Badge, Card, CardHeader, Field, Input, NativeSelect, Textarea } from '@/components/ui/primitives'
import { useAction, useApi } from '@/hooks/useApi'
import { atLeast } from '@/lib/access'
import { api, errorMessage } from '@/lib/api'
import { formatDate, formatDateTime } from '@/lib/format'
import { PERSON_ROLE, PERSON_ROLES, personRoleLabel } from '@/lib/labels'
import { cn } from '@/lib/utils'
import type { CaseDetail, Person } from '@/types/api'
import { workflowSteps } from '@/lib/workflow'
import { FindInCctv } from '@/features/videoIntel/FaceSearch'
import { CaseRecordsCard } from './CaseRecordsCard'
import { CaseStatusCard } from './CaseStatusCard'
import { useCase } from './CaseLayout'
import { PasswordConfirmDialog } from './PasswordConfirmDialog'

function WorkflowSteps({ c }: { c: CaseDetail }) {
  const steps = workflowSteps(c.stats)
  const next = steps.findIndex((x) => !x.done)
  return (
    <Card>
      <CardHeader title="Investigation workflow" description="Statement → claims → evidence → correlation → review → report" />
      <ol className="grid gap-px overflow-hidden rounded-b-lg bg-line sm:grid-cols-3 xl:grid-cols-6">
        {steps.map((step, i) => (
          <li key={step.label} className="bg-surface">
            <Link to={step.to} className={cn('flex h-full flex-col gap-2 p-3.5 hover:bg-canvas', i === next && 'bg-brand-soft/50')}>
              <span
                className={cn(
                  'flex size-6 items-center justify-center rounded-full text-xs font-semibold',
                  step.done ? 'bg-brand text-white' : i === next ? 'bg-surface text-brand ring-2 ring-brand' : 'bg-subtle text-muted',
                )}
              >
                {step.done ? <Check className="size-3.5" /> : i + 1}
              </span>
              <span className="text-[13px] font-semibold text-ink">{step.label}</span>
              <span className="text-xs text-muted">{step.detail}</span>
            </Link>
          </li>
        ))}
      </ol>
    </Card>
  )
}

function EditCaseDialog({ c, onSaved }: { c: CaseDetail; onSaved: () => void }) {
  const [open, setOpen] = useState(false)
  const categories = useApi(() => api.get<string[]>('/cases/categories').then((r) => r.data))
  const [form, setForm] = useState({
    title: c.title,
    description: c.description,
    category: c.category,
    incident_date: c.incident_date ?? '',
    location: c.location ?? '',
  })
  const [reviewing, setReviewing] = useState(false)
  const { busy, run } = useAction()
  // These identify the incident in every list and report, so a change is shown once more before it is saved.
  const critical = [
    { label: 'Title', before: c.title, after: form.title },
    { label: 'Incident date', before: formatDate(c.incident_date), after: formatDate(form.incident_date || null) },
  ].filter((x) => x.before !== x.after)
  const change = (o: boolean) => {
    setReviewing(false)
    setOpen(o)
  }
  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (critical.length > 0 && !reviewing) return setReviewing(true)
    void run(async () => {
      try {
        await api.patch(`/cases/${c.id}`, { ...form, incident_date: form.incident_date || null, location: form.location || null })
        toast.success('Case updated')
        change(false)
        onSaved()
      } catch (err) {
        toast.error(errorMessage(err))
      }
    })
  }
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [k]: e.target.value }))
  return (
    <Dialog open={open} onOpenChange={change}>
      <Button size="sm" variant="secondary" onClick={() => setOpen(true)}>
        <Pencil /> Edit
      </Button>
      <DialogContent title={reviewing ? 'Save these changes?' : 'Edit case metadata'} description="Changes are recorded in the audit log.">
        {reviewing && (
          <form onSubmit={submit} className="space-y-4">
            <p className="text-[13.5px] text-ink-2">You are changing important details of {c.case_number}. The previous values stay in the audit log.</p>
            <dl className="space-y-3">
              {critical.map((x) => (
                <div key={x.label} className="rounded-md border border-line px-3.5 py-2.5 text-[13.5px]">
                  <dt className="text-xs font-medium text-muted">{x.label}</dt>
                  <dd className="mt-1 break-words text-muted line-through">{x.before}</dd>
                  <dd className="mt-0.5 break-words font-medium text-ink">{x.after}</dd>
                </div>
              ))}
            </dl>
            <DialogFooter>
              <Button type="button" variant="ghost" onClick={() => setReviewing(false)}>
                Back
              </Button>
              <Button type="submit" disabled={busy}>
                {busy && <Spinner />} Confirm and save
              </Button>
            </DialogFooter>
          </form>
        )}
        <form onSubmit={submit} className={reviewing ? 'hidden' : 'grid gap-4 sm:grid-cols-2'}>
          <Field label="Title" className="sm:col-span-2">
            <Input required minLength={3} value={form.title} onChange={set('title')} />
          </Field>
          <Field label="Category">
            <NativeSelect value={form.category} onChange={set('category')}>
              {[form.category, ...(categories.data ?? []).filter((x) => x !== form.category)].map((x) => (
                <option key={x}>{x}</option>
              ))}
            </NativeSelect>
          </Field>
          <Field label="Incident date">
            <Input type="date" value={form.incident_date} onChange={set('incident_date')} />
          </Field>
          <Field label="Location" className="sm:col-span-2">
            <Input value={form.location} onChange={set('location')} />
          </Field>
          <Field label="Description" className="sm:col-span-2">
            <Textarea rows={4} value={form.description} onChange={set('description')} />
          </Field>
          <div className="sm:col-span-2">
            <DialogFooter>
              <Button type="button" variant="ghost" onClick={() => setOpen(false)}>
                Cancel
              </Button>
              <Button type="submit" disabled={busy}>
                {busy && <Spinner />} Save changes
              </Button>
            </DialogFooter>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  )
}

/** The Case ID identifies the case everywhere, so only the owner changes it, with their password. */
function ChangeCaseIdDialog({ c, onSaved }: { c: CaseDetail; onSaved: () => void }) {
  const [open, setOpen] = useState(false)
  const [number, setNumber] = useState('')
  const next = number.trim().toUpperCase()
  return (
    <>
      <button
        type="button"
        className="ml-2 text-xs font-medium text-brand hover:underline"
        onClick={() => {
          setNumber('')
          setOpen(true)
        }}
      >
        Change
      </button>
      <PasswordConfirmDialog
        open={open}
        onOpenChange={setOpen}
        title="Change the Case ID"
        description={`${c.title} · ${c.case_number}`}
        confirmLabel="Change Case ID"
        ready={next.length >= 3 && next !== c.case_number}
        onConfirm={async (password) => {
          await api.post(`/cases/${c.id}/case-number`, { case_number: next, password })
          toast.success(`The Case ID is now ${next}`)
          setOpen(false)
          onSaved()
        }}
      >
        <p className="text-[13.5px] leading-relaxed text-ink-2">
          Reports you have already generated keep the old Case ID. Both IDs are recorded in the audit log.
        </p>
        <Field label="New Case ID" hint="Letters, numbers, - _ and /">
          <Input required minLength={3} maxLength={50} pattern="[A-Za-z0-9][A-Za-z0-9_\-\/]*" className="font-mono uppercase" value={number} onChange={(e) => setNumber(e.target.value)} autoComplete="off" spellCheck={false} />
        </Field>
      </PasswordConfirmDialog>
    </>
  )
}

const PHOTO_TYPES = ['image/jpeg', 'image/png', 'image/webp']
const PHOTO_EXTENSIONS = /\.(jpe?g|png|webp)$/i
const MAX_PHOTO_MB = 5

function photoProblem(file: File): string | null {
  if (!PHOTO_TYPES.includes(file.type) && !PHOTO_EXTENSIONS.test(file.name)) return 'Use a JPG, JPEG, PNG or WEBP image.'
  if (file.size > MAX_PHOTO_MB * 1024 * 1024) return `The photograph is larger than ${MAX_PHOTO_MB} MB.`
  if (file.size === 0) return 'The file is empty.'
  return null
}

function PersonDialog({ caseId, person, onSaved, trigger }: { caseId: string; person?: Person; onSaved: () => void; trigger: ReactNode }) {
  const initial = () => ({
    name: person?.name ?? '',
    role: person?.role ?? 'other',
    phone_numbers: person?.phone_numbers.join(', ') ?? '',
    device_ids: person?.device_ids.join(', ') ?? '',
    aliases: person?.aliases.join(', ') ?? '',
    notes: person?.notes ?? '',
  })
  const [open, setOpen] = useState(false)
  const [form, setForm] = useState(initial)
  const [photo, setPhoto] = useState<{ file: File; preview: string } | null>(null)
  const [removePhoto, setRemovePhoto] = useState(false)
  const [permission, setPermission] = useState(false)
  const [photoError, setPhotoError] = useState<string | null>(null)
  const savedId = useRef<string | null>(null) // a new person already created, if the photo upload then failed
  const fileInput = useRef<HTMLInputElement>(null)
  const { busy, run } = useAction()
  const list = (s: string) => s.split(',').map((x) => x.trim()).filter(Boolean)

  const clearPhoto = () => {
    setPhoto((p) => {
      if (p) URL.revokeObjectURL(p.preview)
      return null
    })
    setPermission(false)
    setPhotoError(null)
    if (fileInput.current) fileInput.current.value = ''
  }
  const openChange = (next: boolean) => {
    if (next) {
      setForm(initial())
      setRemovePhoto(false)
      savedId.current = null
    }
    clearPhoto()
    setOpen(next)
  }
  const choose = (file: File | undefined) => {
    if (!file) return
    const problem = photoProblem(file)
    if (problem) {
      clearPhoto()
      setPhotoError(problem)
      return
    }
    clearPhoto()
    setPhoto({ file, preview: URL.createObjectURL(file) })
    setRemovePhoto(false)
  }

  const submit = (e: FormEvent) => {
    e.preventDefault()
    void run(async () => {
      const body = { ...form, phone_numbers: list(form.phone_numbers), device_ids: list(form.device_ids), aliases: list(form.aliases) }
      let id = person?.id ?? savedId.current
      try {
        if (id) await api.patch(`/persons/${id}`, body)
        else id = savedId.current = (await api.post<Person>(`/cases/${caseId}/persons`, body)).data.id
      } catch (err) {
        toast.error(errorMessage(err))
        return
      }
      try {
        if (photo) {
          const data = new FormData()
          data.append('file', photo.file)
          data.append('permission_confirmed', String(permission))
          await api.post(`/persons/${id}/photo`, data)
        } else if (removePhoto && person?.has_photo) {
          await api.delete(`/persons/${id}/photo`)
        }
      } catch (err) {
        // The details are saved; keep the dialog open so the photo can be fixed or left out.
        setPhotoError(errorMessage(err))
        toast.error(`${form.name} was saved, but the photograph was not: ${errorMessage(err)}`)
        onSaved()
        return
      }
      toast.success(person ? 'Person updated' : 'Person added')
      openChange(false)
      onSaved()
    })
  }
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [k]: e.target.value }))
  const showsStored = !!person?.has_photo && !removePhoto && !photo
  return (
    <Dialog open={open} onOpenChange={openChange}>
      <span onClick={() => openChange(true)}>{trigger}</span>
      <DialogContent title={person ? `Edit ${person.name}` : 'Add person'} description="Identifiers link evidence records to this person. They are associations, not proof of use.">
        <form onSubmit={submit} className="grid gap-4 sm:grid-cols-2">
          <div className="flex items-start gap-4 rounded-lg border border-line bg-canvas p-3 sm:col-span-2">
            <PersonAvatar
              personId={person?.id ?? 'new'}
              name={form.name || '?'}
              version={showsStored ? person?.photo_updated_at : null}
              src={photo?.preview}
              size="lg"
            />
            <div className="min-w-0 flex-1 space-y-2">
              <div>
                <p className="text-[13px] font-medium text-ink-2">Photograph <span className="font-normal text-muted">(optional)</span></p>
                <p className="text-xs text-muted">JPG, PNG or WEBP, up to {MAX_PHOTO_MB} MB. Location and camera details are removed when it is saved.</p>
              </div>
              <div className="flex flex-wrap gap-2">
                <input
                  ref={fileInput}
                  type="file"
                  accept="image/jpeg,image/png,image/webp,.jpg,.jpeg,.png,.webp"
                  className="sr-only"
                  id={`photo-${person?.id ?? 'new'}`}
                  onChange={(e) => choose(e.target.files?.[0])}
                />
                <Button type="button" size="sm" variant="secondary" onClick={() => fileInput.current?.click()}>
                  <ImagePlus /> {showsStored || photo ? 'Replace photo' : 'Upload photo'}
                </Button>
                {photo && (
                  <Button type="button" size="sm" variant="ghost" onClick={clearPhoto}>
                    <X /> Cancel new photo
                  </Button>
                )}
                {showsStored && (
                  <Button type="button" size="sm" variant="ghost" onClick={() => setRemovePhoto(true)}>
                    <Trash2 /> Remove photo
                  </Button>
                )}
                {removePhoto && !photo && (
                  <Button type="button" size="sm" variant="ghost" onClick={() => setRemovePhoto(false)}>
                    <Undo2 /> Keep photo
                  </Button>
                )}
              </div>
              {removePhoto && !photo && <p className="text-xs text-warn">The photograph will be removed when you save.</p>}
              {photo && (
                <label className="flex items-start gap-2 text-xs leading-relaxed text-ink-2">
                  <input type="checkbox" required className="mt-0.5 accent-brand" checked={permission} onChange={(e) => setPermission(e.target.checked)} />
                  <span>I confirm I have permission or lawful authority to use this photograph of this person for this investigation.</span>
                </label>
              )}
              {photoError && <p className="text-xs text-danger" role="alert">{photoError}</p>}
            </div>
          </div>
          <Field label="Name">
            <Input required value={form.name} onChange={set('name')} />
          </Field>
          <Field label="Role">
            <NativeSelect value={form.role} onChange={set('role')}>
              {PERSON_ROLES.map((r) => (
                <option key={r} value={r}>
                  {PERSON_ROLE[r].label}
                </option>
              ))}
            </NativeSelect>
          </Field>
          <Field label="Phone numbers" hint="Comma-separated">
            <Input value={form.phone_numbers} onChange={set('phone_numbers')} />
          </Field>
          <Field label="Device IDs" hint="Comma-separated (as they appear in records)">
            <Input value={form.device_ids} onChange={set('device_ids')} />
          </Field>
          <Field label="Aliases / other names" className="sm:col-span-2">
            <Input value={form.aliases} onChange={set('aliases')} />
          </Field>
          <Field label="Notes" className="sm:col-span-2">
            <Textarea rows={2} value={form.notes} onChange={set('notes')} />
          </Field>
          <div className="sm:col-span-2">
            <DialogFooter>
              <Button type="submit" disabled={busy}>
                {busy && <Spinner />} Save
              </Button>
            </DialogFooter>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  )
}

function LocationDialog({ c, onSaved }: { c: CaseDetail; onSaved: () => void }) {
  const [open, setOpen] = useState(false)
  const [form, setForm] = useState({ name: '', kind: 'place', latitude: '', longitude: '', radius_m: '200', associated_person_id: '', wifi_ssids: '', keywords: '' })
  const { busy, run } = useAction()
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [k]: e.target.value }))
  const list = (s: string) => s.split(',').map((x) => x.trim()).filter(Boolean)
  const submit = (e: FormEvent) => {
    e.preventDefault()
    void run(async () => {
      try {
        await api.post(`/cases/${c.id}/locations`, {
          name: form.name,
          kind: form.kind,
          latitude: form.latitude ? Number(form.latitude) : null,
          longitude: form.longitude ? Number(form.longitude) : null,
          radius_m: Number(form.radius_m) || 200,
          associated_person_id: form.associated_person_id || null,
          wifi_ssids: list(form.wifi_ssids),
          keywords: list(form.keywords),
        })
        toast.success('Reference location added')
        setOpen(false)
        onSaved()
      } catch (err) {
        toast.error(errorMessage(err))
      }
    })
  }
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <Button size="sm" variant="secondary" onClick={() => setOpen(true)}>
        <Plus /> Add location
      </Button>
      <DialogContent title="Add reference location" description="Used to compare location claims (e.g. “home”) with location records.">
        <form onSubmit={submit} className="grid gap-4 sm:grid-cols-2">
          <Field label="Name" className="sm:col-span-2">
            <Input required value={form.name} onChange={set('name')} placeholder="e.g. Arjun's residence" />
          </Field>
          <Field label="Type">
            <NativeSelect value={form.kind} onChange={set('kind')}>
              <option value="residence">Residence</option>
              <option value="workplace">Workplace</option>
              <option value="place">Other place</option>
            </NativeSelect>
          </Field>
          <Field label="Associated person" hint="A residence linked to the speaker resolves “home”.">
            <NativeSelect value={form.associated_person_id} onChange={set('associated_person_id')}>
              <option value="">None</option>
              {c.persons.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </NativeSelect>
          </Field>
          <Field label="Latitude">
            <Input inputMode="decimal" value={form.latitude} onChange={set('latitude')} placeholder="12.93450" />
          </Field>
          <Field label="Longitude">
            <Input inputMode="decimal" value={form.longitude} onChange={set('longitude')} placeholder="77.62440" />
          </Field>
          <Field label="Radius (m)">
            <Input type="number" min={10} value={form.radius_m} onChange={set('radius_m')} />
          </Field>
          <Field label="Wi-Fi SSIDs" hint="Comma-separated">
            <Input value={form.wifi_ssids} onChange={set('wifi_ssids')} />
          </Field>
          <Field label="Keywords" hint="Words in statements that refer to this place" className="sm:col-span-2">
            <Input value={form.keywords} onChange={set('keywords')} />
          </Field>
          <div className="sm:col-span-2">
            <DialogFooter>
              <Button type="submit" disabled={busy}>
                {busy && <Spinner />} Add location
              </Button>
            </DialogFooter>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  )
}

export function CaseOverviewTab() {
  const { caseData: c, reloadCase } = useCase()
  const canEdit = atLeast(c, 'editor')
  const [cctvPerson, setCctvPerson] = useState<Person | null>(null)
  const removePerson = async (p: Person) => {
    if (!window.confirm(`Remove ${p.name} from this case?`)) return
    try {
      await api.delete(`/persons/${p.id}`)
      toast.success('Person removed')
      void reloadCase()
    } catch (e) {
      toast.error(errorMessage(e))
    }
  }
  const removeLocation = async (id: string) => {
    if (!window.confirm('Remove this reference location?')) return
    try {
      await api.delete(`/locations/${id}`)
      void reloadCase()
    } catch (e) {
      toast.error(errorMessage(e))
    }
  }

  return (
    <div className="space-y-6">
      <CaseStatusCard c={c} onChanged={reloadCase} />
      <WorkflowSteps c={c} />
      <div className="grid gap-6 xl:grid-cols-[1fr_1.4fr]">
        <Card>
          <CardHeader title="Case metadata" action={canEdit && <EditCaseDialog c={c} onSaved={reloadCase} />} />
          <div className="space-y-4 p-4">
            <p className="text-[13.5px] leading-relaxed text-ink-2">{c.description || 'No description.'}</p>
            <KeyValue
              items={[
                ['Case ID', <span key="id"><span className="font-mono">{c.case_number}</span>{atLeast(c, 'owner') && canEdit && !c.is_synthetic && <ChangeCaseIdDialog c={c} onSaved={reloadCase} />}</span>],
                ['Category', c.category],
                ['Incident date', formatDate(c.incident_date)],
                ['Location', c.location ?? '—'],
                ['Timezone', c.timezone],
                ['Created', `${formatDateTime(c.created_at, c.timezone)} by ${c.created_by_name ?? '—'}`],
                ['Last updated', formatDateTime(c.updated_at, c.timezone)],
              ]}
            />
          </div>
        </Card>

        <div className="space-y-6">
          <Card>
            <CardHeader
              title="People and identifiers"
              description="Investigator-entered associations used to link records."
              action={canEdit && <PersonDialog caseId={c.id} onSaved={reloadCase} trigger={<Button size="sm" variant="secondary"><Plus /> Add person</Button>} />}
            />
            <ul className="divide-y divide-line">
              {c.persons.map((p) => (
                <li key={p.id} className="flex items-start gap-3 px-4 py-3">
                  <PersonAvatar personId={p.id} name={p.name} version={p.photo_updated_at} size="md" />
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <span className="text-sm font-semibold text-ink">{p.name}</span>
                      <Badge className={PERSON_ROLE[p.role]?.tone ?? PERSON_ROLE.other.tone}>{personRoleLabel(p.role)}</Badge>
                    </div>
                    <p className="mt-0.5 text-xs text-muted">
                      {p.phone_numbers.length ? `Phone: ${p.phone_numbers.join(', ')}` : 'No phone'} · {p.device_ids.length ? `Device: ${p.device_ids.join(', ')}` : 'No device'}
                    </p>
                    {p.notes && <p className="mt-1 text-xs text-ink-2">{p.notes}</p>}
                  </div>
                  <Button size="sm" variant="secondary" onClick={() => setCctvPerson(p)} title="Possible moments this person appears in the case's videos">
                    <ScanFace /> Find in CCTV
                  </Button>
                  {canEdit && (
                    <>
                      <PersonDialog caseId={c.id} person={p} onSaved={reloadCase} trigger={<Button size="icon-sm" variant="ghost" aria-label={`Edit ${p.name}`}><Pencil /></Button>} />
                      <Button size="icon-sm" variant="ghost" aria-label={`Remove ${p.name}`} onClick={() => void removePerson(p)}>
                        <Trash2 />
                      </Button>
                    </>
                  )}
                </li>
              ))}
              {c.persons.length === 0 && <li className="px-4 py-6 text-center text-[13px] text-muted">No persons added yet.</li>}
            </ul>
            {cctvPerson && <FindInCctv person={cctvPerson} tz={c.timezone} canReview={atLeast(c, 'analyst')} onClose={() => setCctvPerson(null)} />}
          </Card>

          <Card>
            <CardHeader title="Reference locations" description="Named places used for location matching." action={canEdit && <LocationDialog c={c} onSaved={reloadCase} />} />
            <ul className="divide-y divide-line">
              {c.locations.map((l) => (
                <li key={l.id} className="flex items-start gap-3 px-4 py-3">
                  <div className="mt-0.5 rounded-full bg-subtle p-1.5 text-muted">
                    <MapPin className="size-4" />
                  </div>
                  <div className="min-w-0 flex-1">
                    <p className="text-sm font-semibold text-ink">{l.name}</p>
                    <p className="mt-0.5 text-xs tabular text-muted">
                      {l.latitude !== null ? `${l.latitude.toFixed(5)}, ${l.longitude?.toFixed(5)}` : 'No coordinates'} · radius {l.radius_m} m
                      {l.associated_person_id && ` · ${c.persons.find((p) => p.id === l.associated_person_id)?.name ?? ''}`}
                      {l.wifi_ssids.length > 0 && ` · Wi-Fi: ${l.wifi_ssids.join(', ')}`}
                    </p>
                  </div>
                  {canEdit && (
                    <Button size="icon-sm" variant="ghost" aria-label={`Remove ${l.name}`} onClick={() => void removeLocation(l.id)}>
                      <Trash2 />
                    </Button>
                  )}
                </li>
              ))}
              {c.locations.length === 0 && <li className="px-4 py-6 text-center text-[13px] text-muted">No reference locations yet.</li>}
            </ul>
          </Card>
        </div>
      </div>
      <CaseRecordsCard c={c} onChanged={reloadCase} />
    </div>
  )
}
