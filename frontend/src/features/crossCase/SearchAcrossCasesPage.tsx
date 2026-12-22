import { Clock, Layers, Search, ShieldCheck, UserRound, UserSearch, X } from 'lucide-react'
import { useEffect, useState, type FormEvent } from 'react'
import { useSearchParams } from 'react-router'
import { EmptyState, ErrorState, LoadingBlock, Spinner } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Badge, Card } from '@/components/ui/primitives'
import { useApi } from '@/hooks/useApi'
import { api } from '@/lib/api'
import { FACE_NOTE, SEARCH_KINDS } from '@/lib/crossCase'
import { cn } from '@/lib/utils'
import type { CrossCaseEntity, CrossCaseKind, CrossCaseSearch } from '@/types/api'
import { ActivityTab, EvidenceLinksTab, FaceNotice, MethodTabs, PhotoPicker } from './parts'
import { CaseList, EntityCard, ProfileTab } from './profile'

const TABS = [
  { id: 'profile', label: 'Cross-Case Profile', icon: UserRound },
  { id: 'evidence', label: 'Evidence Links', icon: Layers },
  { id: 'activity', label: 'Activity Trail', icon: Clock },
] as const

const isKind = (v: string | null): v is CrossCaseKind => SEARCH_KINDS.some((k) => k.id === v)

