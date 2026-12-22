import { Check, Pencil, Plus, RotateCcw, Search, X } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Spinner } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogFooter } from '@/components/ui/dialog'
import { Badge, Field, Input, NativeSelect, Textarea } from '@/components/ui/primitives'
import { api } from '@/lib/api'
import { formatDate } from '@/lib/format'
import { cn } from '@/lib/utils'
import type { Claim, EvidenceGap, FollowUpTask, GapsOverview, TaskStatus } from '@/types/api'

/** Runs a change that returns the new overview; shows errors; resolves true on success. */
export type Mutate = (request: () => Promise<{ data: GapsOverview }>, success?: string) => Promise<boolean>

const TASK_STATUS: Record<TaskStatus, { label: string; tone: string }> = {
  ai_suggested: { label: 'AI suggested', tone: 'bg-ai-soft text-ai' },
  approved: { label: 'Approved', tone: 'bg-ok-soft text-ok' },
  in_progress: { label: 'In progress', tone: 'bg-info-soft text-info' },
  done: { label: 'Done', tone: 'bg-subtle text-ink-2' },
  rejected: { label: 'Rejected', tone: 'bg-subtle text-muted line-through' },
}

export function TaskStatusChip({ status }: { status: TaskStatus }) {
  return <Badge className={TASK_STATUS[status].tone}>{TASK_STATUS[status].label}</Badge>
}

/** Asks for a reason (required) or an optional note before an action. */
export function NoteDialog({
  open,
  onOpenChange,
  title,
  description,
  required,
  confirm,
  onConfirm,
}: {
  open: boolean
  onOpenChange: (o: boolean) => void
  title: string
  description?: string
  required: boolean
  confirm: string
  onConfirm: (note: string) => Promise<boolean>
}) {
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    const ok = await onConfirm(note.trim())
    setBusy(false)
    if (ok) {
      setNote('')
      onOpenChange(false)
    }
  }
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title={title} description={description}>
        <form onSubmit={(e) => void submit(e)}>
          <Field label={required ? 'Reason (required, kept in the history)' : 'Note (optional, kept in the history)'}>
            <Textarea rows={3} value={note} onChange={(e) => setNote(e.target.value)} required={required} maxLength={1000} autoFocus />
          </Field>
          <DialogFooter>
            <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={busy || (required && !note.trim())}>
              {busy && <Spinner />} {confirm}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

const PRIORITY_OPTIONS = [
  ['high', 'High'],
  ['medium', 'Medium'],
  ['low', 'Low'],
] as const

