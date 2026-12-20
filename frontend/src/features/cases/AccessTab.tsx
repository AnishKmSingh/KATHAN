import { Crown, Lock, Trash2, UserRoundPlus } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { toast } from 'sonner'
import { ErrorState, LoadingBlock, Spinner, VerifiedBadge } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogFooter } from '@/components/ui/dialog'
import { Badge, Card, CardHeader, Field, Input, NativeSelect } from '@/components/ui/primitives'
import { useAuth } from '@/features/auth/AuthContext'
import { useAction, useApi } from '@/hooks/useApi'
import { ASSIGNABLE_ROLES, atLeast, ROLE_INFO } from '@/lib/access'
import { api, errorMessage } from '@/lib/api'
import { formatDate } from '@/lib/format'
import type { CaseDetail, CaseMember, CaseRole, CaseVisibility } from '@/types/api'
import { useCase } from './CaseLayout'
import { PasswordConfirmDialog } from './PasswordConfirmDialog'

function RoleOptions() {
  return ASSIGNABLE_ROLES.map((r) => (
    <option key={r} value={r}>
      {ROLE_INFO[r].label}
    </option>
  ))
}

function AddInvestigator({ caseId, onAdded }: { caseId: string; onAdded: () => Promise<void> }) {
  const [identifier, setIdentifier] = useState('')
  const [role, setRole] = useState<CaseRole>('viewer')
  const [error, setError] = useState<string | null>(null)
  const { busy, run } = useAction()
  const submit = (e: FormEvent) => {
    e.preventDefault()
    void run(async () => {
      setError(null)
      try {
        const { data } = await api.post<CaseMember>(`/cases/${caseId}/members`, { identifier, role })
        toast.success(`${data.full_name} now has ${ROLE_INFO[data.role].label} access`)
        setIdentifier('')
        await onAdded()
      } catch (err) {
        setError(errorMessage(err))
      }
    })
  }
  return (
    <form onSubmit={submit} className="border-b border-line p-4">
      <div className="flex flex-wrap items-end gap-3">
        <Field label="Email or Investigator ID" className="min-w-0 flex-1 basis-60">
          <Input required minLength={3} maxLength={255} value={identifier} onChange={(e) => setIdentifier(e.target.value)} placeholder="e.g. DIU-2041" autoComplete="off" />
        </Field>
        <Field label="Role" className="w-36">
          <NativeSelect value={role} onChange={(e) => setRole(e.target.value as CaseRole)}>
            <RoleOptions />
          </NativeSelect>
        </Field>
        <Button type="submit" disabled={busy}>
          {busy ? <Spinner /> : <UserRoundPlus />} Give access
        </Button>
      </div>
      <p className="mt-2 text-xs text-muted">{ROLE_INFO[role].description} The investigator must already have a KATHAN account.</p>
      {error && (
        <p role="alert" className="mt-3 rounded-md bg-danger-soft px-3.5 py-2.5 text-[13px] text-danger">
          {error}
        </p>
      )}
    </form>
  )
}

const VISIBILITY: Record<CaseVisibility, { label: string; description: string }> = {
  private: { label: 'Private', description: 'Only the people listed below can open this case.' },
  verified: { label: 'All verified investigators', description: 'Every verified investigator can also open this case and read everything in it, but not change it.' },
}

