import { Bot, FileText, Film, Send, ShieldCheck, UserRound } from 'lucide-react'
import { Fragment, useEffect, useRef, useState, type ReactNode } from 'react'
import { Link } from 'react-router'
import { Spinner } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Badge, Card, Textarea } from '@/components/ui/primitives'
import { useCase } from '@/features/cases/CaseLayout'
import { MatchPlayer } from '@/features/videoIntel/MatchPlayer'
import { api, errorMessage } from '@/lib/api'
import { cn } from '@/lib/utils'
import type { AssistantAnswer, AssistantSource } from '@/types/api'

type Turn = { role: 'user'; content: string } | ({ role: 'assistant'; content: string } & Omit<AssistantAnswer, 'answer'>) | { role: 'error'; content: string }

/** Ask KATHAN: questions about this case, answered from its records with every fact linked to its source. */
export function AskKathanTab() {
  const { caseData: c } = useCase()
  const [turns, setTurns] = useState<Turn[]>([])
  const [question, setQuestion] = useState('')
  const [busy, setBusy] = useState(false)
  const [video, setVideo] = useState<AssistantSource | null>(null)
  const end = useRef<HTMLDivElement>(null)
  useEffect(() => end.current?.scrollIntoView({ behavior: 'smooth', block: 'end' }), [turns, busy])

  const someone = c.persons.find((p) => p.role !== 'complainant')?.name ?? c.persons[0]?.name
  const suggestions = [
    'How many chairs are in the videos?',
    'When does a laptop appear, and who was with it?',
    ...(someone ? [`What does ${someone} say happened?`, `Was ${someone} seen in the CCTV?`] : []),
    'Are there any contradictions between the statements and the evidence?',
  ]

  const ask = async (q: string) => {
    q = q.trim()
    if (!q || busy) return
    const history = turns.filter((t) => t.role !== 'error').map((t) => ({ role: t.role, content: t.content }))
    setTurns((t) => [...t, { role: 'user', content: q }])
    setQuestion('')
    setBusy(true)
    try {
      const { data } = await api.post<AssistantAnswer>(`/cases/${c.id}/assistant`, { question: q, history })
      const { answer, ...rest } = data
      setTurns((t) => [...t, { role: 'assistant', content: answer, ...rest }])
    } catch (e) {
      setTurns((t) => [...t, { role: 'error', content: errorMessage(e) }])
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-3">
      <Card className="flex min-h-[32rem] flex-col">
        <div className="flex items-start gap-3 border-b border-line px-5 py-4">
          <span className="flex size-9 shrink-0 items-center justify-center rounded-full bg-brand-soft text-brand">
            <Bot className="size-5" />
          </span>
          <div className="min-w-0">
            <h2 className="text-base font-semibold text-ink">Ask KATHAN</h2>
            <p className="text-xs text-muted">
              Answers come only from this case's statements, evidence and analysed videos. Every fact links to its source: check it before relying on it.
            </p>
          </div>
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto px-5 py-4" aria-live="polite">
          {turns.length === 0 && (
            <div className="py-6 text-center">
              <p className="text-[13px] text-ink-2">Ask about people, statements, objects in the videos, times or contradictions. For example:</p>
              <div className="mt-3 flex flex-wrap justify-center gap-2">
                {suggestions.map((s) => (
                  <button key={s} type="button" onClick={() => void ask(s)} className="rounded-full border border-line bg-surface px-3 py-1.5 text-[13px] text-ink-2 hover:border-brand hover:text-ink">
                    {s}
                  </button>
                ))}
              </div>
            </div>
          )}
          {turns.map((t, i) =>
            t.role === 'user' ? (
              <div key={i} className="flex justify-end">
                <p className="max-w-[80%] whitespace-pre-wrap rounded-2xl rounded-br-sm bg-brand px-3.5 py-2 text-[14px] text-white">{t.content}</p>
              </div>
            ) : t.role === 'error' ? (
              <p key={i} className="rounded-md border border-danger/30 bg-danger-soft px-3 py-2 text-[13px] text-danger">{t.content}</p>
            ) : (
              <Answer key={i} turn={t} caseId={c.id} onVideo={setVideo} />
            ),
          )}
          {busy && (
            <p className="flex items-center gap-2 text-[13px] text-muted">
              <Spinner /> Looking it up in the case…
            </p>
          )}
          <div ref={end} />
        </div>

        <form
          className="flex items-end gap-2 border-t border-line px-5 py-3"
          onSubmit={(e) => {
            e.preventDefault()
            void ask(question)
          }}
        >
          <Textarea
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault()
                void ask(question)
              }
            }}
            rows={1}
            maxLength={1000}
            placeholder="Ask a question about this case…"
            aria-label="Question"
            className="min-h-10 flex-1 resize-none"
          />
          <Button type="submit" disabled={busy || !question.trim()} aria-label="Send">
            <Send /> Ask
          </Button>
        </form>
      </Card>
      <p className="flex items-start gap-1.5 px-1 text-xs text-muted">
        <ShieldCheck className="mt-0.5 size-3.5 shrink-0" />
        Videos, photos and faces never leave KATHAN. When an AI provider is set up, the text results of KATHAN's own lookups are sent to it to word the
        answer. Counts and times are worked out by KATHAN, not by the AI. Each question and answer is recorded in the case's Activity.
      </p>
      {video && video.evidence_id && video.appearance_id && (
        <MatchPlayer
          evidenceId={video.evidence_id}
          appearanceId={video.appearance_id}
          faceId={video.face_id ?? undefined}
          startAt={Math.max(0, (video.seconds ?? 0) - 2)}
          title={video.label}
          label={video.label}
          tone="match"
          notice="Opened from an Ask KATHAN answer."
          tz={c.timezone}
          onClose={() => setVideo(null)}
        />
      )}
    </div>
  )
}

