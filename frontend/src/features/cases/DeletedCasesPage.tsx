import { RotateCcw, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'
import { EmptyState, ErrorState, LoadingBlock, PageHeader } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/primitives'
import { useAction, useApi } from '@/hooks/useApi'
import { api, errorMessage } from '@/lib/api'
import { count, formatDate } from '@/lib/format'
import { DELETION_REASON } from '@/lib/labels'
import type { DeletedCase } from '@/types/api'
import { DeleteCaseDialog } from './CaseDeletion'

export function DeletedCasesPage() {
  const { data, error, loading, reload } = useApi(() => api.get<DeletedCase[]>('/cases/deleted').then((r) => r.data))
  const [openedAt] = useState(() => Date.now())
  const [erasing, setErasing] = useState<DeletedCase | null>(null)
  const { busy, run } = useAction()

  const restore = (c: DeletedCase) =>
    run(async () => {
      try {
        await api.post(`/cases/${c.id}/restore`)
        toast.success(`${c.case_number} restored to Cases`)
      } catch (e) {
        toast.error(errorMessage(e))
      }
      await reload()
    })

  return (
    <>
      <PageHeader
        crumbs={[{ label: 'Cases', to: '/cases' }, { label: 'Deleted cases' }]}
        title="Deleted cases"
        description="Cases you deleted. You can restore them, and after 30 days you can delete them permanently. Nothing is erased automatically."
      />
      {error && <ErrorState message={error} onRetry={reload} />}
      {loading && !data && <LoadingBlock rows={3} />}
      {data && data.length === 0 && (
        <EmptyState icon={Trash2} title="No deleted cases">
          When you delete a solved or on-hold case, it is kept here so that you can restore it.
        </EmptyState>
      )}
      {data && data.length > 0 && (
        <Card>
          <ul className="divide-y divide-line">
            {data.map((c) => {
              const canErase = new Date(c.erasable_from).getTime() <= openedAt
              return (
                <li key={c.id} className="flex flex-wrap items-center justify-between gap-4 px-4 py-4">
                  <div className="min-w-0 flex-1 basis-72">
                    <p className="font-mono text-xs text-muted">{c.case_number}</p>
                    <p className="mt-0.5 font-semibold text-ink">{c.title}</p>
                    <p className="mt-1 text-[13px] text-ink-2">
                      Deleted {formatDate(c.deleted_at, c.timezone)} · {DELETION_REASON[c.deletion_reason] ?? c.deletion_reason}
                      {c.deletion_note && ` · “${c.deletion_note}”`}
                    </p>
                    <p className="mt-0.5 text-[13px] text-muted">
                      {count(c.stats.statements, 'statement')} · {count(c.stats.evidence_items, 'evidence item')} · {count(c.stats.claims, 'claim')} · {count(c.stats.reports, 'report')}
                    </p>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    {!canErase && <span className="text-[13px] text-muted">Permanent deletion from {formatDate(c.erasable_from, c.timezone)}</span>}
                    <Button size="sm" variant="secondary" disabled={busy} onClick={() => void restore(c)}>
                      <RotateCcw /> Restore
                    </Button>
                    {canErase && (
                      <Button size="sm" variant="danger" onClick={() => setErasing(c)}>
                        <Trash2 /> Delete permanently
                      </Button>
                    )}
                  </div>
                </li>
              )
            })}
          </ul>
        </Card>
      )}
      {erasing && (
        <DeleteCaseDialog
          c={erasing}
          mode="erase"
          open
          onOpenChange={(o) => !o && setErasing(null)}
          onDone={() => {
            setErasing(null)
            void reload()
          }}
        />
      )}
    </>
  )
}