/** Find the same person, phone number, device ID or identifier in several of the investigator's cases. */
export function SearchAcrossCasesPage() {
  const [params, setParams] = useSearchParams()
  const kind: CrossCaseKind = isKind(params.get('kind')) ? (params.get('kind') as CrossCaseKind) : 'person'
  const q = params.get('q') ?? ''
  const [text, setText] = useState(kind === 'face' ? '' : q)
  const [tab, setTab] = useState<(typeof TABS)[number]['id']>('profile')

  // Searched on submit only: every search is recorded in the investigator's audit log.
  const result = useApi(() => (q ? api.get<CrossCaseSearch>('/cross-case/search', { params: { kind, q } }).then((r) => r.data) : Promise.resolve(null)), [kind, q])
  const entities = result.data?.entities ?? []
  const selected = entities.find((e) => e.key === params.get('key')) ?? entities[0] ?? null

  const go = (next: Record<string, string>) => setParams(next, { replace: false })
  const choose = (k: CrossCaseKind) => {
    if (k === kind) return
    setText('')
    go({ kind: k })
  }
  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (text.trim()) go({ kind, q: text.trim() })
  }
  const open = (entity: CrossCaseEntity) => {
    setTab('profile')
    go({ kind, q, key: entity.key })
  }
  const decided = (entity: CrossCaseEntity) =>
    result.setData((r) => (r ? { ...r, entities: r.entities.map((e) => (e.key === entity.key ? entity : e)) } : r))
  const method = SEARCH_KINDS.find((k) => k.id === kind)!

  const [jump, setJump] = useState<string | null>(null)
  const details = (caseId: string) => {
    setTab('evidence')
    setJump(caseId)
  }
  useEffect(() => {
    if (tab === 'evidence' && jump) document.getElementById(`match-${jump}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }, [tab, jump])

  const profile = selected && (
    <Card className="overflow-hidden lg:sticky lg:top-4">
      <div role="tablist" aria-label="Profile" className="scroll-thin flex overflow-x-auto border-b border-line px-2">
        {TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            role="tab"
            aria-selected={tab === t.id}
            onClick={() => setTab(t.id)}
            className={cn(
              '-mb-px flex flex-1 shrink-0 items-center justify-center gap-2 whitespace-nowrap border-b-2 px-3 py-3.5 text-[13.5px] font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-brand-ring',
              tab === t.id ? 'border-brand text-brand-strong' : 'border-transparent text-ink-2 hover:text-ink',
            )}
          >
            <t.icon className="size-4" /> {t.label}
          </button>
        ))}
      </div>
      <div className="scroll-thin p-4 sm:p-5 lg:max-h-[calc(100vh-6rem)] lg:overflow-y-auto">
        {tab === 'profile' && <ProfileTab entity={selected} query={q} onDecided={decided} />}
        {tab === 'evidence' && <EvidenceLinksTab entity={selected} />}
        {tab === 'activity' && <ActivityTab entity={selected} query={q} />}
      </div>
    </Card>
  )

  return (
    <>
      <div className="mb-6">
        <h1 className="flex flex-wrap items-center gap-3 text-[28px] font-semibold leading-tight tracking-[-0.02em] text-ink">
          <Search className="size-8 text-brand" strokeWidth={2.5} /> Search Across Cases
          <Badge className="bg-brand-soft px-2 text-brand-strong">Beta</Badge>
        </h1>
        <p className="mt-1.5 text-sm text-ink-2 sm:ml-11">Find common people, devices, phone numbers or faces across all accessible investigations.</p>
      </div>
      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1.08fr)_minmax(0,1fr)]">
        <div className="min-w-0 space-y-5">
          <MethodTabs value={kind} onChange={choose} />
          {kind === 'face' ? (
            <div className="space-y-3">
              <PhotoPicker selected={q} onPick={(id) => go({ kind: 'face', q: id })} />
              {!q && <FaceNotice notes={[FACE_NOTE]} />}
            </div>
          ) : (
            <form onSubmit={submit} className="flex gap-2">
              <div className="relative flex-1">
                <method.icon className="pointer-events-none absolute left-3.5 top-3.5 size-4 text-ink-2" />
                <input
                  className="h-12 w-full rounded-xl border border-line-strong bg-surface pl-10 pr-10 text-[15px] text-ink shadow-card placeholder:text-faint focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-ring"
                  placeholder={method.placeholder}
                  value={text}
                  onChange={(e) => setText(e.target.value)}
                  maxLength={200}
                  aria-label={method.placeholder}
                />
                {text && (
                  <button type="button" onClick={() => setText('')} className="absolute right-2.5 top-3 rounded p-1 text-muted hover:bg-subtle hover:text-ink" aria-label="Clear">
                    <X className="size-4" />
                  </button>
                )}
              </div>
              <Button type="submit" className="h-12 rounded-xl bg-brand-strong px-5 text-[15px] hover:bg-brand" disabled={!text.trim() || (result.loading && !!q)}>
                {result.loading && q ? <Spinner /> : <Search />} Search
              </Button>
            </form>
          )}
          <p className="-mt-3 flex items-center gap-1.5 text-xs text-muted">
            <ShieldCheck className="size-3.5 text-brand" /> {method.hint} Only cases you have access to are searched.
          </p>
          {result.error && <ErrorState message={result.error} onRetry={result.reload} />}
          {!q && !result.error && (
            <EmptyState icon={UserSearch} title="Search your cases for a common link">
              Results show where a person or identifier appears, their recorded role in each case, why it matched, and the exact statement or evidence row. A match is a lead for human verification, never a conclusion.
            </EmptyState>
          )}
          {q && result.loading && !result.data && <LoadingBlock rows={3} />}
          {result.data && entities.length === 0 && (
            <EmptyState icon={UserSearch} title="No matches in your cases">
              Nothing in the cases you can open matches “{kind === 'face' ? 'this photograph' : q}”. Cases you have no access to are never searched.
            </EmptyState>
          )}
          {result.data && entities.length > 0 && (
            <>
              <p className="text-[15px] font-semibold text-ink">
                {entities.length} matching {entities.length === 1 ? 'entity' : 'entities'} found
              </p>
              {kind === 'face' && <FaceNotice notes={result.data.notes} />}
              <div className="space-y-3">
                {entities.map((e) => (
                  <EntityCard key={e.key} entity={e} selected={selected?.key === e.key} onOpen={() => open(e)} />
                ))}
              </div>
              {selected && <CaseList entity={selected} onDetails={details} />}
            </>
          )}
        </div>
        {profile}
      </div>
    </>
  )
}
