import { Bot, FileText, Film, MessageSquare, Plus, Send, ShieldCheck, Trash2, UserRound } from 'lucide-react'
import { Fragment, useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router'
import { toast } from 'sonner'
import { LoadingBlock, Spinner } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Badge, Card, Textarea } from '@/components/ui/primitives'
import { useCase } from '@/features/cases/CaseLayout'
import { MatchPlayer } from '@/features/videoIntel/MatchPlayer'
import { useApi } from '@/hooks/useApi'
import { api, errorMessage } from '@/lib/api'
import { formatDateTime } from '@/lib/format'
import { cn } from '@/lib/utils'
import type { AssistantAnswer, AssistantConversation, AssistantConversationDetail, AssistantMessage, AssistantSource } from '@/types/api'

type Turn = { role: 'user'; content: string } | ({ role: 'assistant'; content: string } & Omit<AssistantAnswer, 'answer' | 'conversation_id' | 'message_id'>) | { role: 'error'; content: string }

/** The chat to reopen when coming back to this tab, per case. Only an ID: the messages are on the server. */
const lastChatKey = (caseId: string) => `kathan.ask.${caseId}`

function toTurn(m: AssistantMessage): Turn {
  return m.role === 'user'
    ? { role: 'user', content: m.content }
    : { role: 'assistant', content: m.content, sources: m.sources, method: m.method ?? 'rules', lookups: m.lookups, warnings: m.warnings, sent_to_ai: m.sent_to_ai }
}

