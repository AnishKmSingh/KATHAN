import {
  AlertTriangle,
  Check,
  CircleHelp,
  Crosshair,
  ImagePlus,
  Info,
  Loader2,
  Pencil,
  Play,
  Plus,
  RectangleHorizontal,
  Search,
  ShieldCheck,
  Trash2,
  X,
} from 'lucide-react'
import { type FormEvent, useEffect, useMemo, useRef, useState } from 'react'
import { useSearchParams } from 'react-router'
import { toast } from 'sonner'
import { EmptyState, ErrorState, LoadingBlock, Spinner } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogFooter } from '@/components/ui/dialog'
import { Badge, Card, Field, Input, NativeSelect, Textarea } from '@/components/ui/primitives'
import { useAction, useApi } from '@/hooks/useApi'
import { atLeast } from '@/lib/access'
import { api, errorMessage } from '@/lib/api'
import { formatDateTime } from '@/lib/format'
import { cn } from '@/lib/utils'
import {
  clock,
  LABEL_NAME,
  MATCH_LABEL_TONE,
  normalisePlate,
  PLATE_MATCH,
  plateDisplay,
  reviewRank,
  SIMILARITY_BAND,
  TARGET_KINDS,
  TARGET_REVIEW,
  VEHICLE_COLOURS,
} from '@/lib/videoIntel'
import type {
  CaseSummary,
  PlateSearchResults,
  TargetKind,
  TargetMatch,
  TargetResults,
  TargetReview,
  TargetReviewStatus,
  VideoAppearance,
  VideoItem,
  VideoJob,
  VideoTarget,
} from '@/types/api'
import { FootagePlayer } from './Player'
import { AppearanceImage, PlateInfo } from './parts'
import { PlateEvidencePanel } from './PlateEvidence'
import { useAuthImage } from './useAuthImage'

const MAX_PHOTO_MB = 5

/* ---------------------------------------------------------------------------------------------
 * Target search: the investigator says what they are looking for; KATHAN lists possible
 * appearances in the analysed footage. Registration and appearance are compared separately and
 * shown separately. Nothing is a match until an investigator confirms it.
 * ------------------------------------------------------------------------------------------- */

export function TargetSearch({ caseData, videos }: { caseData: CaseSummary; videos: VideoItem[] }) {
  const canEdit = atLeast(caseData, 'analyst')
  const [params, setParams] = useSearchParams()
  const targets = useApi(() => api.get<VideoTarget[]>(`/video/cases/${caseData.id}/targets`).then((r) => r.data), [caseData.id])
  const [creating, setCreating] = useState(false)
  const pending = !!targets.data?.some((t) => t.reference_status === 'pending')
  useEffect(() => {
    if (!pending) return
    const t = setInterval(targets.reload, 2000)
    return () => clearInterval(t)
  }, [pending, targets.reload])

  const selectedId = params.get('target') ?? 'plates'
  const select = (id: string) =>
    setParams((p) => {
      p.set('target', id)
      return p
    })
  const selected = targets.data?.find((t) => t.id === selectedId) ?? null

  return (
    <div className="grid items-start gap-5 lg:grid-cols-[21rem_minmax(0,1fr)]">
      <Card className="overflow-hidden lg:sticky lg:top-4">
        <div className="flex items-center justify-between gap-2 border-b border-line px-4 py-3">
          <div>
            <h2 className="text-sm font-semibold text-ink">What are you looking for?</h2>
            <p className="text-xs text-muted">Targets of {caseData.case_number}</p>
          </div>
          {canEdit && (
            <Button size="sm" onClick={() => setCreating(true)}>
              <Plus /> New target
            </Button>
          )}
        </div>
        <ul className="divide-y divide-line">
          <li>
            <SideItem active={selectedId === 'plates'} onClick={() => select('plates')} icon={RectangleHorizontal} title="Search a registration number" sub="Across the plates read in this case's videos" />
          </li>
          {targets.error && <li className="p-4"><ErrorState message={targets.error} onRetry={targets.reload} /></li>}
          {targets.loading && !targets.data && <li className="p-4"><LoadingBlock rows={2} /></li>}
          {targets.data?.map((t) => (
            <li key={t.id}>
              <SideItem
                active={selectedId === t.id}
                onClick={() => select(t.id)}
                icon={Crosshair}
                title={t.title}
                sub={[t.registration_display, t.colour, t.make_model].filter(Boolean).join(' · ') || 'Reference photograph'}
                badge={
                  t.reference_status === 'pending' ? (
                    <Badge className="bg-info-soft text-info"><Loader2 className="animate-spin" /> Photo</Badge>
                  ) : t.confirmed ? (
                    <Badge className="bg-ok-soft text-ok">{t.confirmed} confirmed</Badge>
                  ) : null
                }
              />
            </li>
          ))}
          {targets.data?.length === 0 && (
            <li className="px-4 py-5 text-[13px] text-muted">
              No targets yet. {canEdit ? 'Choose New target to describe a vehicle with a photograph, its registration number, or both.' : 'An analyst can add one.'}
            </li>
          )}
        </ul>
      </Card>
      <div className="min-w-0">
        {selectedId === 'plates' ? (
          <Card className="p-5">
            <h2 className="text-base font-semibold text-ink">Search a registration number</h2>
            <p className="mb-4 mt-1 text-[13px] text-muted">
              Compares the number with every plate read in this case&apos;s analysed videos. Exact, close and partial readings are listed separately.
              To keep looking for one vehicle, with its photograph too, create a target.
            </p>
            <PlateSearch caseId={caseData.id} videos={videos} tz={caseData.timezone} canEdit={canEdit} />
          </Card>
        ) : selected ? (
          <TargetPanel
            key={selected.id}
            target={selected}
            videos={videos}
            caseData={caseData}
            canEdit={canEdit}
            onChanged={targets.reload}
            onDeleted={() => {
              select('plates')
              void targets.reload()
            }}
          />
        ) : (
          targets.data && <Card className="p-10 text-center text-sm text-muted">This target no longer exists.</Card>
        )}
      </div>
      {creating && (
        <TargetForm
          caseId={caseData.id}
          onClose={() => setCreating(false)}
          onSaved={(t) => {
            setCreating(false)
            void targets.reload()
            select(t.id)
          }}
        />
      )}
    </div>
  )
}

