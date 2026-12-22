import { useRef, useState } from 'react'
import { Button } from '@/components/ui/button'
import { Field, Input, NativeSelect } from '@/components/ui/primitives'
import { useAction, useApi } from '@/hooks/useApi'
import { api, errorMessage, EXTRACTION_TIMEOUT } from '@/lib/api'
import type { EvidenceItem, StatementSummary } from '@/types/api'

type Frame = { at: number; image: string }
type Circle = { x: number; y: number; radius: number }
type Observation = {
  kind: 'frame' | 'speech'
  index: number
  quote: string
  observation: string
  assessment: string
  reason: string
  circle: Circle | null
}
type Result = {
  frames: Frame[]
  speech: { at: number; end: number; text: string }[]
  observations: Observation[]
  model: string
  sha256: string
  statement_id: string
}

function Snapshot({ frame, circle }: { frame: Frame; circle?: Circle | null }) {
  const image = useRef<HTMLImageElement>(null)
  const saveFrame = () => {
    const src = image.current
    if (!src?.naturalWidth || !circle) return
    const canvas = document.createElement('canvas')
    const w = canvas.width = src.naturalWidth
    const h = src.naturalHeight
    canvas.height = h + 36
    const ctx = canvas.getContext('2d')
    if (!ctx) return
    ctx.drawImage(src, 0, 0)
    ctx.beginPath()
    ctx.arc(w * circle.x, h * circle.y, Math.min(w, h) * circle.radius, 0, 2 * Math.PI)
    ctx.strokeStyle = 'white'
    ctx.lineWidth = 6
    ctx.stroke()
    ctx.strokeStyle = '#d12932'
    ctx.lineWidth = 4
    ctx.stroke()
    ctx.fillStyle = '#102c38'
    ctx.fillRect(0, h, w, 36)
    ctx.fillStyle = 'white'
    ctx.font = '15px sans-serif'
    ctx.fillText(`AI suggestion only | File offset ${frame.at}s | Verify against original`, 8, h + 23, w - 16)
    const link = document.createElement('a')
    link.href = canvas.toDataURL('image/png')
    link.download = `review-frame-${frame.at}s.png`
    link.click()
  }
  const [ratio, setRatio] = useState(1)
  const size = circle ? 2 * circle.radius * Math.min(1, ratio) * 100 : 0
  return (
    <figure>
      <div className="relative">
        <img ref={image} className="block w-full rounded" src={`data:image/jpeg;base64,${frame.image}`} alt={`Sample at ${frame.at} seconds`}
          onLoad={e => setRatio(e.currentTarget.naturalHeight / e.currentTarget.naturalWidth)} />
        {circle && <span aria-hidden className="pointer-events-none absolute aspect-square -translate-x-1/2 -translate-y-1/2 rounded-full border-[3px] border-red-500 shadow-[0_0_0_1px_white]"
          style={{ left: circle.x * 100 + '%', top: circle.y * 100 + '%', width: size + '%' }} />}
      </div>
      <figcaption className="mt-1 text-xs text-muted">File offset {frame.at}s {circle && ' · AI suggested region, verify manually'}</figcaption>
      {circle && <Button variant="secondary" size="sm" onClick={saveFrame}>Download annotated frame</Button>}
    </figure>
  )
}

export function MediaReview({ item }: { item: EvidenceItem }) {
  const [active, setActive] = useState(false)
  return (
    <div className="space-y-3 rounded-lg border border-line p-4 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="font-semibold">Compare recording with a statement</h3>
        <Button variant="secondary" size="sm" onClick={() => setActive(!active)}>{active ? 'Close review' : 'AI review'}</Button>
      </div>
      {active && <Comparison item={item} />}
    </div>
  )
}