function Visibility({ c, owner, onChanged }: { c: CaseDetail; owner: boolean; onChanged: () => Promise<void> }) {
  const [next, setNext] = useState<CaseVisibility | null>(null)
  const { busy, run } = useAction()
  const save = () =>
    run(async () => {
      try {
        await api.post(`/cases/${c.id}/visibility`, { visibility: next, confirm: true })
        toast.success(next === 'verified' ? 'Shared with all verified investigators' : 'The case is private again')
      } catch (e) {
        toast.error(errorMessage(e))
      }
      setNext(null)
      await onChanged()
    })
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-b border-line p-4">
      <div className="min-w-0 flex-1 basis-56">
        <p className="text-sm font-semibold text-ink">Who can open this case</p>
        <p className="mt-0.5 text-xs text-muted">{VISIBILITY[c.visibility].description}</p>
      </div>
      {owner ? (
        <NativeSelect className="w-56" aria-label="Who can open this case" value={c.visibility} disabled={busy} onChange={(e) => setNext(e.target.value as CaseVisibility)}>
          {(['private', 'verified'] as const).map((v) => (
            <option key={v} value={v}>
              {VISIBILITY[v].label}
            </option>
          ))}
        </NativeSelect>
      ) : (
        <Badge className="bg-subtle text-ink-2">{VISIBILITY[c.visibility].label}</Badge>
      )}
      <Dialog open={!!next} onOpenChange={(o) => !o && setNext(null)}>
        <DialogContent title={next === 'private' ? 'Make this case private?' : 'Share with all verified investigators?'} description={`${c.title} · ${c.case_number}`}>
          {next === 'private' ? (
            <p className="text-[13.5px] leading-relaxed text-ink-2">Verified investigators who are not listed here will immediately lose access, including to videos they have open. The people listed keep theirs.</p>
          ) : (
            <div className="space-y-3 text-[13.5px] leading-relaxed text-ink-2">
              <p className="rounded-md bg-warn-soft px-3.5 py-2.5 text-warn">The details of victims and witnesses will become visible to every verified investigator: names, phone numbers, photographs, statements and recordings.</p>
              <p>They can read and download everything in the case, including evidence and reports, but cannot change anything. You can make the case private again at any time, but files already downloaded stay with them.</p>
            </div>
          )}
          <DialogFooter>
            <Button type="button" variant="ghost" onClick={() => setNext(null)}>
              Cancel
            </Button>
            <Button disabled={busy} onClick={() => void save()}>
              {busy && <Spinner />} {next === 'private' ? 'Make private' : 'Share case'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}

export function AccessTab() {
  const { caseData: c, reloadCase } = useCase()
  const { user } = useAuth()
  const { data, error, loading, reload } = useApi(() => api.get<CaseMember[]>(`/cases/${c.id}/members`).then((r) => r.data), [c.id])
  const [removing, setRemoving] = useState<CaseMember | null>(null)
  const [newOwner, setNewOwner] = useState<CaseMember | null>(null)
  const { busy, run } = useAction()
  const owner = atLeast(c, 'owner')

  const changeRole = (m: CaseMember, role: string) =>
    run(async () => {
      try {
        await api.patch(`/cases/${c.id}/members/${m.id}`, { role })
        toast.success(`${m.full_name} is now ${ROLE_INFO[role as CaseRole].label}`)
      } catch (e) {
        toast.error(errorMessage(e))
      }
      await reload()
    })

  const remove = (m: CaseMember) =>
    run(async () => {
      try {
        const { message } = (await api.delete<{ message: string }>(`/cases/${c.id}/members/${m.id}`)).data
        toast.success(message)
      } catch (e) {
        toast.error(errorMessage(e))
      }
      setRemoving(null)
      await reload()
    })

  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-6 lg:grid-cols-[minmax(0,1fr)_320px]">
      <Card className="self-start">
        <CardHeader
          title={owner ? 'Manage access' : 'People with access'}
          description={
            c.is_synthetic
              ? 'This fictional demonstration case is shared with every investigator.'
              : owner
                ? 'Choose who can open this case and what they can do.'
                : 'Only the owner of the case can change who has access.'
          }
        />
        {!c.is_synthetic && <Visibility c={c} owner={owner} onChanged={reloadCase} />}
        {owner && !c.is_synthetic && <AddInvestigator caseId={c.id} onAdded={reload} />}
        {error && <div className="p-4"><ErrorState message={error} onRetry={reload} /></div>}
        {loading && !data && <div className="p-4"><LoadingBlock rows={2} /></div>}
        {data && (
          <ul className="divide-y divide-line">
            {data.map((m) => {
              const editable = owner && m.role !== 'owner'
              return (
                <li key={m.id} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 px-4 py-3">
                  <div className="min-w-0 flex-1 basis-56">
                    <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm font-semibold text-ink">
                      {m.full_name} {m.is_verified && <VerifiedBadge />} {m.user_id === user?.id && <span className="font-normal text-muted">(you)</span>}
                    </p>
                    <p className="mt-0.5 break-words text-xs text-muted">
                      {[m.investigator_id, m.email].filter(Boolean).join(' · ')}
                      {m.role !== 'owner' && ` ${m.investigator_id || m.email ? '· ' : ''}Added ${formatDate(m.created_at, c.timezone)}${m.added_by_name ? ` by ${m.added_by_name}` : ''}`}
                    </p>
                  </div>
                  {editable ? (
                    <div className="flex items-center gap-1.5">
                      <NativeSelect className="w-32" value={m.role} disabled={busy} onChange={(e) => void changeRole(m, e.target.value)} aria-label={`Role of ${m.full_name}`}>
                        <RoleOptions />
                      </NativeSelect>
                      {!c.is_synthetic && (
                        <Button size="icon-sm" variant="ghost" disabled={busy} onClick={() => setNewOwner(m)} aria-label={`Make ${m.full_name} the owner`} title="Transfer ownership">
                          <Crown />
                        </Button>
                      )}
                      <Button size="icon-sm" variant="ghost" disabled={busy} onClick={() => setRemoving(m)} aria-label={`Remove ${m.full_name}`} title="Remove access">
                        <Trash2 />
                      </Button>
                    </div>
                  ) : (
                    <Badge className={ROLE_INFO[m.role].tone}>{ROLE_INFO[m.role].label}</Badge>
                  )}
                </li>
              )
            })}
          </ul>
        )}
      </Card>

      <Card className="self-start p-4">
        <p className="flex items-center gap-2 text-sm font-semibold text-ink">
          <Lock className="size-4 text-brand" /> What each role can do
        </p>
        <dl className="mt-3 space-y-3 text-[13px] leading-relaxed">
          {(['viewer', 'analyst', 'editor', 'owner'] as const).map((r) => (
            <div key={r}>
              <dt className="font-medium text-ink">
                {ROLE_INFO[r].label} {c.my_role === r && <span className="font-normal text-brand">· your role</span>}
              </dt>
              <dd className="text-muted">{ROLE_INFO[r].description}</dd>
            </div>
          ))}
        </dl>
        <p className="mt-4 border-t border-line pt-3 text-xs leading-relaxed text-muted">Every change to access is recorded in the audit log.</p>
      </Card>

      <PasswordConfirmDialog
        open={!!newOwner}
        onOpenChange={(o) => !o && setNewOwner(null)}
        title={`Make ${newOwner?.full_name ?? ''} the owner?`}
        description={`${c.title} · ${c.case_number}`}
        confirmLabel="Transfer ownership"
        onConfirm={async (password) => {
          const { message } = (await api.post<{ message: string }>(`/cases/${c.id}/owner`, { member_id: newOwner?.id, password })).data
          toast.success(message)
          setNewOwner(null)
          await Promise.all([reload(), reloadCase()])
        }}
      >
        <p className="text-[13.5px] leading-relaxed text-ink-2">
          They will control who has access and whether the case can be permanently deleted. You keep Editor access, and only they can make you the owner again.
        </p>
      </PasswordConfirmDialog>

      <Dialog open={!!removing} onOpenChange={(o) => !o && setRemoving(null)}>
        {removing && (
          <DialogContent title={`Remove ${removing.full_name}?`}>
            <p className="text-[13.5px] leading-relaxed text-ink-2">
              {c.visibility === 'verified' && removing.is_verified
                ? `They can no longer work in ${c.case_number}, but can still read it, because it is shared with all verified investigators.`
                : `They will immediately lose access to ${c.case_number} and all its statements, evidence and reports.`}{' '}
              Work they have already done stays in the case.
            </p>
            <DialogFooter>
              <Button type="button" variant="ghost" onClick={() => setRemoving(null)}>
                Cancel
              </Button>
              <Button variant="danger" disabled={busy} onClick={() => void remove(removing)}>
                {busy && <Spinner />} Remove access
              </Button>
            </DialogFooter>
          </DialogContent>
        )}
      </Dialog>
    </div>
  )
}
