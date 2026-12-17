import { Archive, Search } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { EmptyState, ErrorState, LoadingBlock, PageHeader } from '@/components/common'
import { Card, Input, NativeSelect } from '@/components/ui/primitives'
import { useCase } from '@/features/cases/CaseLayout'
import { useApi } from '@/hooks/useApi'
import { atLeast } from '@/lib/access'
import { api } from '@/lib/api'
import { CATEGORY_LABEL } from '@/lib/labels'
import type { CaseSummary, EvidenceItem } from '@/types/api'
import { CATEGORIES, EvidenceSheet, EvidenceTable, UploadEvidenceDialog } from './components'

function Filters({ q, setQ, category, setCategory, children }: { q: string; setQ: (v: string) => void; category: string; setCategory: (v: string) => void; children?: ReactNode }) {
  return (
    <div className="mb-4 flex flex-wrap gap-2">
      <div className="relative w-full max-w-sm">
        <Search className="pointer-events-none absolute left-3 top-2.5 size-4 text-faint" />
        <Input className="pl-9" placeholder="Search title, file name, code or source" value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      <NativeSelect className="w-48" value={category} onChange={(e) => setCategory(e.target.value)} aria-label="Category">
        <option value="">All categories</option>
        {CATEGORIES.map((c) => (
          <option key={c} value={c}>
            {CATEGORY_LABEL[c]}
          </option>
        ))}
      </NativeSelect>
      {children}
    </div>
  )
}

export function EvidenceVaultPage() {
  const [q, setQ] = useState('')
  const [category, setCategory] = useState('')
  const [caseId, setCaseId] = useState('')
  const [open, setOpen] = useState<EvidenceItem | null>(null)
  const cases = useApi(() => api.get<CaseSummary[]>('/cases').then((r) => r.data))
  const { data, error, loading, reload } = useApi(
    () => api.get<EvidenceItem[]>('/evidence', { params: { q: q || undefined, category: category || undefined, case_id: caseId || undefined } }).then((r) => r.data),
    [q, category, caseId],
  )
  const tzFor = (id: string) => cases.data?.find((c) => c.id === id)?.timezone ?? 'UTC'
  return (
    <>
      <PageHeader
        title="Evidence Vault"
        description="Uploaded evidence from your cases. Originals are preserved and hashed; parsed records keep a link to their source row."
        actions={<UploadEvidenceDialog onUploaded={reload} />}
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
      {data && data.length === 0 && <EmptyState icon={Archive} title="No evidence found">Upload GPS, call, Wi-Fi, device-activity or CCTV records.</EmptyState>}
      {data && data.length > 0 && (
        <Card className="scroll-thin overflow-x-auto">
          <EvidenceTable items={data} tz={(i) => tzFor(i.case_id)} showCase onOpen={setOpen} />
        </Card>
      )}
      <EvidenceSheet itemId={open?.id ?? null} tz={open ? tzFor(open.case_id) : 'UTC'} onClose={() => setOpen(null)} />
    </>
  )
}

export function EvidenceTab() {
  const { caseData: c, reloadCase } = useCase()
  const [q, setQ] = useState('')
  const [category, setCategory] = useState('')
  const [open, setOpen] = useState<string | null>(null)
  const { data, error, loading, reload } = useApi(
    () => api.get<EvidenceItem[]>(`/cases/${c.id}/evidence`, { params: { q: q || undefined, category: category || undefined } }).then((r) => r.data),
    [c.id, q, category],
  )
  return (
    <div>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <p className="text-[13px] text-muted">Imported digital records. These are source data, kept separate from any system interpretation.</p>
        {atLeast(c, 'analyst') && (
          <UploadEvidenceDialog
            caseId={c.id}
            tz={c.timezone}
            onUploaded={() => {
              void reload()
              void reloadCase()
            }}
          />
        )}
      </div>
      <Filters q={q} setQ={setQ} category={category} setCategory={setCategory} />
      {error && <ErrorState message={error} onRetry={reload} />}
      {loading && !data && <LoadingBlock />}
      {data && data.length === 0 && <EmptyState icon={Archive} title="No evidence in this case">Upload CSV or JSON records to correlate them with claims.</EmptyState>}
      {data && data.length > 0 && (
        <Card className="scroll-thin overflow-x-auto">
          <EvidenceTable items={data} tz={c.timezone} onOpen={(i) => setOpen(i.id)} />
        </Card>
      )}
      <EvidenceSheet itemId={open} tz={c.timezone} onClose={() => setOpen(null)} />
    </div>
  )
}
