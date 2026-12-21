import { ChevronRight, Upload } from 'lucide-react'
import { useState } from 'react'
import { CategoryIcon } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Badge, Card } from '@/components/ui/primitives'
import { EVIDENCE_GROUPS, groupEvidence, groupStatus, hasRecords, type EvidenceGroupId } from '@/lib/evidenceGroups'
import { cn } from '@/lib/utils'
import type { EvidenceItem } from '@/types/api'
import { EvidenceTable } from './components'

/** By case, then evidence ID: Footage 01, 02, 03. */
const byCode = (a: EvidenceItem, b: EvidenceItem) =>
  (a.case_number ?? '').localeCompare(b.case_number ?? '') || a.evidence_code.localeCompare(b.evidence_code, undefined, { numeric: true })

/** Evidence by category. Each category opens to its individual items. */
export function EvidenceGroups({
  items,
  only,
  searching,
  reveal,
  canUpload,
  onUpload,
  ...table
}: {
  items: EvidenceItem[]
  /** Show just this category. */
  only: string
  searching: boolean
  /** A new value opens this category, even if it was closed by hand, so a file just added is visible. */
  reveal: { group: EvidenceGroupId } | null
  canUpload: boolean
  onUpload: (category: string) => void
} & Omit<React.ComponentProps<typeof EvidenceTable>, 'items'>) {
  // Closed while browsing, open while filtering so matches are visible. Clicks are remembered for each.
  const [browse, setBrowse] = useState<Partial<Record<EvidenceGroupId, boolean>>>({})
  const [filtered, setFiltered] = useState<Partial<Record<EvidenceGroupId, boolean>>>({})
  const filtering = searching || !!only
  const [choices, setChoices] = filtering ? [filtered, setFiltered] : [browse, setBrowse]

  const [revealed, setRevealed] = useState(reveal)
  if (reveal !== revealed) {
    setRevealed(reveal)
    if (reveal) setChoices((c) => ({ ...c, [reveal.group]: true }))
  }

  const grouped = groupEvidence([...items].sort(byCode))
  const shown = EVIDENCE_GROUPS.filter((g) => (!only || g.id === only) && (!searching || grouped[g.id].length > 0))
  const withFiles = shown.filter((g) => grouped[g.id].length > 0)
  const isOpen = (id: EvidenceGroupId) => grouped[id].length > 0 && (choices[id] ?? filtering)
  const allOpen = withFiles.length > 0 && withFiles.every((g) => isOpen(g.id))
  const total = withFiles.reduce((n, g) => n + grouped[g.id].length, 0)

  return (
    <section aria-label="Evidence by category">
      <div className="mb-2 flex min-h-7 items-center justify-between gap-3 text-xs text-muted">
        <span role="status">
          {total} {total === 1 ? 'file' : 'files'} {searching ? 'found ' : ''}in {withFiles.length} {withFiles.length === 1 ? 'category' : 'categories'}
        </span>
        {withFiles.length > 1 && (
          <Button size="xs" variant="ghost" onClick={() => setChoices(Object.fromEntries(EVIDENCE_GROUPS.map((g) => [g.id, !allOpen])))}>
            {allOpen ? 'Collapse all' : 'Expand all'}
          </Button>
        )}
      </div>
      <div className="space-y-2">
        {shown.map((g) => {
          const files = grouped[g.id]
          const open = isOpen(g.id)
          const empty = files.length === 0
          const status = groupStatus(files)
          const records = files.some(hasRecords) ? files.reduce((n, i) => n + i.record_count, 0) : null
          return (
            <Card key={g.id} className={cn('overflow-hidden', empty && 'shadow-none')} data-group={g.id}>
              <div className={cn('flex items-center gap-2 pr-3', !empty && 'hover:bg-canvas')}>
                <h3 className="min-w-0 flex-1">
                  <button
                    type="button"
                    disabled={empty}
                    aria-expanded={open}
                    aria-controls={`evidence-group-${g.id}`}
                    onClick={() => setChoices((c) => ({ ...c, [g.id]: !open }))}
                    className="flex w-full items-center gap-3 rounded-lg px-3 py-2.5 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-brand-ring"
                  >
                    <ChevronRight className={cn('size-4 shrink-0 text-faint transition-transform', open && 'rotate-90', empty && 'invisible')} />
                    <span className={cn('shrink-0 rounded-md p-2', empty ? 'bg-subtle text-faint' : 'bg-brand-soft text-brand')}>
                      <CategoryIcon category={g.id} />
                    </span>
                    <span className="flex min-w-0 flex-1 flex-col gap-1 sm:flex-row sm:items-center sm:justify-between sm:gap-3">
                      <span className="min-w-0">
                        <span className="flex items-center gap-2">
                          <span className={cn('text-sm font-semibold', empty ? 'text-muted' : 'text-ink')}>{g.label}</span>
                          <Badge className="bg-subtle tabular text-ink-2">
                            {files.length}
                            <span className="sr-only"> {files.length === 1 ? 'file' : 'files'}</span>
                          </Badge>
                        </span>
                        <span className="hidden text-xs font-normal text-muted sm:block">{g.hint}</span>
                      </span>
                      <span className="flex shrink-0 items-center gap-3">
                        {records !== null && (
                          <span className="text-xs tabular text-muted">
                            {records.toLocaleString()} {records === 1 ? 'record' : 'records'}
                          </span>
                        )}
                        {status && <Badge className={status.tone}>{status.label}</Badge>}
                      </span>
                    </span>
                  </button>
                </h3>
                {canUpload && (
                  <Button size="sm" variant="ghost" className="shrink-0 text-brand" aria-label={`Upload evidence to ${g.label}`} title={`Upload to ${g.label}`} onClick={() => onUpload(g.upload)}>
                    <Upload /> <span className="hidden md:inline">Upload evidence</span>
                  </Button>
                )}
              </div>
              <div id={`evidence-group-${g.id}`} hidden={!open} className="border-t border-line">
                {open && <EvidenceTable items={files} {...table} />}
              </div>
            </Card>
          )
        })}
      </div>
    </section>
  )
}
