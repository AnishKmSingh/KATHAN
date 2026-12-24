import { AlertTriangle, Pencil, Play, Plus, Shirt, Sparkles, Trash2, UserRound } from 'lucide-react'
import { useRef, useState } from 'react'
import { toast } from 'sonner'
import { ErrorState, LoadingBlock, Spinner } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogFooter } from '@/components/ui/dialog'
import { Badge, Card, CardHeader, Field, Input, NativeSelect, Textarea } from '@/components/ui/primitives'
import { useAuthImage } from '@/features/videoIntel/useAuthImage'
import { useAction, useApi } from '@/hooks/useApi'
import { api, errorMessage } from '@/lib/api'
import { CLOTHING_NOTICE, describe, ITEM_STATUS, itemsSeen, joinColours, splitByMatch, splitColours } from '@/lib/clothing'
import { formatDateTime } from '@/lib/format'
import { cn } from '@/lib/utils'
import { clock } from '@/lib/videoIntel'
import type {
  CaseDetail,
  ClothingDescription,
  ClothingMatches,
  ClothingOptions,
  ClothingPerson,
  ClothingSuggestion,
  ClothingSuggestions,
  StatementDetail,
} from '@/types/api'

function Notice() {
  return (
    <div className="flex items-start gap-2 rounded-md border border-warn/40 bg-warn-soft px-3 py-2 text-[13px] font-medium text-warn" role="note">
      <AlertTriangle className="mt-0.5 size-4 shrink-0" />
      <span>{CLOTHING_NOTICE}</span>
    </div>
  )
}

