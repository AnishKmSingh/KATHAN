import { Archive, RotateCcw } from 'lucide-react'
import { toast } from 'sonner'
import { Spinner } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogFooter } from '@/components/ui/dialog'
import { useAction } from '@/hooks/useApi'
import { api, errorMessage } from '@/lib/api'
import type { CaseSummary } from '@/types/api'

/** Asks before moving a solved case to Archived cases. Nothing is removed. */
export function ArchiveCaseDialog({ c, open, onOpenChange, onDone }: { c: CaseSummary; open: boolean; onOpenChange: (o: boolean) => void; onDone: () => void }) {
  const { busy, run } = useAction()
  const archive = () =>
    run(async () => {
      try {
        await api.post(`/cases/${c.id}/archive`, { confirm: true })
        toast.success(`${c.case_number} moved to Archived cases`)
        onOpenChange(false)
        onDone()
      } catch (e) {
        toast.error(errorMessage(e))
      }
    })
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title="Archive this case?">
        <div className="rounded-md border border-line bg-canvas px-3.5 py-3">
          <p className="text-sm font-semibold text-ink">{c.title}</p>
          <p className="mt-0.5 font-mono text-xs text-muted">{c.case_number}</p>
        </div>
        <div className="mt-4 space-y-2 text-[13.5px] leading-relaxed text-ink-2">
          <p>The case moves out of your active cases and into Archived cases.</p>
          <p>
            Every record is preserved: statements, evidence, analysis, findings, timeline, Evidence Map, reports and audit history. The case can be read but not changed until it is restored.
          </p>
        </div>
        <DialogFooter>
          <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button disabled={busy} onClick={() => void archive()}>
            {busy ? <Spinner /> : <Archive />} Archive case
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

export function RestoreCaseButton({ c, onDone }: { c: CaseSummary; onDone: () => void }) {
  const { busy, run } = useAction()
  const restore = () =>
    run(async () => {
      try {
        await api.post(`/cases/${c.id}/restore`)
        toast.success(`${c.case_number} restored to Cases as a solved case`)
        onDone()
      } catch (e) {
        toast.error(errorMessage(e))
      }
    })
  return (
    <Button size="sm" variant="secondary" disabled={busy} onClick={() => void restore()}>
      {busy ? <Spinner /> : <RotateCcw />} Restore case
    </Button>
  )
}
