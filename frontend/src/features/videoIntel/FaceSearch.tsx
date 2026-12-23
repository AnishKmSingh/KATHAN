import { AlertTriangle, Check, CircleHelp, Play, ScanFace, X } from 'lucide-react'
import { useRef, useState } from 'react'
import { toast } from 'sonner'
import { ErrorState, LoadingBlock } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent } from '@/components/ui/dialog'
import { Badge, Input } from '@/components/ui/primitives'
import { useAction, useApi } from '@/hooks/useApi'
import { api, errorMessage } from '@/lib/api'
import { formatDateTime } from '@/lib/format'
import { cn } from '@/lib/utils'
import { clock } from '@/lib/videoIntel'
import type { FaceMoment, FaceReviewStatus, FaceSearch, Person } from '@/types/api'
import { useAuthImage } from './useAuthImage'

const REVIEW: Record<FaceReviewStatus, { label: string; tone: string }> = {
  confirmed: { label: 'Confirmed by investigator', tone: 'bg-ok-soft text-ok' },
  rejected: { label: 'Rejected', tone: 'bg-danger-soft text-danger' },
  needs_review: { label: 'Requires review', tone: 'bg-warn-soft text-warn' },
}

/** "Find in CCTV" on a person card: possible moments this case person appears in the case's videos. */
export function FindInCctv({ person, tz, canReview, onClose }: { person: Person; tz: string; canReview: boolean; onClose: () => void }) {
  const result = useApi(() => api.get<FaceSearch>(`/video/persons/${person.id}/faces`).then((r) => r.data), [person.id])
  const [playing, setPlaying] = useState<FaceMoment | null>(null)
  const [showNoFace, setShowNoFace] = useState(false)
  const d = result.data
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent wide title={`Find in CCTV: ${person.name}`} description="Moments in this case's videos ranked by how similar a face is to this person's photograph.">
        <div className="mb-4 flex items-start gap-2 rounded-md border border-warn/40 bg-warn-soft px-3 py-2 text-[13px] font-medium text-warn" role="note">
          <AlertTriangle className="mt-0.5 size-4 shrink-0" />
          <span>Possible match only. Requires investigator confirmation.</span>
        </div>
        {result.loading && <LoadingBlock rows={4} />}
        {result.error && <ErrorState message={result.error} onRetry={result.reload} />}
        {d && (
          <div className="space-y-4">
            <ReferenceLine d={d} />
            {d.videos.length === 0 && <p className="text-[13px] text-muted">This case has no approved video evidence.</p>}
            {d.videos.filter((v) => v.message).map((v) => (
              <p key={v.evidence_id} className={cn('text-[13px]', v.status === 'ready' ? 'text-muted' : 'text-ink-2')}><span className="font-mono">{v.evidence_code}</span> {v.title}: {v.message}</p>
            ))}
            {d.videos.some((v) => v.status === 'ready' && !v.has_recording_start) && (
              <p className="text-[13px] text-warn">A video has no recording start time, so clock times cannot be shown and moments cannot be confirmed. Set it in the Evidence Vault (Edit).</p>
            )}
            {d.sightings_evidence && (
              <p className="text-xs text-muted">
                Confirmed sightings are saved as evidence <span className="font-mono">{d.sightings_evidence.evidence_code}</span> (version {d.sightings_evidence.version},{' '}
                {d.sightings_evidence.records} row{d.sightings_evidence.records === 1 ? '' : 's'}, SHA-256 {d.sightings_evidence.sha256.slice(0, 12)}…).
              </p>
            )}
            {d.moments.length > 0 && (
              <ol className="space-y-2">
                {d.moments.map((m, i) => (
                  <MomentRow key={m.appearance_id} rank={i + 1} m={m} d={d} tz={tz} canReview={canReview} onPlay={() => setPlaying(m)} onReviewed={result.reload} />
                ))}
              </ol>
            )}
            {d.reference?.status === 'ready' && d.moments.length === 0 && d.videos.some((v) => v.status === 'ready') && (
              <p className="text-[13px] text-muted">No tracked person in the indexed videos has a usable face to compare.</p>
            )}
            {d.no_usable_face.length > 0 && (
              <div className="rounded-md border border-line">
                <button type="button" className="w-full px-3 py-2 text-left text-[13px] font-medium text-ink-2 hover:bg-subtle" onClick={() => setShowNoFace(!showNoFace)}>
                  {showNoFace ? '▾' : '▸'} {d.no_usable_face.length} tracked {d.no_usable_face.length === 1 ? 'person' : 'people'} with no usable face (not compared, never guessed)
                </button>
                {showNoFace && (
                  <ul className="divide-y divide-line border-t border-line text-xs">
                    {d.no_usable_face.map((n) => (
                      <li key={n.appearance_id} className="flex flex-wrap gap-x-3 px-3 py-1.5">
                        <span className="font-mono">{n.evidence_code} {clock(n.start_seconds)} – {clock(n.end_seconds)}</span>
                        {n.recorded_start && <span className="text-muted">{formatDateTime(n.recorded_start, tz, { seconds: true, date: false })}</span>}
                        <span className="text-ink-2">{n.reason}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}
          </div>
        )}
        {playing && <MomentPlayer m={playing} tz={tz} onClose={() => setPlaying(null)} />}
      </DialogContent>
    </Dialog>
  )
}

function ReferenceLine({ d }: { d: FaceSearch }) {
  const r = d.reference
  if (!r) return <p className="text-[13px] text-ink-2">Add a photograph of {d.person_name} (Edit person) to search for their face. Only this person's photograph is used.</p>
  if (r.status === 'pending') return <p className="text-[13px] text-ink-2">The face in the photograph is being processed by the video worker. Search again in a few seconds.</p>
  if (r.status === 'failed') return <p className="text-[13px] text-danger">The photograph cannot be used: {r.error}</p>
  return (
    <p className="text-xs text-muted">
      Compared with the face in {d.person_name}'s photograph ({r.face_width_px?.toFixed(0)} px wide{r.faces_in_photo && r.faces_in_photo > 1 ? `; ${r.faces_in_photo} faces in the photo, the largest was used` : ''}).
      Score = face similarity (cosine, -1 to 1; not a probability). Below {d.threshold} it is shown as weak. Faces under {d.min_face_px} px are not compared.
    </p>
  )
}

function MomentRow({ rank, m, d, tz, canReview, onPlay, onReviewed }: { rank: number; m: FaceMoment; d: FaceSearch; tz: string; canReview: boolean; onPlay: () => void; onReviewed: () => void }) {
  const src = useAuthImage(`/video/faces/${m.face_id}/image`)
  const [note, setNote] = useState('')
  const { busy, run } = useAction()
  const decide = (status: FaceReviewStatus | 'unreviewed') =>
    run(async () => {
      try {
        const r = await api.post<{ status: string; sightings_evidence: FaceSearch['sightings_evidence'] }>(`/video/persons/${d.person_id}/faces/review`, {
          appearance_id: m.appearance_id, status, note, score: m.score,
        })
        if (status === 'confirmed' && r.data.sightings_evidence) {
          toast.success(`Saved as a confirmed sighting in ${r.data.sightings_evidence.evidence_code} (version ${r.data.sightings_evidence.version})`)
        }
        setNote('')
        onReviewed()
      } catch (e) {
        toast.error(errorMessage(e))
      }
    })
  const r = m.review
  return (
    <li className={cn('flex gap-3 rounded-lg border bg-surface p-3', r?.status === 'confirmed' ? 'border-ok/50' : r?.status === 'rejected' ? 'border-line opacity-70' : 'border-line')}>
      <div className="flex w-20 shrink-0 flex-col items-center gap-1">
        <div className="size-20 overflow-hidden rounded bg-ink">
          {src ? <img src={src} alt={`Face at ${clock(m.face_seconds)}`} className="size-full object-cover" /> : <ScanFace className="m-6 size-8 text-white/40" />}
        </div>
        <span className="text-[11px] text-muted">#{rank} · {m.face_width_px.toFixed(0)} px</span>
      </div>
      <div className="min-w-0 flex-1 space-y-1.5">
        <div className="flex flex-wrap items-center gap-1.5">
          <Badge className={m.strength === 'possible' ? 'bg-brand-soft text-brand' : 'bg-subtle text-muted'} title={m.strength === 'weak' ? `Below the threshold ${d.threshold}` : `At or above the threshold ${d.threshold}`}>
            {m.strength === 'possible' ? 'Possible match' : 'Weak'} · {m.score.toFixed(2)}
          </Badge>
          <span className="font-mono text-xs text-ink-2 tabular">{m.evidence_code} {clock(m.start_seconds)} – {clock(m.end_seconds)}</span>
          {m.recorded_start && (
            <span className="text-xs text-muted">{formatDateTime(m.recorded_start, tz, { seconds: true })} – {formatDateTime(m.recorded_end, tz, { seconds: true, date: false })}</span>
          )}
        </div>
        <div className="text-xs text-muted">
          {m.camera_id ? `Camera ${m.camera_id}` : 'Camera not set'}{m.camera_location ? ` · ${m.camera_location}` : ''} · best of {m.faces_used} usable face{m.faces_used === 1 ? '' : 's'}
        </div>
        {r && (
          <div className="text-xs">
            <Badge className={REVIEW[r.status].tone}>{REVIEW[r.status].label}</Badge>
            <span className="ml-1.5 text-muted">{r.reviewed_by_name}, {formatDateTime(r.reviewed_at, tz)}</span>
            {r.note && <span className="ml-1.5 text-ink-2">“{r.note}”</span>}
          </div>
        )}
        <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
          <Button size="xs" onClick={onPlay}><Play /> Play at this moment</Button>
          {canReview && (
            <>
              <Input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Note (optional)" className="h-7 w-40 text-xs" maxLength={1000} />
              <Button size="xs" variant={r?.status === 'confirmed' ? 'default' : 'secondary'} disabled={busy} onClick={() => decide(r?.status === 'confirmed' ? 'unreviewed' : 'confirmed')}>
                <Check /> {r?.status === 'confirmed' ? 'Undo confirm' : 'Confirm'}
              </Button>
              <Button size="xs" variant={r?.status === 'rejected' ? 'danger' : 'secondary'} disabled={busy} onClick={() => decide(r?.status === 'rejected' ? 'unreviewed' : 'rejected')}>
                <X /> Reject
              </Button>
              <Button size="xs" variant="secondary" disabled={busy} onClick={() => decide(r?.status === 'needs_review' ? 'unreviewed' : 'needs_review')}>
                <CircleHelp /> Requires review
              </Button>
            </>
          )}
        </div>
      </div>
    </li>
  )
}

function MomentPlayer({ m, tz, onClose }: { m: FaceMoment; tz: string; onClose: () => void }) {
  const link = useApi(() => api.post<{ token: string }>(`/evidence/${m.evidence_id}/media-link`).then((r) => r.data), [m.evidence_id])
  const src = link.data ? `${api.defaults.baseURL}/evidence/${m.evidence_id}/media?token=${encodeURIComponent(link.data.token)}` : null
  const ref = useRef<HTMLVideoElement>(null)
  const [failed, setFailed] = useState(false)
  const start = Math.max(0, m.face_seconds - 2)
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent wide title={`${m.evidence_code} at ${clock(m.face_seconds)}`} description={m.recorded_start ? `Track ${clock(m.start_seconds)} – ${clock(m.end_seconds)} · recorded ${formatDateTime(m.recorded_start, tz, { seconds: true })}` : undefined}>
        {link.error && <ErrorState message={link.error} />}
        {failed && <p className="mb-2 text-[13px] text-danger">This video could not be played in the browser.</p>}
        {src && (
          <video
            ref={ref}
            src={src}
            controls
            autoPlay
            muted
            className="w-full rounded bg-ink"
            onLoadedMetadata={() => { if (ref.current) ref.current.currentTime = start }}
            onError={() => setFailed(true)}
          />
        )}
        <p className="mt-2 text-xs text-muted">Starts 2 s before the face used for the score. The original video is played unchanged. Possible match only. Requires investigator confirmation.</p>
      </DialogContent>
    </Dialog>
  )
}
