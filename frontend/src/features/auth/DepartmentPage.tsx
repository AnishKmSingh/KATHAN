import { useState } from 'react'
import { Link } from 'react-router'
import { toast } from 'sonner'
import { ErrorState, LoadingBlock, PageHeader } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Badge, Card, Field, Input, NativeSelect } from '@/components/ui/primitives'
import { useAction, useApi } from '@/hooks/useApi'
import { api, errorMessage } from '@/lib/api'
import { ASSIGNABLE_ROLES, ROLE_INFO } from '@/lib/access'
import type { CaseMember, CaseSummary, Posting, User } from '@/types/api'
import { PasswordConfirmDialog } from '@/features/cases/PasswordConfirmDialog'
import { useAuth } from './AuthContext'
import { emptyPosting } from '@/types/api'
import { PostingFields } from './PostingFields'

interface Worker {
  id: string
  badge: string
  name: string
  posting: Posting
  status: 'pending' | 'verified'
  cases: number
  supervisor: boolean
}

const labels = { legacy: 'Add your posting', incomplete: 'Complete your profile', pending: 'Awaiting verification',
  verified: 'Verified', rejected: 'Rejected', correction: 'Correction requested' }

function Profile({ user }: { user: User }) {
  const [posting, setPosting] = useState(user.posting ?? emptyPosting)
  const { busy, run } = useAction()
  const p = user.posting
  return (
    <Card className="space-y-4 p-5">
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="font-semibold">{user.full_name} · {user.badge_id}</h2>
        <Badge className="bg-brand-soft text-brand-strong">{labels[user.posting_status]}</Badge>
        {user.is_supervisor && <Badge>Unit supervisor</Badge>}
      </div>
      {user.posting_note && <p className="text-sm text-ink-2">{user.posting_note}</p>}
      {p && ['pending', 'verified'].includes(user.posting_status) ? (
        <div className="grid gap-4 text-sm md:grid-cols-3">
          <div><p className="text-xs text-muted">Department</p>{p.department}<br />{p.station}</div>
          <div><p className="text-xs text-muted">Location</p>{p.district}, {p.state}</div>
          <div><p className="text-xs text-muted">Rank and designation</p>{p.rank} · {p.designation}</div>
          {p.reporting_officer && <p>Reporting officer ID · {p.reporting_officer}</p>}
        </div>
      ) : (
        <form className="max-w-2xl space-y-4" onSubmit={event => {
          event.preventDefault()
          void run(async () => {
            try {
              await api.post('/department/posting', posting)
              window.location.reload()
            } catch (e) { toast.error(errorMessage(e)) }
          })
        }}>
          <PostingFields value={posting} change={setPosting} />
          <Button disabled={busy}>Submit for verification</Button>
        </form>
      )}
      {user.posting_status === 'pending' && <p className="text-sm text-muted">Your unit supervisor will check your posting. The first supervisor must be authorised by the server administrator.</p>}
    </Card>
  )
}

