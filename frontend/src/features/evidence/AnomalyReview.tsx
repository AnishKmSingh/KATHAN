import { useEffect, useState } from 'react'
import { PersonAvatar } from '@/components/PersonAvatar'
import { Button } from '@/components/ui/button'
import { Field, NativeSelect } from '@/components/ui/primitives'
import { useApi } from '@/hooks/useApi'
import { api, errorMessage } from '@/lib/api'
import type { CaseDetail, EvidenceItem } from '@/types/api'

type Track = { track: number; image: string; before: string | null; comparison: string }
type Result = { progress: number; status: string; tracks: Track[]; scene?: string; reference_clear?: boolean; truncated?: boolean }

function Still({ image, title }: { image: string; title: string }) {
  return <figure><img className="w-full rounded" src={'data:image/jpeg;base64,' + image} alt={title} />
    <figcaption className="text-xs text-muted">{title}</figcaption></figure>
}

export function AnomalyReview({ item }: { item: EvidenceItem }) {
  const [open, setOpen] = useState(false)
  return <section className="space-y-3 rounded-lg border border-line p-4 text-sm">
    <Button variant="secondary" onClick={() => setOpen(!open)}>{open ? 'Close local review' : 'Local anomaly review'}</Button>
    {open && <Review item={item} />}
  </section>
}

function Review({ item }: { item: EvidenceItem }) {
  const people = useApi(() => api.get<CaseDetail>('/cases/' + item.case_id).then(r => r.data.persons), [item.case_id])
  const [id, select] = useState('')
  const [allowed, permit] = useState(false)
  const [running, run] = useState(false)
  const [error, fail] = useState('')
  const [result, show] = useState<Result>()
  const person = people.data?.find(p => p.id === id)
  useEffect(() => {
    if (!running) return
    const controller = new AbortController()
    let timer: number
    async function check(poll: boolean) {
      try {
        const { data } = await api.post<Result>('/evidence/' + item.id + '/anomaly-review',
          { person_id: id || null, authorised: allowed, poll }, { signal: controller.signal })
        if (controller.signal.aborted) return
        show(data)
        if (data.progress === 100) run(false)
        else timer = window.setTimeout(() => check(true), 2500)
      } catch (e) {
        if (!controller.signal.aborted) { fail(errorMessage(e)); run(false) }
      }
    }
    void check(false)
    return () => { controller.abort(); clearTimeout(timer) }
  }, [running, item.id, id, allowed])
  return <>
    <p>Scan the recording locally. Circles mark people near a flagged event. A track can switch between people. Similarity cannot establish identity or responsibility.</p>
    <Field label="Optional reference photograph">
      <NativeSelect disabled={running} value={id} onChange={e => { select(e.target.value); permit(false); show(undefined); fail('') }}>
        <option value="">Scan without a photograph</option>
        {people.data?.filter(p => p.has_photo).map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
      </NativeSelect>
    </Field>
    {people.error && <p role="alert">{people.error}</p>}
    {!people.loading && !people.data?.some(p => p.has_photo) && <p>Add a photo under Overview → People → Edit for comparison.</p>}
    {person && <div className="flex items-center gap-3">
      <PersonAvatar personId={id} name={person.name} version={person.photo_updated_at} size="md" />
      <label><input type="checkbox" disabled={running} checked={allowed} onChange={e => { permit(e.target.checked); show(undefined) }} /> I have permission to compare this photo with the recording.</label>
    </div>}
    <Button disabled={running || (!!id && !allowed)} onClick={() => { show(undefined); fail(''); run(true) }}>
      {running ? 'Scanning locally (' + (result?.progress ?? 0) + '%)' : 'Scan video'}
    </Button>
    {error && <p role="alert" className="text-danger">{error}</p>}
    {result?.progress === 100 && <>
      <h4 className="font-semibold">{result.status}</h4>
      {person && result.reference_clear === false && <p>Use a clear reference showing one unobstructed face.</p>}
      {result.scene && !result.tracks.length && <Still title="No stable person track in this scene" image={result.scene} />}
      {result.truncated && <p>Showing eight nearby tracks. Other people may also be present.</p>}
      {result.tracks.map(t => <div key={t.track} className="space-y-2 border-t border-line pt-3">
        <strong>Track {t.track} · {t.comparison}</strong>
        <div className="grid gap-2 sm:grid-cols-2">
          {t.before && <Still title="Earlier view" image={t.before} />}
          <Still title="Near flagged activity" image={t.image} />
        </div>
      </div>)}
    </>}
  </>
}
