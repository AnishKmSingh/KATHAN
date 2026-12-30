import { Eye, EyeOff, SkipBack } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { ErrorState } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent } from '@/components/ui/dialog'
import { useApi } from '@/hooks/useApi'
import { api } from '@/lib/api'
import { formatDateTime } from '@/lib/format'
import { clock, pictureRect } from '@/lib/videoIntel'
import type { AppearanceTrack, TrackBox } from '@/types/api'

/** Green for a match worth looking at, amber for a weak one: the colour must not make a weak score look strong. */
const MATCH_TONE = { match: '#16a34a', weak: '#d97706' } as const

/** The box nearest to `t`, if one was analysed close enough to it (never left on screen after the person has gone). */
function boxAt(boxes: TrackBox[], t: number, tolerance: number): TrackBox | null {
  let lo = 0
  let hi = boxes.length - 1
  while (lo < hi) {
    const mid = (lo + hi) >> 1
    if (boxes[mid].seconds < t) lo = mid + 1
    else hi = mid
  }
  let best: TrackBox | null = null
  for (const b of [boxes[lo - 1], boxes[lo]]) if (b && Math.abs(b.seconds - t) <= tolerance && (!best || Math.abs(b.seconds - t) < Math.abs(best.seconds - t))) best = b
  return best
}

/**
 * Plays the original video with the matched person outlined in each analysed frame. Used by Find in CCTV
 * (face) and by the clothing matches. The video file is not changed: the box is drawn over it in the browser.
 */