/** Edit an existing gap, or add one manually (with optional linked claims). */
export function GapFormDialog({
  open,
  onOpenChange,
  gap,
  claims,
  onSave,
}: {
  open: boolean
  onOpenChange: (o: boolean) => void
  gap?: EvidenceGap
  claims?: Claim[]
  onSave: (body: Record<string, unknown>) => Promise<boolean>
}) {
  const initial = {
    title: gap?.title ?? '',
    description: gap?.description ?? '',
    reason: gap?.reason ?? '',
    priority: gap?.priority ?? 'high',
    suggested_evidence: gap?.suggested_evidence ?? '',
  }
  const [form, setForm] = useState(initial)
  const [picked, setPicked] = useState<string[]>([])
  const [q, setQ] = useState('')
  const [busy, setBusy] = useState(false)
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [k]: e.target.value }))
  const shown = (claims ?? []).filter((c) => !q || `${c.claim_code} ${c.speaker} ${c.normalized_claim}`.toLowerCase().includes(q.toLowerCase()))

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    const body = gap
      ? Object.fromEntries(Object.entries(form).filter(([k, v]) => v !== initial[k as keyof typeof initial]))
      : { ...form, claim_ids: picked }
    const ok = Object.keys(body).length === 0 ? true : await onSave(body)
    setBusy(false)
    if (ok) {
      onOpenChange(false)
      if (!gap) {
        setForm(initial)
        setPicked([])
      }
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        wide
        title={gap ? `Edit ${gap.gap_code}` : 'Add gap manually'}
        description={
          gap
            ? 'Editing does not approve the gap. The old and new values are kept in its history.'
            : 'A gap you add starts as Open. The AI then suggests follow-up tasks for you to review.'
        }
      >
        <form onSubmit={(e) => void submit(e)} className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-[minmax(0,1fr)_160px]">
            <Field label="Title">
              <Input required minLength={3} maxLength={255} value={form.title} onChange={set('title')} placeholder="e.g. No call records for 98xxxxxx01 on 18 December" />
            </Field>
            <Field label="Priority">
              <NativeSelect value={form.priority} onChange={set('priority')}>
                {PRIORITY_OPTIONS.map(([v, l]) => (
                  <option key={v} value={v}>
                    {l}
                  </option>
                ))}
              </NativeSelect>
            </Field>
          </div>
          <Field label="Why this gap was identified">
            <Textarea required rows={3} value={form.reason} onChange={set('reason')} />
          </Field>
          <Field label="What is missing and why it matters">
            <Textarea required rows={3} value={form.description} onChange={set('description')} />
          </Field>
          <Field label="Suggested evidence (optional)">
            <Textarea rows={2} value={form.suggested_evidence} onChange={set('suggested_evidence')} />
          </Field>
          {!gap && claims && (
            <div>
              <p className="mb-1.5 text-[13px] font-medium text-ink-2">Linked claims (optional) · {picked.length} selected</p>
              <div className="relative mb-2">
                <Search className="absolute top-2.5 left-2.5 size-4 text-faint" />
                <Input className="pl-8" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search claims" />
              </div>
              <div className="scroll-thin max-h-48 space-y-1 overflow-y-auto rounded-md border border-line p-2">
                {shown.length === 0 && <p className="px-1 text-xs text-muted">No claims match.</p>}
                {shown.map((c) => (
                  <label key={c.id} className="flex cursor-pointer gap-2 rounded px-1 py-1 text-[13px] hover:bg-subtle">
                    <input
                      type="checkbox"
                      className="mt-0.5"
                      checked={picked.includes(c.id)}
                      onChange={(e) => setPicked((p) => (e.target.checked ? [...p, c.id] : p.filter((x) => x !== c.id)))}
                    />
                    <span>
                      <span className="font-mono text-[11.5px] text-muted">{c.claim_code}</span> · {c.speaker}: {c.normalized_claim}
                    </span>
                  </label>
                ))}
              </div>
            </div>
          )}
          <DialogFooter>
            <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={busy}>
              {busy && <Spinner />} {gap ? 'Save changes' : 'Add gap'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

function TaskEditDialog({ open, onOpenChange, task, onSave }: { open: boolean; onOpenChange: (o: boolean) => void; task: FollowUpTask; onSave: (body: Record<string, unknown>) => Promise<boolean> }) {
  const [form, setForm] = useState({ title: task.title, description: task.description, steps: task.steps.join('\n'), evidence_to_collect: task.evidence_to_collect })
  const [busy, setBusy] = useState(false)
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [k]: e.target.value }))
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    const ok = await onSave({ ...form, steps: form.steps.split('\n').map((s) => s.trim()).filter(Boolean) })
    setBusy(false)
    if (ok) onOpenChange(false)
  }
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent wide title={`Edit ${task.task_code}`} description="Editing does not approve the task. The old and new values are kept in the history.">
        <form onSubmit={(e) => void submit(e)} className="space-y-4">
          <Field label="Title">
            <Input required minLength={3} maxLength={255} value={form.title} onChange={set('title')} />
          </Field>
          <Field label="Description">
            <Textarea rows={2} value={form.description} onChange={set('description')} />
          </Field>
          <Field label="Steps (one per line)">
            <Textarea required rows={5} value={form.steps} onChange={set('steps')} />
          </Field>
          <Field label="Evidence to collect">
            <Textarea rows={2} value={form.evidence_to_collect} onChange={set('evidence_to_collect')} />
          </Field>
          <DialogFooter>
            <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={busy}>
              {busy && <Spinner />} Save changes
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

