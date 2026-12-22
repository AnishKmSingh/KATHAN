import { useSearchParams } from 'react-router'
import { Archive, Search, Upload } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { EmptyState, ErrorState, LoadingBlock, PageHeader } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Input, NativeSelect } from '@/components/ui/primitives'
import { useCase } from '@/features/cases/CaseLayout'
import { useApi } from '@/hooks/useApi'
import { atLeast } from '@/lib/access'
import { api } from '@/lib/api'
import { EVIDENCE_GROUPS, groupOf, type EvidenceGroupId } from '@/lib/evidenceGroups'
import type { CaseSummary, EvidenceItem } from '@/types/api'
import { EvidenceSheet, UploadEvidenceDialog } from './components'
import { EvidenceEditor, type EditorMode } from './EvidenceEditor'
import { EvidenceGroups } from './EvidenceGroups'

function Filters({ q, setQ, category, setCategory, children }: { q: string; setQ: (v: string) => void; category: string; setCategory: (v: string) => void; children?: ReactNode }) {
  return (
    <div className="mb-4 flex flex-wrap gap-2">
      <div className="relative w-full max-w-sm">
        <Search className="pointer-events-none absolute left-3 top-2.5 size-4 text-faint" />
        <Input className="pl-9" placeholder="Search title, file name, code or source" value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      <NativeSelect className="w-56" value={category} onChange={(e) => setCategory(e.target.value)} aria-label="Category">
        <option value="">All categories</option>
        {EVIDENCE_GROUPS.map((g) => (
          <option key={g.id} value={g.id}>
            {g.label}
          </option>
        ))}
      </NativeSelect>
      {children}
    </div>
  )
}

/** The Edit button of an item opens the editor directly, without the side panel. */
function useRowEditor(tz: (item: EvidenceItem) => string, onSaved: () => void) {
  const [state, setState] = useState<{ item: EvidenceItem; mode: EditorMode } | null>(null)
  return {
    editing: (item: EvidenceItem) => setState({ item, mode: 'edit' }),
    editor: state && (
      <EvidenceEditor item={state.item} tz={tz(state.item)} mode={state.mode} onMode={(mode) => setState({ ...state, mode })} onClose={() => setState(null)} onSaved={onSaved} />
    ),
  }
}

/** A search without a match. Categories without files stay listed otherwise, so files can be added to them. */
const nothing = (items: EvidenceItem[], q: string, category: string) => !!q.trim() && !items.some((i) => !category || groupOf(i) === category)

export function EvidenceVaultPage() {
  const [q, setQ] = useState('')
  const [category, setCategory] = useState('')
  const [caseId, setCaseId] = useState('')
  const [open, setOpen] = useState<EvidenceItem | null>(null)
  const [uploading, setUploading] = useState<string | null>(null)
  const [reveal, setReveal] = useState<{ group: EvidenceGroupId } | null>(null)
  const cases = useApi(() => api.get<CaseSummary[]>('/cases').then((r) => r.data))
  const { data, error, loading, reload } = useApi(
    () => api.get<EvidenceItem[]>('/evidence', { params: { q: q || undefined, case_id: caseId || undefined } }).then((r) => r.data),
    [q, caseId],
  )
  const tzFor = (id: string) => cases.data?.find((c) => c.id === id)?.timezone ?? 'UTC'
  const { editing, editor } = useRowEditor((i) => tzFor(i.case_id), () => void reload())
  const canReview = (item: EvidenceItem) => !!cases.data?.some(
    (c) => c.id === item.case_id && c.my_role === 'owner' && c.status !== 'archived',
  )
  const canEdit = (i: EvidenceItem) => {
    const c = cases.data?.find((x) => x.id === i.case_id)
    return !!c && atLeast(c, 'analyst')
  }
  // The filtered case is preselected for an upload, if this investigator may add to it.
  const uploadCase = cases.data?.some((c) => c.id === caseId && atLeast(c, 'analyst')) ? caseId : ''
  return (
    <>
      <PageHeader
        title="Evidence Vault"
        description="Uploaded evidence from your cases. Originals are preserved and hashed; parsed records keep a link to their source row."
        actions={
          <Button onClick={() => setUploading('gps')}>
            <Upload /> Upload evidence
          </Button>
        }
      />
      <Filters q={q} setQ={setQ} category={category} setCategory={setCategory}>
        <NativeSelect className="w-60" value={caseId} onChange={(e) => setCaseId(e.target.value)} aria-label="Case">
          <option value="">All cases</option>
          {(cases.data ?? []).map((c) => (
            <option key={c.id} value={c.id}>
              {c.case_number} — {c.title}
            </option>
          ))}
        </NativeSelect>
      </Filters>
      {error && <ErrorState message={error} onRetry={reload} />}
      {loading && !data && <LoadingBlock />}
      {data && nothing(data, q, category) && <EmptyState icon={Archive} title="No evidence found">Nothing matches these filters. Try another search, category or case.</EmptyState>}
      {data && !nothing(data, q, category) && (
        <EvidenceGroups
          items={data}
          only={category}
          searching={!!q.trim()}
          reveal={reveal}
          canUpload={(cases.data ?? []).some((c) => atLeast(c, 'analyst'))}
          onUpload={setUploading}
          tz={(i) => tzFor(i.case_id)}
          showCase
          canReview={canReview}
          onReviewed={reload}
          onOpen={setOpen}
          canEdit={canEdit}
          onEdit={editing}
        />
      )}
      {uploading && (
        <UploadEvidenceDialog
          defaultCaseId={uploadCase}
          category={uploading}
          onClose={() => setUploading(null)}
          onUploaded={(item) => {
            setReveal({ group: groupOf(item) })
            void reload()
          }}
        />
      )}
      <EvidenceSheet
        itemId={open?.id ?? null}
        tz={open ? tzFor(open.case_id) : 'UTC'}
        onClose={() => setOpen(null)}
        canEdit={!!open && canEdit(open)}
        reviewCaseId={open && canReview(open) ? open.case_id : undefined}
        onChanged={reload}
      />
      {editor}
    </>
  )
}