function Verification({ worker, owned, reload }: { worker: Worker; owned: CaseSummary[]; reload: () => void }) {
  const [caseIds, setCaseIds] = useState<string[]>([])
  const chosen = owned.filter(c => caseIds.includes(c.id))
  const [note, setNote] = useState('')
  const { busy, run } = useAction()
  const decide = (status: string) => run(async () => {
    const share = status === 'verified' ? chosen : []
    const detail = share.length ? `\nShare as Viewer: ${share.map(c => c.case_number).join(', ')}` : '\nNo cases will be shared.'
    if (!window.confirm(`Confirm ${status} for ${worker.name} (${worker.badge}) after checking the staff roster?${detail}`)) return
    try {
      await api.post(`/department/staff/${worker.id}`, { status, note, case_ids: share.map(c => c.id) })
      toast.success('Review saved')
      reload()
    } catch (e) { toast.error(errorMessage(e)) }
  })
  return (
    <div className="space-y-2">
      {owned.length > 0 && (
        <details className="rounded-md border border-line p-2">
          <summary className="cursor-pointer font-medium text-brand">Share cases on verification ({chosen.length})</summary>
          <p className="my-2 text-xs text-muted">Optional. Selected cases open with Viewer access.</p>
          <div className="max-h-44 space-y-2 overflow-y-auto">
            {owned.map(c => (
              <label key={c.id} className="flex cursor-pointer items-start gap-2">
                <input type="checkbox" className="mt-1" disabled={busy} checked={caseIds.includes(c.id)}
                  onChange={e => setCaseIds(e.target.checked ? [...caseIds, c.id] : caseIds.filter(id => id !== c.id))} />
                <span>{c.case_number} ? {c.title}</span>
              </label>
            ))}
          </div>
        </details>
      )}
      <Input aria-label="Review note" placeholder="Reason for correction or rejection" maxLength={500} value={note} onChange={e => setNote(e.target.value)} />
      <div className="flex flex-wrap gap-2">
        <Button size="sm" disabled={busy} onClick={() => decide('verified')}>{chosen.length ? 'Verify and share' : 'Verify'}</Button>
        <Button size="sm" variant="secondary" disabled={busy || !note.trim()} onClick={() => decide('correction')}>Request correction</Button>
        <Button size="sm" variant="ghost" disabled={busy || !note.trim()} onClick={() => decide('rejected')}>Reject</Button>
      </div>
    </div>
  )
}

function Assignment({ worker, selected, member, reload }: {
  worker: Worker; selected: CaseSummary; member?: CaseMember; reload: () => void
}) {
  const [role, setRole] = useState<string>(member?.role ?? 'viewer')
  const [transfer, setTransfer] = useState(false)
  const { busy, run } = useAction()
  const save = () => run(async () => {
    if (!window.confirm(`${selected.case_number} · ${worker.name} (${worker.badge})\n${member ? member.role + ' to ' : 'Assign as '}${role}?`)) return
    try {
      const url = `/cases/${selected.id}/members`
      if (member) await api.patch(`${url}/${member.id}`, { role })
      else await api.post(url, { identifier: worker.badge, role })
      toast.success('Case access saved')
      reload()
    } catch (e) { toast.error(errorMessage(e)) }
  })
  return (
    <div className="flex flex-wrap items-center gap-2">
      <NativeSelect className="w-32" aria-label={`Case role for ${worker.name}`} value={role} onChange={e => setRole(e.target.value)}>
        {ASSIGNABLE_ROLES.map(r => <option key={r} value={r}>{ROLE_INFO[r].label}</option>)}
      </NativeSelect>
      <Button size="sm" disabled={busy || member?.role === role} onClick={save}>{member ? 'Change role' : 'Assign case'}</Button>
      {member && (
        <>
          <Button size="sm" variant="secondary" disabled={busy} onClick={() => setTransfer(true)}>Make owner</Button>
          <PasswordConfirmDialog open={transfer} onOpenChange={setTransfer}
            title={`Make ${worker.name} the owner of ${selected.case_number}?`}
            confirmLabel="Transfer ownership"
            onConfirm={async password => {
              const { data } = await api.post<{ message: string }>(`/cases/${selected.id}/owner`, { member_id: member.id, password })
              toast.success(data.message)
              setTransfer(false)
              reload()
            }}>
            <p className="text-sm text-ink-2">You will become an Editor. Only the new owner can manage access and approve evidence for this case.</p>
          </PasswordConfirmDialog>
        </>
      )}
    </div>
  )
}