/** Clothing described in one statement, and a search of the case's CCTV for people dressed like that. */
export function ClothingCard({ st, c, canEdit }: { st: StatementDetail; c: CaseDetail; canEdit: boolean }) {
  const list = useApi(() => api.get<ClothingDescription[]>(`/cases/${c.id}/clothing`).then((r) => r.data), [c.id])
  const options = useApi(() => api.get<ClothingOptions>('/clothing/options').then((r) => r.data))
  const [editing, setEditing] = useState<{ initial: Partial<ClothingDescription>; id?: string } | null>(null)
  const [suggestions, setSuggestions] = useState<ClothingSuggestions | null>(null)
  const [searching, setSearching] = useState<ClothingDescription | null>(null)
  const suggest = useAction()
  const remove = useAction()
  const mine = (list.data ?? []).filter((d) => d.statement_id === st.id)

  const loadSuggestions = () =>
    suggest.run(async () => {
      try {
        setSuggestions((await api.get<ClothingSuggestions>(`/statements/${st.id}/clothing-suggestions`)).data)
      } catch (e) {
        toast.error(errorMessage(e))
      }
    })

  const fromSuggestion = (s: ClothingSuggestion) => {
    const p = s.people[0]
    setEditing({
      initial: {
        person_id: p?.person_id ?? null, person_name: p?.name ?? '', top_colour: s.top_colour, bottom_colour: s.bottom_colour,
        headwear_colour: s.headwear_colour, carried: s.carried, quote: s.quote,
      },
    })
  }

  const del = (d: ClothingDescription) =>
    remove.run(async () => {
      if (!window.confirm(`Remove the clothing description for ${d.person_name}? The audit log keeps a record.`)) return
      try {
        await api.delete(`/clothing/${d.id}`)
        list.reload()
      } catch (e) {
        toast.error(errorMessage(e))
      }
    })

  return (
    <Card>
      <CardHeader
        title="Clothing described in this statement"
        description="What the statement says someone was wearing. Use it to look for people dressed like that in this case's CCTV."
        action={
          canEdit && (
            <div className="flex gap-1.5">
              <Button size="sm" variant="secondary" onClick={() => void loadSuggestions()} disabled={suggest.busy || !st.text}>
                {suggest.busy ? <Spinner /> : <Sparkles />} Suggest from statement
              </Button>
              <Button size="sm" onClick={() => setEditing({ initial: { person_id: st.person_id ?? null } })}>
                <Plus /> Describe clothing
              </Button>
            </div>
          )
        }
      />
      <div className="space-y-3 px-4 py-3">
        {suggestions && (
          <div className="rounded-md border border-line bg-subtle/50 p-3">
            <p className="mb-2 text-xs text-muted">
              Clothing words found in the {suggestions.source === 'english_translation' ? 'English translation' : 'statement text'} (simple word matching, not AI).
              Check each one; nothing is saved until you choose it.
            </p>
            {suggestions.suggestions.length === 0 ? (
              <p className="text-[13px] text-ink-2">No clothing colours or carried items were found in the text.</p>
            ) : (
              <ul className="space-y-2">
                {suggestions.suggestions.map((s, i) => (
                  <li key={i} className="flex items-start gap-2 text-[13px]">
                    <div className="min-w-0 flex-1">
                      <p className="text-ink">“{s.quote}”</p>
                      <p className="text-xs text-muted">
                        {describe({ ...s, carried: s.carried })}
                        {s.people.length > 0 && ` · names ${s.people.map((p) => p.name).join(', ')}`}
                      </p>
                    </div>
                    <Button size="xs" variant="secondary" onClick={() => fromSuggestion(s)}>Use</Button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
        {list.error && <ErrorState message={list.error} onRetry={list.reload} />}
        {list.loading && !list.data && <LoadingBlock rows={2} />}
        {list.data && mine.length === 0 && (
          <p className="text-[13px] text-muted">No clothing described yet{canEdit ? '. Use “Suggest from statement” or “Describe clothing”.' : '.'}</p>
        )}
        {mine.length > 0 && (
          <ul className="divide-y divide-line rounded-md border border-line">
            {mine.map((d) => (
              <li key={d.id} className="flex flex-wrap items-start gap-3 px-3 py-2.5">
                <Shirt className="mt-0.5 size-4 shrink-0 text-brand" />
                <div className="min-w-0 flex-1">
                  <p className="text-[13.5px] font-medium text-ink">{d.person_name}</p>
                  <p className="text-xs text-ink-2">{describe(d)}</p>
                  {d.quote && <p className="mt-0.5 text-xs text-muted">“{d.quote}”</p>}
                  <p className="mt-0.5 text-[11px] text-muted">
                    Recorded by {d.created_by ?? 'unknown'}, {formatDateTime(d.updated_at ?? d.created_at, c.timezone)}{d.updated_at ? ' (edited)' : ''}
                  </p>
                </div>
                <div className="flex gap-1.5">
                  <Button size="xs" onClick={() => setSearching(d)}><UserRound /> Find in CCTV by clothing</Button>
                  {canEdit && (
                    <>
                      <Button size="xs" variant="secondary" onClick={() => setEditing({ initial: d, id: d.id })} aria-label="Edit"><Pencil /></Button>
                      <Button size="xs" variant="secondary" onClick={() => void del(d)} disabled={remove.busy} aria-label="Remove"><Trash2 /></Button>
                    </>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
      {editing && options.data && (
        <DescriptionDialog
          key={editing.id ?? 'new'}
          st={st}
          c={c}
          colours={options.data.colours}
          initial={editing.initial}
          id={editing.id}
          onClose={() => setEditing(null)}
          onSaved={() => { setEditing(null); list.reload() }}
        />
      )}
      {searching && <MatchesDialog d={searching} tz={c.timezone} onClose={() => setSearching(null)} />}
    </Card>
  )
}

function ColourPair({ label, value, colours, onChange }: { label: string; value: string | null | undefined; colours: string[]; onChange: (v: string | null) => void }) {
  const [a, b] = splitColours(value)
  const select = (v: string, set: (x: string) => void, placeholder: string) => (
    <NativeSelect value={v} onChange={(e) => set(e.target.value)} aria-label={`${label} ${placeholder}`}>
      <option value="">{placeholder}</option>
      {colours.map((col) => <option key={col} value={col}>{col === 'cream' ? 'cream / beige' : col}</option>)}
    </NativeSelect>
  )
  return (
    <Field label={label}>
      <div className="flex gap-1.5">
        {select(a, (x) => onChange(joinColours(x, x ? b : '')), 'not described')}
        {a && select(b, (x) => onChange(joinColours(a, x)), 'second colour (optional)')}
      </div>
    </Field>
  )
}

function DescriptionDialog({ st, c, colours, initial, id, onClose, onSaved }: {
  st: StatementDetail; c: CaseDetail; colours: string[]; initial: Partial<ClothingDescription>; id?: string; onClose: () => void; onSaved: () => void
}) {
  const [form, setForm] = useState({
    person_id: initial.person_id ?? '',
    person_name: initial.person_name ?? (c.persons.find((p) => p.id === initial.person_id)?.name ?? ''),
    top_colour: initial.top_colour ?? null,
    bottom_colour: initial.bottom_colour ?? null,
    headwear_colour: initial.headwear_colour ?? null,
    carried: (initial.carried ?? []).join(', '),
    quote: initial.quote ?? '',
  })
  const save = useAction()
  const set = (patch: Partial<typeof form>) => setForm((f) => ({ ...f, ...patch }))
  const submit = () =>
    save.run(async () => {
      const body = {
        person_name: form.person_name.trim() || 'Unknown person',
        person_id: form.person_id || null,
        statement_id: st.id,
        top_colour: form.top_colour,
        bottom_colour: form.bottom_colour,
        headwear_colour: form.headwear_colour,
        carried: form.carried.split(',').map((x) => x.trim()).filter(Boolean),
        quote: form.quote.trim() || null,
      }
      try {
        if (id) await api.patch(`/clothing/${id}`, body)
        else await api.post(`/cases/${c.id}/clothing`, body)
        toast.success('Clothing description saved')
        onSaved()
      } catch (e) {
        toast.error(errorMessage(e))
      }
    })
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent title={id ? 'Edit clothing description' : 'Describe clothing'} description={`From “${st.title}”. Record only what the statement says.`}>
        <div className="space-y-3">
          <Field label="Person described">
            <div className="flex gap-1.5">
              <NativeSelect
                value={form.person_id}
                onChange={(e) => {
                  const p = c.persons.find((x) => x.id === e.target.value)
                  set({ person_id: e.target.value, person_name: p ? p.name : form.person_id ? '' : form.person_name })
                }}
                aria-label="Case person"
              >
                <option value="">Not a case person / unknown</option>
                {c.persons.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
              </NativeSelect>
              {!form.person_id && (
                <Input value={form.person_name} onChange={(e) => set({ person_name: e.target.value })} placeholder="e.g. Unknown person" maxLength={200} aria-label="Name as described" />
              )}
            </div>
          </Field>
          <ColourPair label="Top (shirt, hoodie, jacket…)" value={form.top_colour} colours={colours} onChange={(v) => set({ top_colour: v })} />
          <ColourPair label="Bottom (trousers, jeans…)" value={form.bottom_colour} colours={colours} onChange={(v) => set({ bottom_colour: v })} />
          <ColourPair label="Cap / headwear" value={form.headwear_colour} colours={colours} onChange={(v) => set({ headwear_colour: v })} />
          <Field label="Carrying" hint="Comma-separated, e.g. laptop bag. Recorded, but not measured from the video.">
            <Input value={form.carried} onChange={(e) => set({ carried: e.target.value })} placeholder="laptop bag" />
          </Field>
          <Field label="Words in the statement" hint="The sentence this description comes from.">
            <Textarea rows={3} value={form.quote} onChange={(e) => set({ quote: e.target.value })} maxLength={2000} />
          </Field>
        </div>
        <DialogFooter>
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button onClick={() => void submit()} disabled={save.busy}>{save.busy && <Spinner />} Save</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function MatchesDialog({ d, tz, onClose }: { d: ClothingDescription; tz: string; onClose: () => void }) {
  const result = useApi(() => api.get<ClothingMatches>(`/clothing/${d.id}/matches`).then((r) => r.data), [d.id])
  const [playing, setPlaying] = useState<ClothingPerson | null>(null)
  const [showOthers, setShowOthers] = useState(false)
  const m = result.data
  const groups = m ? splitByMatch(m.people) : null
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent wide title={`Find in CCTV by clothing: ${d.person_name}`} description={`Described: ${describe(d)}`}>
        <div className="space-y-4">
          <Notice />
          {result.loading && <LoadingBlock rows={4} />}
          {result.error && <ErrorState message={result.error} onRetry={result.reload} />}
          {m && groups && (
            <>
              <p className="text-xs text-muted">{m.method}</p>
              {m.videos.length === 0 && <p className="text-[13px] text-muted">This case has no approved video evidence.</p>}
              {m.videos.filter((v) => v.message).map((v) => (
                <p key={v.evidence_id} className="text-[13px] text-ink-2"><span className="font-mono">{v.evidence_code}</span> {v.title}: {v.message}</p>
              ))}
              {groups.fitting.length === 0 && m.people.length > 0 && (
                <p className="text-[13px] text-ink-2">No tracked person's clothing fits this description in the saved frames.</p>
              )}
              {groups.fitting.length > 0 && (
                <ol className="space-y-2">
                  {groups.fitting.map((p, i) => <PersonRow key={p.appearance_id} rank={i + 1} p={p} tz={tz} onPlay={() => setPlaying(p)} />)}
                </ol>
              )}
              {groups.others.length > 0 && (
                <div className="rounded-md border border-line">
                  <button type="button" className="w-full px-3 py-2 text-left text-[13px] font-medium text-ink-2 hover:bg-subtle" onClick={() => setShowOthers(!showOthers)}>
                    {showOthers ? '▾' : '▸'} {groups.others.length} tracked {groups.others.length === 1 ? 'person' : 'people'} whose clothing does not fit or cannot be told
                  </button>
                  {showOthers && (
                    <ol className="space-y-2 border-t border-line p-2">
                      {groups.others.map((p) => <PersonRow key={p.appearance_id} p={p} tz={tz} onPlay={() => setPlaying(p)} />)}
                    </ol>
                  )}
                </div>
              )}
            </>
          )}
        </div>
        {playing && <ClothingPlayer p={playing} tz={tz} onClose={() => setPlaying(null)} />}
      </DialogContent>
    </Dialog>
  )
}

function PersonRow({ rank, p, tz, onPlay }: { rank?: number; p: ClothingPerson; tz: string; onPlay: () => void }) {
  const src = useAuthImage(`/video/appearances/${p.appearance_id}/image`)
  return (
    <li className="flex gap-3 rounded-lg border border-line bg-surface p-3">
      <div className="flex w-16 shrink-0 flex-col items-center gap-1">
        <div className="h-24 w-16 overflow-hidden rounded bg-ink">
          {src ? <img src={src} alt={`Person ${p.number} in ${p.evidence_code}`} className="size-full object-cover" /> : <UserRound className="m-4 size-8 text-white/40" />}
        </div>
        {rank && <span className="text-[11px] text-muted">#{rank}</span>}
      </div>
      <div className="min-w-0 flex-1 space-y-1.5">
        <div className="flex flex-wrap items-center gap-1.5">
          <Badge className="bg-brand-soft text-brand">{itemsSeen(p)}</Badge>
          <span className="font-mono text-xs text-ink-2 tabular">{p.evidence_code} · person {p.number} · {clock(p.start_seconds)} – {clock(p.end_seconds)}</span>
          {p.recorded_start && <span className="text-xs text-muted">{formatDateTime(p.recorded_start, tz, { seconds: true })}</span>}
          {p.low_light && <Badge className="bg-warn-soft text-warn" title="The video is dark; colours are less reliable.">Dark video</Badge>}
        </div>
        <ul className="flex flex-wrap gap-1.5">
          {p.items.map((it, i) => {
            const s = ITEM_STATUS[it.status]
            return (
              <li key={i} className={cn('rounded px-1.5 py-0.5 text-xs', s.tone)} title={it.note ?? undefined}>
                <span className="font-semibold">{it.label} {s.mark}</span> {it.described}: {it.status === 'not_measured' ? s.label : `${s.label} (measured ${it.measured})`}
              </li>
            )
          })}
        </ul>
        {p.items.some((it) => it.note) && (
          <ul className="text-[11px] text-muted">
            {p.items.filter((it) => it.note).map((it, i) => <li key={i}>{it.label}: {it.note}</li>)}
          </ul>
        )}
        <Button size="xs" onClick={onPlay}><Play /> Play this person</Button>
      </div>
    </li>
  )
}

function ClothingPlayer({ p, tz, onClose }: { p: ClothingPerson; tz: string; onClose: () => void }) {
  const link = useApi(() => api.post<{ token: string }>(`/evidence/${p.evidence_id}/media-link`).then((r) => r.data), [p.evidence_id])
  const src = link.data ? `${api.defaults.baseURL}/evidence/${p.evidence_id}/media?token=${encodeURIComponent(link.data.token)}` : null
  const ref = useRef<HTMLVideoElement>(null)
  const [failed, setFailed] = useState(false)
  const start = Math.max(0, p.start_seconds - 1)
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent wide title={`${p.evidence_code} · person ${p.number} at ${clock(p.start_seconds)}`} description={p.recorded_start ? `Recorded ${formatDateTime(p.recorded_start, tz, { seconds: true })}` : undefined}>
        {link.error && <ErrorState message={link.error} />}
        {failed && <p className="mb-2 text-[13px] text-danger">This video could not be played in the browser.</p>}
        {src && (
          <video ref={ref} src={src} controls autoPlay muted className="w-full rounded bg-ink"
            onLoadedMetadata={() => { if (ref.current) ref.current.currentTime = start }} onError={() => setFailed(true)} />
        )}
        <p className="mt-2 text-xs text-muted">Starts 1 s before this person first appears. The original video is played unchanged. {CLOTHING_NOTICE}</p>
      </DialogContent>
    </Dialog>
  )
}