function SideItem({ active, onClick, icon: Icon, title, sub, badge }: { active: boolean; onClick: () => void; icon: typeof Crosshair; title: string; sub: string; badge?: React.ReactNode }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn('flex w-full gap-3 px-4 py-3 text-left transition-colors hover:bg-canvas', active && 'bg-brand-soft/60 shadow-[inset_3px_0_0] shadow-brand hover:bg-brand-soft/60')}
    >
      <span className={cn('mt-0.5 flex size-9 shrink-0 items-center justify-center rounded-md', active ? 'bg-brand text-white' : 'bg-subtle text-muted')}>
        <Icon className="size-4" />
      </span>
      <span className="min-w-0 flex-1">
        <span className="flex items-start justify-between gap-2">
          <span className="truncate text-[13px] font-semibold text-ink">{title}</span>
          {badge}
        </span>
        <span className="mt-0.5 block truncate text-xs text-muted">{sub}</span>
      </span>
    </button>
  )
}

/* ---- creating and editing a target ---------------------------------------------------------- */

function TargetForm({ caseId, target, onClose, onSaved }: { caseId: string; target?: VideoTarget; onClose: () => void; onSaved: (t: VideoTarget) => void }) {
  const [kind, setKind] = useState<TargetKind>(target?.kind ?? 'vehicle')
  const [form, setForm] = useState({
    title: target?.title ?? '',
    registration: target?.registration ?? '',
    colour: target?.colour ?? '',
    make_model: target?.make_model ?? '',
    notes: target?.notes ?? '',
  })
  const [photo, setPhoto] = useState<{ file: File; preview: string } | null>(null)
  const [permission, setPermission] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const fileInput = useRef<HTMLInputElement>(null)
  const { busy, run } = useAction()
  useEffect(() => () => {
    if (photo) URL.revokeObjectURL(photo.preview)
  }, [photo])

  const choose = (file: File | undefined) => {
    if (!file) return
    if (!/\.(jpe?g|png|webp)$/i.test(file.name)) return setProblem('Use a JPG, PNG or WEBP photograph.')
    if (file.size > MAX_PHOTO_MB * 1024 * 1024) return setProblem(`The photograph is larger than ${MAX_PHOTO_MB} MB.`)
    setProblem(null)
    setPhoto({ file, preview: URL.createObjectURL(file) })
  }
  const reg = normalisePlate(form.registration)
  const kindInfo = TARGET_KINDS.find((k) => k.id === kind)!

  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (photo && !permission) return setProblem('Confirm that you are authorised to use this photograph.')
    void run(async () => {
      try {
        let saved: VideoTarget
        if (target) {
          saved = (await api.patch<VideoTarget>(`/video/targets/${target.id}`, form)).data
          if (photo) {
            const data = new FormData()
            data.append('photo', photo.file)
            data.append('permission_confirmed', String(permission))
            saved = (await api.post<VideoTarget>(`/video/targets/${target.id}/photo`, data)).data
          }
        } else {
          const data = new FormData()
          data.append('kind', kind)
          for (const [k, v] of Object.entries(form)) data.append(k, v)
          if (photo) {
            data.append('photo', photo.file)
            data.append('permission_confirmed', String(permission))
          }
          saved = (await api.post<VideoTarget>(`/video/cases/${caseId}/targets`, data)).data
        }
        toast.success(target ? 'Target updated' : 'Target created')
        onSaved(saved)
      } catch (err) {
        setProblem(errorMessage(err))
      }
    })
  }
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [k]: e.target.value }))

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent
        wide
        title={target ? `Edit ${target.title}` : 'New target'}
        description="Describe what to look for. KATHAN lists possible appearances in the analysed footage; you decide which, if any, are the target."
      >
        <form onSubmit={submit} className="space-y-4">
          {!target && (
            <div>
              <p className="mb-1.5 text-[13px] font-medium text-ink-2">Looking for a</p>
              <div className="flex flex-wrap gap-2">
                {TARGET_KINDS.map((k) => (
                  <button
                    key={k.id}
                    type="button"
                    disabled={!k.available}
                    onClick={() => setKind(k.id)}
                    title={k.note}
                    className={cn(
                      'inline-flex h-9 items-center gap-1.5 rounded-full border px-3.5 text-[13px] font-medium',
                      kind === k.id ? 'border-brand bg-brand text-white' : 'border-line bg-surface text-ink-2 hover:border-brand/40',
                      !k.available && 'cursor-not-allowed text-faint hover:border-line',
                    )}
                  >
                    <k.icon className="size-4" /> {k.label}
                    {!k.available && <span className="rounded bg-subtle px-1 text-[10px] uppercase">Next stage</span>}
                  </button>
                ))}
              </div>
              {!kindInfo.available && <p className="mt-1.5 text-xs text-muted">{kindInfo.note}</p>}
            </div>
          )}
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Name" hint="For the investigation team, e.g. 'Stolen white Swift'.">
              <Input value={form.title} onChange={set('title')} required maxLength={200} />
            </Field>
            <Field label="Registration number (if known)" hint="Spaces do not matter. Use ? for a character you do not know.">
              <Input value={form.registration} onChange={set('registration')} placeholder="e.g. DL 8C AF 1234" className="font-mono uppercase" maxLength={24} />
              {reg.length >= 4 && <span className="mt-1 block text-xs text-muted">Searched as <span className="font-mono font-semibold text-ink">{plateDisplay(reg)}</span></span>}
            </Field>
            <Field label="Colour (if known)" hint="Compared with each vehicle's apparent colour, shown as a hint only.">
              <NativeSelect value={form.colour} onChange={set('colour')}>
                <option value="">Not known</option>
                {VEHICLE_COLOURS.map((c) => <option key={c} value={c}>{c}</option>)}
              </NativeSelect>
            </Field>
            <Field label="Make and model (if known)" hint="For the team. The system does not recognise makes or models.">
              <Input value={form.make_model} onChange={set('make_model')} placeholder="e.g. Maruti Swift" maxLength={120} />
            </Field>
          </div>
          <Field label="Notes">
            <Textarea value={form.notes} onChange={set('notes')} rows={2} placeholder="e.g. dent on the rear left door, roof carrier" />
          </Field>

          <div className="flex items-start gap-4 rounded-lg border border-line bg-canvas p-3">
            <TargetThumb target={target} preview={photo?.preview} className="size-24 shrink-0 rounded-md" />
            <div className="min-w-0 flex-1 space-y-2">
              <div>
                <p className="text-[13px] font-medium text-ink-2">Reference photograph {target?.has_reference ? '' : <span className="font-normal text-muted">(recommended)</span>}</p>
                <p className="text-xs text-muted">
                  A clear photograph of the vehicle: from the complaint, a registration document, another camera. JPG, PNG or WEBP up to {MAX_PHOTO_MB} MB.
                  Location and camera details are removed. It is analysed on this computer only, and deleted with the target.
                </p>
              </div>
              <input ref={fileInput} type="file" accept="image/jpeg,image/png,image/webp,.jpg,.jpeg,.png,.webp" className="sr-only" onChange={(e) => choose(e.target.files?.[0])} />
              <div className="flex flex-wrap gap-2">
                <Button type="button" size="sm" variant="secondary" onClick={() => fileInput.current?.click()}>
                  <ImagePlus /> {photo || target?.has_reference ? 'Replace photograph' : 'Choose photograph'}
                </Button>
                {photo && (
                  <Button type="button" size="sm" variant="ghost" onClick={() => setPhoto(null)}>
                    <X /> Remove
                  </Button>
                )}
              </div>
              {photo && (
                <label className="flex items-start gap-2 text-[13px] text-ink-2">
                  <input type="checkbox" className="mt-0.5 size-4 accent-brand" checked={permission} onChange={(e) => setPermission(e.target.checked)} />
                  I am authorised to use this photograph for this investigation.
                </label>
              )}
            </div>
          </div>
          {problem && <p className="rounded-md bg-danger-soft px-3 py-2 text-[13px] text-danger">{problem}</p>}
          <DialogFooter>
            <Button type="button" variant="ghost" onClick={onClose}>Cancel</Button>
            <Button type="submit" disabled={busy || !kindInfo.available}>
              {busy && <Spinner />} {target ? 'Save' : 'Create target'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

function TargetThumb({ target, preview, kind = 'reference', className }: { target?: VideoTarget; preview?: string; kind?: 'reference' | 'object'; className?: string }) {
  const has = kind === 'object' ? target?.has_reference_object : target?.has_reference
  const version = target?.reference_sha256 ?? ''
  const src = useAuthImage(!preview && target && has ? `/video/targets/${target.id}/image?kind=${kind}&v=${version.slice(0, 8)}` : null)
  const shown = preview ?? src
  if (shown === undefined) return <div className={cn('animate-pulse bg-subtle', className)} />
  if (!shown)
    return (
      <div className={cn('flex items-center justify-center border border-dashed border-line-strong bg-surface text-faint', className)}>
        <ImagePlus className="size-6" />
      </div>
    )
  return <img src={shown} alt={kind === 'object' ? 'The part of the photograph used for matching' : 'Reference photograph'} className={cn('bg-ink object-contain', className)} />
}

/* ---- one target ----------------------------------------------------------------------------- */

function TargetPanel({
  target, videos, caseData, canEdit, onChanged, onDeleted,
}: { target: VideoTarget; videos: VideoItem[]; caseData: CaseSummary; canEdit: boolean; onChanged: () => void; onDeleted: () => void }) {
  const analysed = videos.filter((v) => v.analysis)
  const [chosen, setChosen] = useState<string[]>(() => analysed.map((v) => v.id))
  const [results, setResults] = useState<TargetResults | null>(null)
  const [editing, setEditing] = useState(false)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const { busy, run } = useAction()
  const deleting = useAction()

  const search = () =>
    run(async () => {
      try {
        setResults((await api.post<TargetResults>(`/video/targets/${target.id}/search`, { video_ids: chosen })).data)
      } catch (e) {
        toast.error(errorMessage(e))
      }
    })
  const useReadPlate = () =>
    run(async () => {
      try {
        await api.patch(`/video/targets/${target.id}`, { registration: target.reference_plate })
        onChanged()
      } catch (e) {
        toast.error(errorMessage(e))
      }
    })
  const remove = () =>
    deleting.run(async () => {
      try {
        await api.delete(`/video/targets/${target.id}`)
        toast.success('Target and reference photograph deleted')
        onDeleted()
      } catch (e) {
        toast.error(errorMessage(e))
      }
    })
  const onReviewed = (appearanceId: string, review: TargetReview | null) =>
    setResults((r) => {
      if (!r) return r
      const fix = (list: TargetMatch[]) => list.map((m) => (m.appearance.id === appearanceId ? { ...m, review } : m))
      const all = [...r.registration_matches, ...r.visual_matches, ...r.confirmed]
      const match = all.find((m) => m.appearance.id === appearanceId)
      let confirmed = fix(r.confirmed).filter((m) => m.review?.status === 'confirmed')
      if (review?.status === 'confirmed' && match && !confirmed.some((m) => m.appearance.id === appearanceId))
        confirmed = [...confirmed, { ...match, review }].sort((a, b) => a.video.evidence_code.localeCompare(b.video.evidence_code) || a.appearance.start_seconds - b.appearance.start_seconds)
      return { ...r, registration_matches: fix(r.registration_matches), visual_matches: fix(r.visual_matches), confirmed }
    })
  const pending = target.reference_status === 'pending'

  return (
    <div className="space-y-5">
      <Card className="p-5">
        <div className="flex flex-wrap items-start gap-5">
          <div className="flex gap-3">
            <figure>
              <TargetThumb target={target} className="h-28 w-36 rounded-md" />
              <figcaption className="mt-1 text-center text-[11px] text-muted">Reference photograph</figcaption>
            </figure>
            {target.has_reference_object && (
              <figure>
                <TargetThumb target={target} kind="object" className="h-28 w-36 rounded-md" />
                <figcaption className="mt-1 text-center text-[11px] text-muted">Part used for matching</figcaption>
              </figure>
            )}
          </div>
          <div className="min-w-0 flex-1 space-y-2">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div>
                <h2 className="text-lg font-semibold text-ink">{target.title}</h2>
                <p className="text-xs text-muted">
                  {LABEL_NAME[target.kind] ?? 'Vehicle'} target · created {formatDateTime(target.created_at, caseData.timezone)}
                  {target.created_by_name && ` by ${target.created_by_name}`}
                </p>
              </div>
              {canEdit && (
                <div className="flex gap-1.5">
                  <Button size="sm" variant="ghost" onClick={() => setEditing(true)}><Pencil /> Edit</Button>
                  <Button size="sm" variant="ghost" onClick={() => setConfirmDelete(true)}><Trash2 /> Delete</Button>
                </div>
              )}
            </div>
            <dl className="grid gap-x-6 gap-y-1.5 text-[13px] sm:grid-cols-2">
              <Detail label="Registration">
                {target.registration ? <span className="font-mono font-semibold tracking-wide">{target.registration_display}</span> : <span className="text-muted">Not known</span>}
              </Detail>
              <Detail label="Colour">{target.colour ?? (target.reference_colour ? <span className="text-muted">{target.reference_colour} (from the photo)</span> : <span className="text-muted">Not known</span>)}</Detail>
              <Detail label="Make and model">{target.make_model ?? <span className="text-muted">Not known</span>}</Detail>
              <Detail label="Confirmed appearances">{target.confirmed}{target.rejected ? ` · ${target.rejected} rejected` : ''}</Detail>
            </dl>
            {target.notes && <p className="text-[13px] text-ink-2">{target.notes}</p>}
            <ReferenceState target={target} canEdit={canEdit} onUsePlate={useReadPlate} busy={busy} />
          </div>
        </div>
      </Card>

      <Card className="p-5">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h3 className="text-sm font-semibold text-ink">Search the footage</h3>
            <p className="text-xs text-muted">Every vehicle found by the analysis of the chosen videos is compared with this target.</p>
          </div>
          <Button onClick={search} disabled={busy || pending || chosen.length === 0}>
            {busy ? <Spinner /> : <Search />} {results ? 'Search again' : 'Search footage'}
          </Button>
        </div>
        {videos.length === 0 ? (
          <p className="mt-3 text-[13px] text-muted">Upload and analyse CCTV videos first.</p>
        ) : (
          <ul className="mt-3 grid gap-2 sm:grid-cols-2">
            {videos.map((v) => {
              const recognition = !!v.analysis?.settings.recognition
              return (
                <li key={v.id}>
                  <label className={cn('flex cursor-pointer items-start gap-2.5 rounded-md border border-line px-3 py-2 text-[13px]', !v.analysis && 'cursor-not-allowed opacity-60')}>
                    <input
                      type="checkbox"
                      className="mt-0.5 size-4 accent-brand"
                      disabled={!v.analysis}
                      checked={chosen.includes(v.id)}
                      onChange={(e) => setChosen((c) => (e.target.checked ? [...c, v.id] : c.filter((x) => x !== v.id)))}
                    />
                    <span className="min-w-0">
                      <span className="block truncate font-medium text-ink">{v.title}</span>
                      <span className="block truncate text-xs text-muted">
                        <span className="font-mono">{v.label}</span>
                        {v.camera_id && ` · Camera ${v.camera_id}`} ·{' '}
                        {!v.analysis ? 'not analysed yet' : recognition ? (
                          <span className="text-ok">plates and appearance ready</span>
                        ) : (
                          <span className="text-warn">analysed before plate reading; analyse again</span>
                        )}
                      </span>
                    </span>
                  </label>
                </li>
              )
            })}
          </ul>
        )}
      </Card>

      {busy && !results && <LoadingBlock rows={3} />}
      {results && <TargetResultsView results={results} videos={videos} tz={caseData.timezone} canEdit={canEdit} onReviewed={onReviewed} />}

      {editing && (
        <TargetForm caseId={caseData.id} target={target} onClose={() => setEditing(false)} onSaved={() => { setEditing(false); setResults(null); onChanged() }} />
      )}
      {confirmDelete && (
        <Dialog open onOpenChange={(o) => !o && setConfirmDelete(false)}>
          <DialogContent title={`Delete ${target.title}?`} description="The target, its reference photograph and the review decisions made for it are deleted. The audit log keeps a record that they existed.">
            <DialogFooter>
              <Button variant="ghost" onClick={() => setConfirmDelete(false)}>Cancel</Button>
              <Button variant="danger" onClick={remove} disabled={deleting.busy}>{deleting.busy && <Spinner />} Delete target</Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      )}
    </div>
  )
}

function Detail({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex gap-2">
      <dt className="w-40 shrink-0 text-muted">{label}</dt>
      <dd className="min-w-0 text-ink">{children}</dd>
    </div>
  )
}

function ReferenceState({ target, canEdit, onUsePlate, busy }: { target: VideoTarget; canEdit: boolean; onUsePlate: () => void; busy: boolean }) {
  if (target.reference_status === 'none') return null
  if (target.reference_status === 'pending')
    return (
      <p className="flex items-center gap-2 rounded-md bg-info-soft px-3 py-2 text-[13px] text-info">
        <Loader2 className="size-4 animate-spin" /> The video worker is analysing the reference photograph (finding the vehicle, its fingerprint and any plate)…
      </p>
    )
  if (target.reference_status === 'failed')
    return <p className="rounded-md bg-danger-soft px-3 py-2 text-[13px] text-danger">The reference photograph could not be analysed: {target.reference_error}</p>
  const plateDiffers = target.reference_plate && target.reference_plate !== target.registration
  return (
    <div className="space-y-1.5 rounded-md bg-canvas px-3 py-2 text-[13px] text-ink-2">
      <p className="flex items-center gap-1.5">
        <ShieldCheck className="size-4 text-ok" />
        {target.reference_label
          ? `A ${(LABEL_NAME[target.reference_label] ?? target.reference_label).toLowerCase()} was found in the photograph and is used for appearance matching.`
          : 'No vehicle was recognised in the photograph, so the whole photograph is used for appearance matching.'}
      </p>
      {plateDiffers && (
        <p className="flex flex-wrap items-center gap-2">
          The plate in the photograph reads <span className="font-mono font-semibold text-ink">{plateDisplay(target.reference_plate)}</span>
          {target.registration ? ', which differs from the registration entered.' : '.'}
          {canEdit && (
            <Button size="xs" variant="secondary" onClick={onUsePlate} disabled={busy}>
              Use as the registration
            </Button>
          )}
          <span className="text-xs text-muted">Check it against the photograph first: plate reading can be wrong.</span>
        </p>
      )}
    </div>
  )
}

/* ---- results -------------------------------------------------------------------------------- */

function TargetResultsView({
  results, videos, tz, canEdit, onReviewed,
}: { results: TargetResults; videos: VideoItem[]; tz: string; canEdit: boolean; onReviewed: (appearanceId: string, r: TargetReview | null) => void }) {
  const [open, setOpen] = useState<TargetMatch | null>(null)
  const t = results.target
  const reg = useMemo(() => [...results.registration_matches].sort((a, b) => reviewRank(a) - reviewRank(b)), [results.registration_matches])
  const searched = results.videos.filter((v) => v.analysed)
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[13px] text-ink-2">
        <span>
          Compared with <span className="font-semibold text-ink">{results.vehicles_compared}</span> vehicle appearance{results.vehicles_compared === 1 ? '' : 's'} in {searched.length} video{searched.length === 1 ? '' : 's'}.
        </span>
        <span className="text-xs text-muted">Possible matches only. Open the footage and decide for each one.</span>
      </div>
      {results.notes.length > 0 && (
        <div className="space-y-1.5 rounded-lg border border-warn/30 bg-warn-soft px-4 py-3 text-[13px] text-warn">
          {results.notes.map((n) => (
            <p key={n} className="flex gap-2"><AlertTriangle className="mt-0.5 size-4 shrink-0" /> {n}</p>
          ))}
        </div>
      )}

      {results.confirmed.length > 0 && (
        <Card className="p-5">
          <h3 className="text-sm font-semibold text-ink">Confirmed appearances of {t.title}</h3>
          <p className="mb-3 text-xs text-muted">Confirmed by an investigator, in video and time order.</p>
          <ol className="divide-y divide-line">
            {results.confirmed.map((m) => (
              <li key={m.appearance.id} className="flex flex-wrap items-center gap-3 py-2 text-[13px]">
                <AppearanceImage appearance={m.appearance} className="h-12 w-16 shrink-0 rounded" />
                <span className="font-mono text-xs text-ink-2">{m.video.label}</span>
                <span className="min-w-0 flex-1 truncate text-ink">
                  {m.video.title}{m.video.camera_id && ` · Camera ${m.video.camera_id}`} · {clock(m.appearance.start_seconds)} – {clock(m.appearance.end_seconds)}
                  {m.appearance.recorded_start && <span className="text-muted"> · {formatDateTime(m.appearance.recorded_start, tz, { seconds: true })}</span>}
                </span>
                <Button size="xs" variant="secondary" onClick={() => setOpen(m)}><Play /> View footage</Button>
              </li>
            ))}
          </ol>
        </Card>
      )}

      {results.registration_searched && (
        <Card className="p-5">
          <h3 className="text-sm font-semibold text-ink">
            Registration matches for <span className="font-mono">{plateDisplay(results.registration_searched)}</span> <span className="font-normal text-muted">({reg.length})</span>
          </h3>
          <p className="mb-4 text-xs text-muted">From the number plates read in the footage. An exact match needs every character to agree on a clearly read plate; close and partial readings must be checked against the plate image.</p>
          {reg.length === 0 ? (
            <p className="text-[13px] text-muted">No plate read in the searched videos matches this registration, even approximately.</p>
          ) : (
            <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
              {reg.map((m) => <MatchCard key={m.appearance.id} m={m} targetId={t.id} mode="plate" tz={tz} canEdit={canEdit} onOpen={() => setOpen(m)} onReviewed={onReviewed} />)}
            </div>
          )}
        </Card>
      )}

      {t.reference_status === 'ready' && (
        <Card className="p-5">
          <h3 className="text-sm font-semibold text-ink">Similar-looking vehicles <span className="font-normal text-muted">(top {results.visual_matches.length})</span></h3>
          <p className="mb-4 text-xs text-muted">
            Ranked by how alike each vehicle looks to the reference photograph (DINOv2 appearance fingerprints, compared on this computer). Vehicles of the
            same model and colour look alike, so a high similarity is a lead to check, not an identification: in tests on real car-park CCTV, the same vehicle was usually
            within the top 10, but most pairs with high similarity were different vehicles. One vehicle can appear several times when it
            left the view or was hidden.
          </p>
          {results.visual_matches.length === 0 ? (
            <p className="text-[13px] text-muted">No vehicle fingerprints in the searched videos. Analyse them again to include appearance search.</p>
          ) : (
            <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
              {results.visual_matches.map((m) => <MatchCard key={m.appearance.id} m={m} targetId={t.id} mode="visual" tz={tz} canEdit={canEdit} onOpen={() => setOpen(m)} onReviewed={onReviewed} />)}
            </div>
          )}
        </Card>
      )}
      <MatchPlayer open={open} videos={videos} tz={tz} canEdit={canEdit} onClose={() => setOpen(null)} />
    </div>
  )
}