export function TaskCard({
  task,
  canEdit,
  gapOpen,
  assignees,
  today,
  mutate,
}: {
  task: FollowUpTask
  canEdit: boolean
  gapOpen: boolean
  assignees: GapsOverview['assignees']
  today: string
  mutate: Mutate
}) {
  const [dialog, setDialog] = useState<'edit' | 'reject' | null>(null)
  const review = (action: string, note = '') => mutate(() => api.post<GapsOverview>(`/tasks/${task.id}/review`, { action, note }))
  const patch = (body: Record<string, unknown>, success?: string) =>
    mutate(() => api.patch<GapsOverview>(`/tasks/${task.id}`, body), success)
  const planned = task.status === 'approved' || task.status === 'in_progress' || task.status === 'done'
  const inactive = task.status === 'rejected'

  return (
    <div className={cn('rounded-lg border border-line px-4 py-3', inactive && 'opacity-70')}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <p className="text-[14px] font-semibold text-ink">
          <span className="font-mono text-[12px] text-muted">{task.task_code}</span> · {task.title}
        </p>
        <TaskStatusChip status={task.status} />
      </div>
      {task.description && <p className="mt-1 text-[13px] text-ink-2">{task.description}</p>}
      <ol className="mt-2 list-decimal space-y-0.5 pl-5 text-[13px] text-ink">
        {task.steps.map((s, i) => (
          <li key={i}>{s}</li>
        ))}
      </ol>
      {task.evidence_to_collect && (
        <p className="mt-2 text-[13px] text-ink-2">
          <span className="font-medium text-ink">Evidence to collect:</span> {task.evidence_to_collect}
        </p>
      )}
      {task.claims.length > 0 && <p className="mt-1 text-xs text-muted">Related claims: {task.claims.map((c) => c.claim_code).join(', ')}</p>}

      {planned && (
        <div className="mt-3 grid gap-3 border-t border-line pt-3 sm:grid-cols-3">
          <Field label="Assigned to">
            <NativeSelect disabled={!canEdit} value={task.assigned_to_id ?? ''} onChange={(e) => void patch({ assigned_to_id: e.target.value || null }, 'Assignment saved')}>
              <option value="">Unassigned</option>
              {task.assigned_to_id && !assignees.some((a) => a.id === task.assigned_to_id) && <option value={task.assigned_to_id}>{task.assigned_to_name ?? 'Unknown'}</option>}
              {assignees.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name} ({a.role})
                </option>
              ))}
            </NativeSelect>
          </Field>
          <Field label="Due date">
            <Input type="date" disabled={!canEdit} min={today} value={task.due_date ?? ''} onChange={(e) => void patch({ due_date: e.target.value || null }, 'Due date saved')} />
          </Field>
          <Field label="Status">
            <NativeSelect disabled={!canEdit} value={task.status} onChange={(e) => void patch({ status: e.target.value }, 'Status saved')}>
              <option value="approved">Approved</option>
              <option value="in_progress">In progress</option>
              <option value="done">Done</option>
            </NativeSelect>
          </Field>
          {task.status === 'done' && (
            <p className="text-xs text-muted sm:col-span-3">Completing the task does not resolve the gap. An investigator decides that after reviewing the new evidence.</p>
          )}
        </div>
      )}

      {canEdit && (
        <div className="mt-3 flex flex-wrap gap-2">
          {task.status === 'ai_suggested' && (
            <Button size="xs" disabled={!gapOpen} title={gapOpen ? undefined : 'Approve the gap first'} onClick={() => void review('approve')}>
              <Check /> Approve
            </Button>
          )}
          {!inactive && task.status !== 'done' && (
            <Button size="xs" variant="secondary" onClick={() => setDialog('edit')}>
              <Pencil /> Edit
            </Button>
          )}
          {(task.status === 'ai_suggested' || task.status === 'approved') && (
            <Button size="xs" variant="ghost" onClick={() => setDialog('reject')}>
              <X /> Reject
            </Button>
          )}
          {inactive && (
            <Button size="xs" variant="secondary" onClick={() => void review('restore')}>
              <RotateCcw /> Restore
            </Button>
          )}
        </div>
      )}
      {dialog === 'edit' && <TaskEditDialog open onOpenChange={(o) => !o && setDialog(null)} task={task} onSave={(b) => patch(b, 'Task updated')} />}
      <NoteDialog
        open={dialog === 'reject'}
        onOpenChange={(o) => !o && setDialog(null)}
        title={`Reject ${task.task_code}`}
        required
        confirm="Reject task"
        onConfirm={(note) => review('reject', note)}
      />
    </div>
  )
}

export function TasksTable({ tasks, onOpenGap }: { tasks: FollowUpTask[]; onOpenGap: (gapId: string) => void }) {
  const waiting = tasks.filter((t) => t.status === 'ai_suggested').length
  return (
    <div className="mt-6">
      <div className="mb-2 flex items-center justify-between">
        <p className="text-[15px] font-semibold text-ink">All follow-up tasks ({tasks.length})</p>
        {waiting > 0 && <p className="text-xs text-muted">{waiting} awaiting approval</p>}
      </div>
      <div className="scroll-thin overflow-x-auto rounded-lg border border-line bg-surface">
        <table className="w-full min-w-[820px] text-left text-[13px]">
          <thead className="border-b border-line bg-canvas/60 text-xs text-muted">
            <tr>
              {['Task', 'What to do', 'Gap', 'Assigned to', 'Due', 'Status'].map((h) => (
                <th key={h} className="px-3 py-2 font-medium">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {tasks.map((t) => (
              <tr key={t.id} className="border-b border-line last:border-0">
                <td className="px-3 py-2 font-mono text-xs font-semibold text-ink">{t.task_code}</td>
                <td className="px-3 py-2 text-ink">{t.title}</td>
                <td className="px-3 py-2">
                  <button className="font-mono text-xs text-brand underline underline-offset-2" onClick={() => onOpenGap(t.gap_id)}>
                    {t.gap_code}
                  </button>
                </td>
                <td className={cn('px-3 py-2', t.assigned_to_name ? 'text-ink' : 'text-muted')}>{t.assigned_to_name ?? 'Unassigned'}</td>
                <td className={cn('px-3 py-2', t.due_date ? 'text-ink' : 'text-muted')}>{t.due_date ? formatDate(t.due_date) : 'Not set'}</td>
                <td className="px-3 py-2">
                  <TaskStatusChip status={t.status} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

export function AddGapButton({ onClick }: { onClick: () => void }) {
  return (
    <Button variant="secondary" onClick={onClick}>
      <Plus /> Add gap manually
    </Button>
  )
}
