import { ChevronDown, ChevronRight, ImageOff } from 'lucide-react'
import { useState } from 'react'
import { Badge } from '@/components/ui/primitives'
import { api } from '@/lib/api'
import { cn } from '@/lib/utils'
import { clock, OCR_VARIANT, percent, PLATE_EVIDENCE } from '@/lib/videoIntel'
import type { PlateRead, VideoAppearance } from '@/types/api'
import { useAuthImage } from './useAuthImage'

/*
 * How a moving vehicle's plate was read: the separate scores, the reading character by character, and
 * every frame's own OCR observation. Scores are model outputs, not probabilities.
 */

function Score({ label, value, hint }: { label: string; value: string; hint: string }) {
  return (
    <div className="rounded-md bg-canvas px-2 py-1.5" title={hint}>
      <div className="text-[10.5px] uppercase tracking-wide text-muted">{label}</div>
      <div className="font-mono text-[12.5px] font-semibold text-ink tabular">{value}</div>
    </div>
  )
}

function ReadImage({ read }: { read: PlateRead }) {
  const src = useAuthImage(read.has_crop ? `/video/plate-reads/${read.id}/image` : null)
  if (src === undefined) return <div className="h-8 w-24 shrink-0 animate-pulse rounded bg-subtle" />
  if (!src)
    return (
      <div className="flex h-8 w-24 shrink-0 items-center justify-center rounded bg-subtle text-faint">
        <ImageOff className="size-4" />
      </div>
    )
  return <img src={src} alt={`Number plate at ${clock(read.seconds)}`} className="h-8 w-24 shrink-0 rounded border border-line bg-ink object-contain" />
}

export function PlateEvidencePanel({ a }: { a: VideoAppearance }) {
  const [open, setOpen] = useState(false)
  const [reads, setReads] = useState<PlateRead[] | null>(null)
  const [error, setError] = useState(false)
  if (!a.plate_status) return null
  const ev = a.plate_evidence ? PLATE_EVIDENCE[a.plate_evidence] : null
  const toggle = () => {
    setOpen((o) => !o)
    if (!reads && !error) {
      api
        .get<PlateRead[]>(`/video/appearances/${a.id}/plate-reads`)
        .then((r) => setReads(r.data))
        .catch(() => setError(true))
    }
  }
  return (
    <div className="rounded-md border border-line px-2.5 py-2 text-xs">
      <div className="flex flex-wrap items-center gap-1.5">
        {ev && (
          <Badge className={cn('text-[10.5px]', ev.tone)} title={ev.hint}>
            {ev.label}
          </Badge>
        )}
        {a.plate_frames != null && (
          <span className="text-muted">
            {a.plate_frames} frame{a.plate_frames === 1 ? '' : 's'} combined
            {a.plate_frames_with_plate != null && a.plate_frames_with_plate !== a.plate_frames ? ` of ${a.plate_frames_with_plate} with plate text` : ''}
          </span>
        )}
      </div>
      {a.plate_characters && a.plate_characters.length > 0 && (
        <div className="mt-2 flex flex-wrap gap-0.5" aria-label="Reading character by character">
          {a.plate_characters.map((c, i) => (
            <span
              key={i}
              className={cn(
                'inline-flex w-5 flex-col items-center rounded border py-0.5 font-mono text-[13px] font-semibold',
                c.agreed ? 'border-ok/40 bg-ok-soft text-ink' : 'border-warn/40 bg-warn-soft text-warn',
              )}
              title={`${c.agreed ? 'Agreed' : 'Not agreed'}: ${Object.entries(c.votes)
                .map(([ch, n]) => `${ch} in ${n} frame${n === 1 ? '' : 's'}`)
                .join(', ')}`}
            >
              {c.agreed ? c.char : '?'}
              <span className="text-[9px] font-normal text-muted">{c.frames}</span>
            </span>
          ))}
        </div>
      )}
      {a.plate_recovered && (
        <p className="mt-1.5 text-ink-2">
          No single frame read the whole number; each character was read the same way in at least two frames. Check the plate images.
        </p>
      )}
      <div className="mt-2 grid grid-cols-2 gap-1.5">
        <Score label="Vehicle detection" value={percent(a.max_confidence)} hint="Highest YOLO detector score for this vehicle. A model score, not a probability." />
        <Score
          label="Plate detection"
          value={a.plate_detector_confidence != null ? percent(a.plate_detector_confidence) : '—'}
          hint="Mean plate-detector score of the plates that were read. A model score, not a probability."
        />
        <Score
          label="OCR"
          value={a.plate_confidence != null ? percent(a.plate_confidence) : '—'}
          hint="Mean OCR score of the frames that agree with the reading. A model score, not a probability."
        />
        <Score
          label="Multi-frame agreement"
          value={a.plate_agreement != null ? percent(a.plate_agreement) : '—'}
          hint="Share of the frames' vote won by the least agreed character. Not a probability that the plate is right."
        />
      </div>
      <button type="button" onClick={toggle} className="mt-2 inline-flex items-center gap-1 text-[12px] font-medium text-brand-strong hover:underline">
        {open ? <ChevronDown className="size-3.5" /> : <ChevronRight className="size-3.5" />} Each frame&apos;s reading{a.plate_reads ? ` (${a.plate_reads})` : ''}
      </button>
      {open && (
        <div className="mt-1.5 space-y-1">
          {error && <p className="text-danger">Could not load the frame readings.</p>}
          {!reads && !error && <p className="text-muted">Loading…</p>}
          {reads && reads.length === 0 && <p className="text-muted">No per-frame readings were stored (analysed before they were kept).</p>}
          {reads?.map((r) => (
            <div key={r.id} className={cn('flex items-center gap-2 rounded px-1 py-1', r.used ? 'bg-canvas' : 'opacity-70')}>
              <ReadImage read={r} />
              <div className="min-w-0 flex-1">
                <div className="font-mono text-[12px] text-ink">
                  {clock(r.seconds)} · <span className="font-semibold">{r.text ?? (r.raw || '—')}</span>
                  {r.text && r.raw && r.text !== r.raw.replace(/[^A-Za-z0-9]/g, '').toUpperCase() && <span className="text-muted"> (OCR: {r.raw})</span>}
                </div>
                <div className="text-[11px] text-muted">
                  OCR {percent(r.ocr_confidence)} · plate {percent(r.detector_confidence)}
                  {r.sharpness != null && ` · sharpness ${Math.round(r.sharpness)}`}
                  {r.variant && ` · ${OCR_VARIANT[r.variant] ?? r.variant}`}
                  {r.used === false && ' · not combined'}
                  {!r.text && ' · no valid registration'}
                </div>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