function Directory({ user }: { user: User }) {
  const staff = useApi(() => api.get<Worker[]>('/department/staff').then(r => r.data))
  const cases = useApi(() => api.get<CaseSummary[]>('/cases').then(r => r.data))
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState('')
  const [caseId, setCaseId] = useState('')
  const owned = cases.data?.filter(c => c.my_role === 'owner' && c.status !== 'archived' && !c.is_synthetic) ?? []
  const selected = owned.find(c => c.id === caseId)
  const members = useApi(async () => ({
    caseId, rows: caseId ? (await api.get<CaseMember[]>(`/cases/${caseId}/members`)).data : [],
  }), [caseId])
  const reload = () => { void staff.reload(); void members.reload(); void cases.reload() }
  if (staff.error || cases.error) return <ErrorState message={staff.error || cases.error || ''} onRetry={reload} />
  if (!staff.data || !cases.data) return <LoadingBlock />
  const people = staff.data
  const verified = people.filter(w => w.status === 'verified')
  const counts = { Staff: people.length, Verified: verified.length, Pending: people.length - verified.length,
    'My active cases': owned.length, Unassigned: verified.filter(w => !w.cases).length }
  const visible = people.filter(w => (!filter || (filter === 'free' ? !w.cases && w.status === 'verified' : w.status === filter))
    && [w.name, w.badge, w.posting.rank, w.posting.designation].join(' ').toLowerCase().includes(query.trim().toLowerCase()))
  return (
    <section className="space-y-4">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        {Object.entries(counts).map(([label, count]) => <Card key={label} className="p-4"><p className="text-xs text-muted">{label}</p><p className="mt-1 text-2xl font-semibold">{count}</p></Card>)}
      </div>
      <Card className="divide-y divide-line">
        <div className="space-y-3 p-5">
          <div className="flex items-center justify-between"><h2 className="font-semibold">Unit directory</h2><Button variant="secondary" size="sm" onClick={reload}>Refresh</Button></div>
          <div className="grid gap-3 md:grid-cols-3">
            <Field label="Find staff"><Input placeholder="Name, ID or rank" value={query} onChange={e => setQuery(e.target.value)} /></Field>
            <Field label="Show"><NativeSelect value={filter} onChange={e => setFilter(e.target.value)}>
              <option value="">All staff</option><option value="pending">Pending</option><option value="verified">Verified</option><option value="free">Unassigned</option>
            </NativeSelect></Field>
            <Field label="Case to manage"><NativeSelect value={caseId} onChange={e => setCaseId(e.target.value)}>
              <option value="">Select an owned case</option>
              {owned.map(c => <option key={c.id} value={c.id}>{c.case_number} · {c.title}</option>)}
            </NativeSelect></Field>
          </div>
          {selected ? <Link className="text-sm text-brand" to={`/cases/${caseId}/access`}>Manage or remove access for {selected.case_number}</Link>
            : <p className="text-sm text-muted">Select a case you own. New assignments default to Viewer. <Link className="text-brand" to="/cases/new">Create a case</Link></p>}
          {members.error && <ErrorState message={members.error} onRetry={members.reload} />}
        </div>
        {!visible.length && <p className="p-5 text-sm text-muted">No matching staff.</p>}
        {visible.map(w => {
          const member = members.data?.rows.find(m => m.user_id === w.id)
          return (
            <div key={w.id} className="grid items-center gap-4 p-5 text-sm lg:grid-cols-[1fr_1fr_1.6fr]">
              <div><p className="font-semibold">{w.name}</p><p className="text-xs text-muted">{w.badge} · {labels[w.status]}</p></div>
              <div>{w.posting.rank} · {w.posting.designation}<p className="text-xs text-muted">{w.cases} active cases {w.posting.reporting_officer && ' · Reports to ' + w.posting.reporting_officer}</p></div>
              {w.id === user.id ? <span className="text-muted">You · Unit supervisor</span>
                : w.status === 'pending' ? <Verification worker={w} owned={owned} reload={reload} />
                : selected && members.data?.caseId === caseId && !members.error && !members.loading ?
                  <Assignment key={caseId + member?.role} worker={w} selected={selected} member={member} reload={reload} /> : null}
            </div>
          )
        })}
      </Card>
    </section>
  )
}

export default function DepartmentPage() {
  const { user } = useAuth()
  if (!user) return null
  return (
    <div className="space-y-5">
      <PageHeader title="My Department" description="Your posting and access to your unit." />
      <Profile key={user.posting_status} user={user} />
      {user.is_supervisor && <Directory user={user} />}
    </div>
  )
}