function MatchPlayer({ open, videos, tz, canEdit, onClose }: { open: TargetMatch | null; videos: VideoItem[]; tz: string; canEdit: boolean; onClose: () => void }) {
  const video = open ? videos.find((v) => v.id === open.video.id) : undefined
  if (!open || !video?.analysis) return null
  return <OpenMatch key={open.appearance.id} appearance={open.appearance} video={video} job={video.analysis} tz={tz} canEdit={canEdit} onClose={onClose} />
}

function OpenMatch({ appearance, video, job, tz, canEdit, onClose }: { appearance: VideoAppearance; video: VideoItem; job: VideoJob; tz: string; canEdit: boolean; onClose: () => void }) {
  const [current, setCurrent] = useState(appearance)
  return <FootagePlayer appearance={current} video={video} job={job} tz={tz} canEdit={canEdit} onClose={onClose} onChanged={setCurrent} />
}

function MatchCard({
  m, targetId, mode, tz, canEdit, onOpen, onReviewed,
}: {
  m: TargetMatch
  targetId: string | null
  mode: 'plate' | 'visual'
  tz: string
  canEdit: boolean
  onOpen: () => void
  onReviewed?: (appearanceId: string, r: TargetReview | null) => void
}) {
  const a = m.appearance
  const span = a.end_seconds > a.start_seconds ? `${clock(a.start_seconds)} – ${clock(a.end_seconds)}` : clock(a.start_seconds)
  const [note, setNote] = useState('')
  const { busy, run } = useAction()
  const decide = (status: TargetReviewStatus | 'unreviewed') =>
    run(async () => {
      try {
        const r = await api.post<TargetReview | null>(`/video/targets/${targetId}/reviews`, { appearance_id: a.id, status, note })
        onReviewed?.(a.id, r.data)
        setNote('')
      } catch (e) {
        toast.error(errorMessage(e))
      }
    })
  const plate = m.plate_match ? PLATE_MATCH[m.plate_match] : null
  const band = m.similarity_band ? SIMILARITY_BAND[m.similarity_band] : null
  return (
    <article className={cn('flex flex-col overflow-hidden rounded-lg border bg-surface shadow-card', m.review?.status === 'confirmed' ? 'border-ok/50' : m.review?.status === 'rejected' ? 'border-line opacity-70' : 'border-line')}>
      <button type="button" onClick={onOpen} className="relative block aspect-[4/3] w-full overflow-hidden bg-ink" aria-label={`View footage of appearance ${a.number} in ${m.video.label}`}>
        <AppearanceImage appearance={a} className="size-full" />
        {a.has_plate_crop && mode === 'plate' && <AppearanceImage appearance={a} kind="plate" className="absolute bottom-2 left-2 h-10 w-28 rounded border border-white/60" />}
        <span className="absolute left-2 top-2 rounded bg-ink/75 px-1.5 py-0.5 font-mono text-[11px] font-semibold text-white">{m.video.label} · #{a.number}</span>
        <span className="absolute bottom-2 right-2 flex items-center gap-1 rounded bg-ink/75 px-1.5 py-0.5 font-mono text-[11px] text-white"><Play className="size-3" /> {clock(a.start_seconds)}</span>
      </button>
      <div className="flex flex-1 flex-col gap-2 p-3">
        <div>
          <div className="text-[13px] font-semibold text-ink">{LABEL_NAME[a.label] ?? a.label} · {m.video.title}</div>
          <div className="font-mono text-xs text-ink-2 tabular">{span}{m.video.camera_id && <span className="font-sans text-muted"> · Camera {m.video.camera_id}</span>}</div>
          {a.recorded_start && <div className="text-xs text-muted">{formatDateTime(a.recorded_start, tz, { seconds: true })} (recorded time)</div>}
        </div>
        <div className="flex flex-wrap gap-1.5 text-[11.5px]">
          {m.match_label && (
            <Badge className={MATCH_LABEL_TONE[m.match_label] ?? 'bg-subtle text-ink-2'} title="A rule over the match and the plate evidence, not a probability. An investigator must confirm.">
              {m.match_label}
            </Badge>
          )}
          {plate && <Badge className={plate.tone} title={plate.hint}>{plate.label}</Badge>}
          {m.similarity != null && band && (
            <Badge className={band.tone} title="Cosine similarity of appearance fingerprints, from -1 to 1. Not a probability.">{band.label} · {m.similarity.toFixed(2)}</Badge>
          )}
          {m.colour_agrees === true && <Badge className="bg-subtle text-ink-2">Colour agrees ({a.colour})</Badge>}
          {m.colour_agrees === false && <Badge className="bg-subtle text-muted">Looks {a.colour}</Badge>}
          <Badge className="bg-subtle text-ink-2" title="Links detections within one analysis only. It is not an identity.">Track {a.track_id}</Badge>
        </div>
        {m.plate_detail && <p className="text-xs text-ink-2">{m.plate_detail}</p>}
        <PlateInfo a={a} compact={mode === 'plate'} />
        {mode === 'plate' && <PlateEvidencePanel a={a} />}
        {m.review && (
          <div className="rounded-md bg-canvas px-2.5 py-1.5 text-xs">
            <Badge className={TARGET_REVIEW[m.review.status].tone}>{TARGET_REVIEW[m.review.status].label}</Badge>
            <span className="ml-1.5 text-muted">{m.review.reviewed_by_name}, {formatDateTime(m.review.reviewed_at, tz)}</span>
            {m.review.note && <p className="mt-1 text-ink-2">{m.review.note}</p>}
          </div>
        )}
        <div className="mt-auto space-y-2 pt-1">
          <Button size="sm" className="w-full" onClick={onOpen}><Play /> View footage</Button>
          {canEdit && targetId && (
            <>
              <Input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Note for the decision (optional)" className="h-8 text-xs" maxLength={1000} />
              <div className="grid grid-cols-3 gap-1.5">
                <Button size="xs" variant={m.review?.status === 'confirmed' ? 'default' : 'secondary'} disabled={busy} onClick={() => decide('confirmed')} title="I checked the footage: this is the target">
                  <Check /> Target
                </Button>
                <Button size="xs" variant={m.review?.status === 'rejected' ? 'danger' : 'secondary'} disabled={busy} onClick={() => decide('rejected')} title="I checked the footage: this is not the target">
                  <X /> Not target
                </Button>
                <Button size="xs" variant="secondary" disabled={busy} onClick={() => decide(m.review?.status === 'needs_review' ? 'unreviewed' : 'needs_review')} title="Cannot tell from this footage">
                  <CircleHelp /> {m.review?.status === 'needs_review' ? 'Undo' : 'Unsure'}
                </Button>
              </div>
            </>
          )}
        </div>
      </div>
    </article>
  )
}