/** Ask KATHAN: questions about this case, answered from its records with every fact linked to its source. Chats are saved. */
export function AskKathanTab() {
  const { caseData: c } = useCase()
  const [params, setParams] = useSearchParams()
  const chatId = params.get('chat') ?? localStorage.getItem(lastChatKey(c.id))
  const [turns, setTurns] = useState<Turn[]>([])
  const [loadedId, setLoadedId] = useState<string | null>(null) // the chat whose messages `turns` holds
  const [loadingChat, setLoadingChat] = useState(false)
  const [question, setQuestion] = useState('')
  const [busy, setBusy] = useState(false)
  const [video, setVideo] = useState<AssistantSource | null>(null)
  const chats = useApi(() => api.get<AssistantConversation[]>(`/cases/${c.id}/assistant/conversations`).then((r) => r.data), [c.id])
  const end = useRef<HTMLDivElement>(null)
  useEffect(() => {
    end.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [turns, busy])

  const open = useCallback(
    (id: string | null) => {
      if (id) localStorage.setItem(lastChatKey(c.id), id)
      else localStorage.removeItem(lastChatKey(c.id))
      setParams((p) => {
        if (id) p.set('chat', id)
        else p.delete('chat')
        return p
      }, { replace: true })
    },
    [c.id, setParams],
  )

  // Load the saved messages of the chosen chat (coming back to the tab, a reload, or picking another chat).
  useEffect(() => {
    if (!chatId) {
      // "New chat" from a saved chat. A new chat that is still waiting for its first answer has no ID yet: keep it.
      if (loadedId) {
        setTurns([])
        setLoadedId(null)
      }
      return
    }
    if (chatId === loadedId) return
    let stale = false
    setLoadingChat(true)
    api
      .get<AssistantConversationDetail>(`/cases/${c.id}/assistant/conversations/${chatId}`)
      .then((r) => {
        if (stale) return
        setTurns(r.data.items.map(toTurn))
        setLoadedId(chatId)
      })
      .catch(() => {
        if (!stale) open(null) // deleted, or not this person's chat: start a new one
      })
      .finally(() => !stale && setLoadingChat(false))
    return () => {
      stale = true
    }
  }, [c.id, chatId, loadedId, open])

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
    setTurns((t) => [...t, { role: 'user', content: q }])
    setQuestion('')
    setBusy(true)
    try {
      const { data } = await api.post<AssistantAnswer>(`/cases/${c.id}/assistant`, { question: q, conversation_id: loadedId })
      const { answer, conversation_id, message_id: _, ...rest } = data
      setTurns((t) => [...t, { role: 'assistant', content: answer, ...rest }])
      setLoadedId(conversation_id)
      open(conversation_id)
      void chats.reload()
    } catch (e) {
      setTurns((t) => [...t, { role: 'error', content: errorMessage(e) }])
    } finally {
      setBusy(false)
    }
  }

  const remove = async (chat: AssistantConversation) => {
    if (!window.confirm(`Delete the chat “${chat.title}”? The questions and answers stay in the case's Activity log.`)) return
    try {
      await api.delete(`/cases/${c.id}/assistant/conversations/${chat.id}`)
      if (chat.id === loadedId) open(null)
      void chats.reload()
    } catch (e) {
      toast.error(errorMessage(e))
    }
  }

  return (
    <div className="space-y-3">
      <div className="grid gap-3 lg:grid-cols-[16rem_minmax(0,1fr)]">
        <Card className="flex max-h-[40rem] flex-col p-2">
          <Button size="sm" className="mb-2 w-full" onClick={() => open(null)} disabled={busy}>
            <Plus /> New chat
          </Button>
          <p className="px-2 pb-1 text-[11px] font-semibold uppercase tracking-wide text-faint">Your chats in this case</p>
          <div className="scroll-thin min-h-0 flex-1 overflow-y-auto">
            {chats.loading && !chats.data && <LoadingBlock rows={3} />}
            {chats.data?.length === 0 && <p className="px-2 py-1 text-xs text-muted">No saved chats yet. Ask a question to start one.</p>}
            <ul className="space-y-0.5">
              {chats.data?.map((chat) => (
                <li key={chat.id} className="group relative">
                  <button
                    type="button"
                    onClick={() => open(chat.id)}
                    disabled={busy}
                    className={cn(
                      'flex w-full items-start gap-2 rounded-md px-2 py-1.5 pr-7 text-left text-[13px]',
                      chat.id === chatId ? 'bg-brand-soft text-brand-strong' : 'text-ink-2 hover:bg-subtle',
                    )}
                  >
                    <MessageSquare className="mt-0.5 size-3.5 shrink-0" />
                    <span className="min-w-0">
                      <span className="block truncate font-medium">{chat.title}</span>
                      <span className="block text-[11px] text-faint">{formatDateTime(chat.updated_at, c.timezone)}</span>
                    </span>
                  </button>
                  <button
                    type="button"
                    aria-label={`Delete chat ${chat.title}`}
                    title="Delete chat"
                    onClick={() => void remove(chat)}
                    className="absolute right-1 top-1.5 rounded p-1 text-faint opacity-0 hover:bg-danger-soft hover:text-danger focus:opacity-100 group-hover:opacity-100"
                  >
                    <Trash2 className="size-3.5" />
                  </button>
                </li>
              ))}
            </ul>
          </div>
        </Card>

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
            {loadingChat && turns.length === 0 && <LoadingBlock rows={3} />}
            {!loadingChat && turns.length === 0 && (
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
              placeholder={loadedId ? 'Ask a follow-up question…' : 'Ask a question about this case…'}
              aria-label="Question"
              className="min-h-10 flex-1 resize-none"
            />
            <Button type="submit" disabled={busy || loadingChat || !question.trim()} aria-label="Send">
              <Send /> Ask
            </Button>
          </form>
        </Card>
      </div>
      <p className="flex items-start gap-1.5 px-1 text-xs text-muted">
        <ShieldCheck className="mt-0.5 size-3.5 shrink-0" />
        Your chats are saved and only you can see them. Videos, photos and faces never leave KATHAN. When an AI provider is set up, the text results of
        KATHAN's own lookups are sent to it to word the answer. Counts and times are worked out by KATHAN, not by the AI. Each question and answer is
        also recorded in the case's Activity.
      </p>
      {video && video.evidence_id && video.appearance_id && (
        <MatchPlayer
          evidenceId={video.evidence_id}
          appearanceId={video.appearance_id}
          otherAppearanceId={video.other_appearance_id ?? undefined}
          faceId={video.face_id ?? undefined}
          startAt={Math.max(0, (video.seconds ?? 0) - 2)}
          title={video.label}
          label={video.label}
          tone="match"
          notice={
            video.other_appearance_id
              ? 'Opened from an Ask KATHAN answer. Starts 2 s before the two people are closest. Boxes that overlap can also mean one person standing behind the other: watch the moment to decide.'
              : 'Opened from an Ask KATHAN answer.'
          }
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