function Answer({ turn, caseId, onVideo }: { turn: Extract<Turn, { role: 'assistant' }>; caseId: string; onVideo: (s: AssistantSource) => void }) {
  const byRef = new Map(turn.sources.map((s) => [s.ref, s]))
  // "[S1]" and "[S1, S2]" in the text become numbered links to the sources listed below the answer.
  const parts: ReactNode[] = turn.content.split(/(\[S\d+(?:\s*,\s*S\d+)*\])/g).map((part, i) => {
    const refs = part.match(/^\[(S\d+(?:\s*,\s*S\d+)*)\]$/)?.[1].split(/\s*,\s*/)
    if (!refs) return <Fragment key={i}>{part}</Fragment>
    return (
      <Fragment key={i}>
        {refs.map((r) => {
          const s = byRef.get(r)
          return s ? <SourceChip key={r} s={s} caseId={caseId} onVideo={onVideo} compact /> : null
        })}
      </Fragment>
    )
  })
  return (
    <div className="flex gap-2.5">
      <span className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-full bg-brand-soft text-brand">
        <Bot className="size-4" />
      </span>
      <div className="min-w-0 flex-1 space-y-2">
        <div className="whitespace-pre-wrap rounded-2xl rounded-tl-sm border border-line bg-surface px-3.5 py-2.5 text-[14px] leading-relaxed text-ink">{parts}</div>
        {turn.sources.length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            {turn.sources.map((s) => (
              <SourceChip key={s.ref} s={s} caseId={caseId} onVideo={onVideo} />
            ))}
          </div>
        )}
        <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-faint">
          <Badge className="bg-subtle text-muted">{turn.method === 'rules' ? 'Built-in rules · nothing sent to an AI' : `Worded by ${turn.method.replace('llm:', '')}`}</Badge>
          {turn.lookups.length > 0 && <span>Lookups: {[...new Set(turn.lookups)].map((l) => l.replace(/_/g, ' ')).join(', ')}</span>}
          {turn.warnings.map((w) => (
            <span key={w} className="text-warn">{w}</span>
          ))}
        </div>
      </div>
    </div>
  )
}

const SOURCE_ICON = { video: Film, claim: FileText, statement: FileText, evidence: FileText } as const

function SourceChip({ s, caseId, onVideo, compact }: { s: AssistantSource; caseId: string; onVideo: (s: AssistantSource) => void; compact?: boolean }) {
  const Icon = SOURCE_ICON[s.kind] ?? UserRound
  const n = s.ref.slice(1)
  const cls = cn(
    'inline-flex items-center gap-1 rounded-md border border-brand/30 bg-brand-soft font-medium text-brand-strong hover:border-brand',
    compact ? 'mx-0.5 px-1 align-baseline text-[11px] leading-4' : 'max-w-full px-2 py-1 text-xs',
  )
  const inner = compact ? (
    <span title={s.label}>{n}</span>
  ) : (
    <>
      <span className="tabular">{n}</span>
      <Icon className="size-3 shrink-0" />
      <span className="truncate">{s.label}</span>
    </>
  )
  if (s.kind === 'video') {
    return (
      <button type="button" className={cls} onClick={() => onVideo(s)} title={`Play: ${s.label}`}>
        {inner}
      </button>
    )
  }
  const to =
    s.kind === 'evidence' ? `/cases/${caseId}/evidence?item=${s.evidence_id}`
    : `/cases/${caseId}/statements?id=${s.statement_id}`
  return (
    <Link to={to} className={cls} title={s.label}>
      {inner}
    </Link>
  )
}