/* ---- registration search without a target ------------------------------------------------------ */

export function PlateSearch({ caseId, videos, onlyVideo, tz, canEdit }: { caseId: string; videos: VideoItem[]; onlyVideo?: string; tz: string; canEdit: boolean }) {
  const [text, setText] = useState('')
  const [results, setResults] = useState<PlateSearchResults | null>(null)
  const [open, setOpen] = useState<TargetMatch | null>(null)
  const { busy, run } = useAction()
  const reg = normalisePlate(text)
  const submit = (e: FormEvent) => {
    e.preventDefault()
    void run(async () => {
      try {
        setResults((await api.post<PlateSearchResults>(`/video/cases/${caseId}/plate-search`, { registration: text, video_ids: onlyVideo ? [onlyVideo] : null })).data)
      } catch (err) {
        toast.error(errorMessage(err))
      }
    })
  }
  const noRecognition = results?.videos.filter((v) => v.analysed && !v.recognition) ?? []
  return (
    <div>
      <form onSubmit={submit} className="flex flex-wrap items-end gap-2">
        <Field label="Registration number" hint="Spaces do not matter. Use ? for an unknown character." className="min-w-64 flex-1">
          <Input value={text} onChange={(e) => setText(e.target.value)} placeholder="e.g. KA 01 AB 1234" className="font-mono uppercase" maxLength={24} />
        </Field>
        <Button type="submit" disabled={busy || reg.length < 4}>{busy ? <Spinner /> : <Search />} Search plates</Button>
      </form>
      {results && (
        <div className="mt-4 space-y-3">
          <p className="text-[13px] text-ink-2">
            <span className="font-mono font-semibold text-ink">{plateDisplay(results.registration_searched)}</span> was compared with {results.plates_read} plate
            {results.plates_read === 1 ? '' : 's'} read on {results.vehicles_compared} vehicle appearance{results.vehicles_compared === 1 ? '' : 's'}.
            {!!results.insufficient_evidence && (
              <span className="text-muted">
                {' '}
                {results.insufficient_evidence} vehicle{results.insufficient_evidence === 1 ? '' : 's'} had insufficient visual evidence (no plate readable in any frame): they can
                neither be matched nor ruled out by plate.
              </span>
            )}
          </p>
          {noRecognition.length > 0 && (
            <p className="flex gap-2 rounded-md bg-warn-soft px-3 py-2 text-[13px] text-warn">
              <Info className="mt-0.5 size-4 shrink-0" /> {noRecognition.map((v) => v.label).join(', ')} {noRecognition.length === 1 ? 'was' : 'were'} analysed before plate reading was added. Analyse again to include {noRecognition.length === 1 ? 'it' : 'them'}.
            </p>
          )}
          {results.matches.length === 0 ? (
            <EmptyState icon={RectangleHorizontal} title="No matching plate">
              {results.plates_read === 0
                ? 'No plate could be read in the footage (too small, blurred, at an angle or at night). That does not mean the vehicle is absent: search by its photograph instead.'
                : 'None of the plates read matches, even approximately. Plates that could not be read are not included.'}
            </EmptyState>
          ) : (
            <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
              {results.matches.map((m) => <MatchCard key={m.appearance.id} m={m} targetId={null} mode="plate" tz={tz} canEdit={false} onOpen={() => setOpen(m)} />)}
            </div>
          )}
        </div>
      )}
      <MatchPlayer open={open} videos={videos} tz={tz} canEdit={canEdit} onClose={() => setOpen(null)} />
    </div>
  )
}