function Comparison({ item }: { item: EvidenceItem }) {
  const statements = useApi(() => api.get<StatementSummary[]>(`/cases/${item.case_id}/statements`).then(r => r.data), [item.case_id])
  const [statement, setStatement] = useState('')
  const [start, setStart] = useState('0')
  const [seconds, setSeconds] = useState('30')
  const [consent, setConsent] = useState(false)
  const [error, setError] = useState('')
  const [result, setResult] = useState<Result>()
  const { busy, run } = useAction()
  const video = item.category === 'video'
  const compare = () => run(async () => {
    setResult(undefined)
    setError('')
    try {
      const { data } = await api.post<Result>(`/evidence/${item.id}/media-review`, {
        statement_id: statement, start: Number(start), seconds: Number(seconds), consent,
      }, { timeout: EXTRACTION_TIMEOUT })
      setResult(data)
    } catch (e) { setError(errorMessage(e)) }
  })
  function download() {
    const url = URL.createObjectURL(new Blob([JSON.stringify({
      warning: 'Unverified AI suggestions for review only. Coordinates are normalized. Times are file offsets.',
      evidence_id: item.id, version: item.version, ...result,
    }, null, 2)], { type: 'application/json' }))
    const link = document.createElement('a')
    link.href = url
    link.download = item.evidence_code + '-review.json'
    link.click()
    window.setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
  if (statements.error) return <p className="text-danger">{statements.error}</p>
  if (!statements.data?.length) return <p>{statements.loading ? 'Loading statements...' : 'Add a statement to this case first.'}</p>
  return <>
    <form onSubmit={e => { e.preventDefault(); void compare() }} onChange={() => { setResult(undefined); setError('') }}>
      <fieldset className="space-y-3" disabled={busy}>
        <Field label="Statement to compare">
          <NativeSelect required value={statement} onChange={e => setStatement(e.target.value)}>
            <option value="">Choose statement</option>
            {statements.data.map(s => <option key={s.id} value={s.id}>{s.title} · {s.person_name ?? 'Unattributed'}</option>)}
          </NativeSelect>
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Start offset (seconds)"><Input type="number" min={0} max={86400} required value={start} onChange={e => setStart(e.target.value)} /></Field>
          <Field label="Length (3-120 seconds)"><Input type="number" min={3} max={120} required value={seconds} onChange={e => setSeconds(e.target.value)} /></Field>
        </div>
        <p className="text-xs text-muted">{video && 'Up to three still frames are checked. Events between frames may be missed. '}Times are relative to the file. Review the original before drawing conclusions.</p>
        <label className="flex items-start gap-2"><input type="checkbox" checked={consent} onChange={e => setConsent(e.target.checked)} />
          I am authorised to send this statement, {video && 'sampled images, '}audio excerpt and transcript to Groq.</label>
        <Button disabled={!consent || !statement || busy}>{busy ? 'Comparing...' : 'Compare selected interval'}</Button>
      </fieldset>
    </form>
    {error && <p role="alert" className="text-danger">{error}</p>}
    {result && <div className="space-y-3">
      <p className="rounded bg-warn-soft p-3 text-warn">Unverified suggestions only. A match or discrepancy cannot establish who appears, whether a statement is true, or who is responsible.</p>
      {result.frames.length > 0 && <div className="grid grid-cols-3 gap-2">{result.frames.map(f => <Snapshot key={f.at} frame={f} />)}</div>}
      <details open={!video}>
        <summary className="cursor-pointer font-semibold">Machine transcript</summary>
        {!result.speech.length && <p>No transcript available. Audio was not compared.</p>}
        {result.speech.map((s, i) => <p key={i} className="mt-2"><b>{s.at.toFixed(1)}-{s.end.toFixed(1)}s</b> {s.text}</p>)}
      </details>
      {!result.observations.length && <p>No source-linked comparison returned. The result is inconclusive.</p>}
      {result.observations.map((o, i) => {
        const f = o.kind === 'frame' ? result.frames[o.index] : null
        return <article key={i} className="space-y-2 rounded-md bg-subtle p-3">
          <h4 className="font-semibold capitalize">{o.assessment} · {o.kind} at {(f ?? result.speech[o.index]).at.toFixed(2)}s</h4>
          <blockquote className="border-l-2 border-brand pl-3">{o.quote}</blockquote>
          {f && <Snapshot frame={f} circle={o.circle} />}
          <p><strong>Observation</strong> {o.observation}</p>
          <p>{o.reason}</p>
        </article>
      })}
      <p className="break-all text-xs text-muted">{result.model} · Original SHA-256 {result.sha256}</p>
      <p className="text-xs text-muted">Closing this review clears the results. The request is recorded in Activity. Export only to authorised storage.</p>
      <Button size="sm" variant="secondary" onClick={download}>Download review with samples (JSON)</Button>
    </div>}
  </>
}