export function EvidenceTab() {
  const { caseData: c, reloadCase } = useCase()
  const [q, setQ] = useState('')
  const [category, setCategory] = useState('')
  const [params, setParams] = useSearchParams()
  const open = params.get('item')
  const setOpen = (id: string | null) => {
    const next = new URLSearchParams(params)
    if (id) next.set('item', id)
    else next.delete('item')
    setParams(next, { replace: true })
  }
  const [uploading, setUploading] = useState<string | null>(null)
  const [reveal, setReveal] = useState<{ group: EvidenceGroupId } | null>(null)
  const canEdit = atLeast(c, 'analyst')
  const canReview = canEdit && c.my_role === 'owner'
  const { data, error, loading, reload } = useApi(
    () => api.get<EvidenceItem[]>(`/cases/${c.id}/evidence`, { params: { q: q || undefined } }).then((r) => r.data),
    [c.id, q],
  )
  const changed = () => {
    void reload()
    void reloadCase()
  }
  const { editing, editor } = useRowEditor(() => c.timezone, changed)
  return (
    <div>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <p className="text-[13px] text-muted">Imported digital records. These are source data, kept separate from any system interpretation.</p>
        {canEdit && (
          <Button onClick={() => setUploading('gps')}>
            <Upload /> Upload evidence
          </Button>
        )}
      </div>
      <Filters q={q} setQ={setQ} category={category} setCategory={setCategory} />
      {error && <ErrorState message={error} onRetry={reload} />}
      {loading && !data && <LoadingBlock />}
      {data && nothing(data, q, category) && <EmptyState icon={Archive} title="No evidence found">Nothing in this case matches. Try another search or category.</EmptyState>}
      {data && !nothing(data, q, category) && (
        <EvidenceGroups
          items={data}
          only={category}
          searching={!!q.trim()}
          reveal={reveal}
          canReview={() => canReview}
          onReviewed={changed}
          canUpload={canEdit}
          onUpload={setUploading}
          tz={c.timezone}
          onOpen={(i) => setOpen(i.id)}
          canEdit={() => canEdit}
          onEdit={canEdit ? editing : undefined}
        />
      )}
      {uploading && (
        <UploadEvidenceDialog
          caseId={c.id}
          needsReview={c.my_role === 'editor'}
          tz={c.timezone}
          category={uploading}
          onClose={() => setUploading(null)}
          onUploaded={(item) => {
            setReveal({ group: groupOf(item) })
            changed()
          }}
        />
      )}
      <EvidenceSheet key={open} itemId={open} reviewCaseId={canReview ? c.id : undefined} tz={c.timezone} onClose={() => setOpen(null)} canEdit={canEdit} onChanged={changed} />
      {editor}
    </div>
  )
}