export function MatchPlayer({
  evidenceId,
  appearanceId,
  otherAppearanceId,
  faceId,
  startAt,
  title,
  description,
  label,
  tone,
  notice,
  recordingStart,
  tz,
  onClose,
}: {
  evidenceId: string
  appearanceId: string
  /** A second tracked person to outline too, e.g. the other person in a meeting or collision. */
  otherAppearanceId?: string
  faceId?: number
  startAt: number
  title: string
  description?: string
  /** Written above the box, e.g. "Possible match: Samriddh · 0.71". Two people: each box is named by its track number. */
  label: string
  tone: keyof typeof MATCH_TONE
  notice: string
  recordingStart?: string | null
  tz: string
  onClose: () => void
}) {
  const link = useApi(() => api.post<{ token: string }>(`/evidence/${evidenceId}/media-link`).then((r) => r.data), [evidenceId])
  const track = useApi(
    () => api.get<AppearanceTrack>(`/video/appearances/${appearanceId}/track`, { params: { face_id: faceId } }).then((r) => r.data),
    [appearanceId, faceId],
  )
  const other = useApi(
    () => (otherAppearanceId ? api.get<AppearanceTrack>(`/video/appearances/${otherAppearanceId}/track`).then((r) => r.data) : Promise.resolve(null)),
    [otherAppearanceId],
  )
  const src = link.data ? `${api.defaults.baseURL}/evidence/${evidenceId}/media?token=${encodeURIComponent(link.data.token)}` : null
  const videoRef = useRef<HTMLVideoElement>(null)
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const [failed, setFailed] = useState(false)
  const [show, setShow] = useState(true)
  const [now, setNow] = useState(startAt)
  const [visible, setVisible] = useState(false)
  const color = MATCH_TONE[tone]

  const draw = useCallback(() => {
    const v = videoRef.current
    const c = canvasRef.current
    const t = track.data
    if (!v || !c) return
    const w = v.clientWidth
    const h = v.clientHeight
    const ratio = window.devicePixelRatio || 1
    if (c.width !== Math.round(w * ratio) || c.height !== Math.round(h * ratio)) {
      c.width = Math.round(w * ratio)
      c.height = Math.round(h * ratio)
    }
    const ctx = c.getContext('2d')
    if (!ctx) return
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0)
    ctx.clearRect(0, 0, w, h)
    const o = other.data
    const b = t ? boxAt(t.boxes, v.currentTime, t.tolerance) : null
    const ob = o ? boxAt(o.boxes, v.currentTime, o.tolerance) : null
    setVisible((prev) => (prev === !!(b || ob) ? prev : !!(b || ob)))
    if (!show || !t) return
    const rect = pictureRect(w, h, t.width || v.videoWidth, t.height || v.videoHeight)
    const place = ([x1, y1, x2, y2]: number[]) => [rect.x + x1 * rect.scale, rect.y + y1 * rect.scale, (x2 - x1) * rect.scale, (y2 - y1) * rect.scale]
    const outline = (box: number[], text: string) => {
      const [x, y, bw, bh] = place(box)
      // A soft glow behind the box so it stands out on light and dark footage.
      ctx.save()
      ctx.shadowColor = color
      ctx.shadowBlur = 12
      ctx.lineWidth = 3
      ctx.strokeStyle = color
      ctx.strokeRect(x, y, bw, bh)
      ctx.restore()
      // Corner brackets.
      const k = Math.min(18, bw / 3, bh / 3)
      ctx.lineWidth = 5
      ctx.strokeStyle = color
      for (const [cx, cy, dx, dy] of [[x, y, 1, 1], [x + bw, y, -1, 1], [x, y + bh, 1, -1], [x + bw, y + bh, -1, -1]]) {
        ctx.beginPath()
        ctx.moveTo(cx, cy + dy * k)
        ctx.lineTo(cx, cy)
        ctx.lineTo(cx + dx * k, cy)
        ctx.stroke()
      }
      ctx.font = '600 12px ui-sans-serif, system-ui, sans-serif'
      const tw = ctx.measureText(text).width + 10
      const ly = y >= 20 ? y - 20 : y + bh
      ctx.fillStyle = color
      ctx.fillRect(x - 1.5, ly, tw, 20)
      ctx.fillStyle = '#fff'
      ctx.fillText(text, x + 3.5, ly + 14)
    }
    if (b) outline(b.box, o ? `Person ${t.number}` : label)
    if (o && ob) outline(ob.box, `Person ${o.number}`)
    // The face that was compared, at the moment it was taken from.
    if (b && t.face && Math.abs(t.face.seconds - v.currentTime) <= Math.max(t.tolerance, 0.5)) {
      const [fx, fy, fw, fh] = place(t.face.box)
      ctx.setLineDash([5, 3])
      ctx.lineWidth = 2
      ctx.strokeStyle = '#fff'
      ctx.strokeRect(fx, fy, fw, fh)
      ctx.setLineDash([])
    }
  }, [color, label, other.data, show, track.data])

  useEffect(() => {
    let raf = 0
    const loop = () => {
      draw()
      const v = videoRef.current
      if (v) setNow((prev) => (Math.abs(prev - v.currentTime) > 0.05 ? v.currentTime : prev))
      raf = requestAnimationFrame(loop)
    }
    raf = requestAnimationFrame(loop)
    return () => cancelAnimationFrame(raf)
  }, [draw])

  const seek = (t: number) => {
    const v = videoRef.current
    if (!v) return
    v.currentTime = Math.max(0, t)
    void v.play().catch(() => undefined)
  }
  const recorded = recordingStart ? new Date(new Date(recordingStart).getTime() + now * 1000).toISOString() : null
  const t = track.data

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent wide title={title} description={description}>
        {(link.error || track.error) && <ErrorState message={link.error ?? track.error ?? ''} />}
        {failed && <p className="mb-2 text-[13px] text-danger">This video could not be played in the browser.</p>}
        <div className="relative overflow-hidden rounded bg-ink">
          {src && (
            <video
              ref={videoRef}
              src={src}
              controls
              autoPlay
              muted
              playsInline
              className="block w-full bg-ink"
              onLoadedMetadata={() => {
                if (videoRef.current) videoRef.current.currentTime = startAt
              }}
              onError={() => setFailed(true)}
            />
          )}
          <canvas ref={canvasRef} className="pointer-events-none absolute inset-0 size-full" />
        </div>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          {t && (
            <Button size="sm" variant="secondary" onClick={() => seek(t.start_seconds)}>
              <SkipBack /> When this person first appears
            </Button>
          )}
          <Button size="sm" variant="ghost" onClick={() => setShow((s) => !s)}>
            {show ? <EyeOff /> : <Eye />} {show ? 'Hide box' : 'Show box'}
          </Button>
          <span className="flex items-center gap-1.5 text-xs text-ink-2">
            <span className="size-2.5 rounded-sm border-2" style={{ borderColor: color }} />
            {visible ? (otherAppearanceId ? 'Outlined: the two tracked people this result is about' : 'Outlined: the person this result is about') : t ? `Not in view now (in view ${clock(t.start_seconds)} – ${clock(t.end_seconds)})` : 'Loading boxes…'}
          </span>
          <span className="ml-auto text-right font-mono text-xs text-ink-2 tabular">
            {clock(now)} <span className="text-faint">video time</span>
            {recorded && <span className="block text-muted">{formatDateTime(recorded, tz, { seconds: true })} recorded</span>}
          </span>
        </div>
        <p className="mt-2 text-xs text-muted">
          The box is drawn by KATHAN over the original video, which is not changed. It marks who the result is about, not who the person is.
          {t?.face ? ' The dashed white box is the face that was compared.' : ''} {notice}
        </p>
      </DialogContent>
    </Dialog>
  )
}
