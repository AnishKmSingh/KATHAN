import { Field, Input, NativeSelect } from '@/components/ui/primitives'
import { useApi } from '@/hooks/useApi'
import { api } from '@/lib/api'
import type { Posting } from '@/types/api'

type Unit = Pick<Posting, 'state' | 'district' | 'station' | 'department'>

export function PostingFields({ value, change }: { value: Posting; change: (p: Posting) => void }) {
  const { data, error, reload } = useApi(() => api.get<{ departments: string[]; units: Unit[]; ranks: Record<string, string[]> }>('/department/catalogue').then(r => r.data))
  const ranks = data?.ranks[value.department] ?? []
  const selectUnit = (update: Partial<Unit>) => {
    const department = update.department ?? value.department
    const rank = data?.ranks[department]?.includes(value.rank) ? value.rank : ''
    change({ ...value, ...update, rank })
  }
  const bind = (key: keyof Posting) => ({
    value: value[key],
    onChange: (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => change({ ...value, [key]: e.target.value }),
  })
  return (
    <fieldset className="grid gap-3 sm:grid-cols-2">
      <legend className="mb-2 font-semibold">Department posting</legend>
      <p className="text-xs leading-5 text-muted sm:col-span-2">Use the station and district names on your posting order. A supervisor will verify your details.</p>
      {!!data?.units.length && (
        <Field label="Use a registered unit" className="sm:col-span-2">
          <NativeSelect value={data.units.findIndex(u => u.state === value.state && u.district === value.district && u.station === value.station && u.department === value.department)}
            onChange={e => {
              const unit = data.units[Number(e.target.value)]
              selectUnit(unit ?? { state: '', district: '', station: '', department: '' })
            }}>
            <option value="-1">Enter posting manually</option>
            {data.units.map((u, i) => <option key={i} value={i}>{u.station} / {u.department} / {u.district}, {u.state}</option>)}
          </NativeSelect>
        </Field>
      )}
      <Field label="State / UT"><Input required minLength={2} maxLength={70} {...bind('state')} /></Field>
      <Field label="District"><Input required minLength={2} maxLength={70} {...bind('district')} /></Field>
      <Field label="Police station or unit" className="sm:col-span-2"><Input required minLength={2} maxLength={100} {...bind('station')} /></Field>
      <Field label="Department" className="sm:col-span-2">
        <NativeSelect required value={value.department} onChange={e => selectUnit({ department: e.target.value })}>
          <option value="">Select department</option>
          {data?.departments.map(d => <option key={d}>{d}</option>)}
        </NativeSelect>
      </Field>
      {error && <button type="button" className="text-danger" onClick={reload}>Unable to load departments. Retry</button>}
      <Field label="Rank / field" hint="Your grade or specialist field."><NativeSelect required disabled={!ranks.length} {...bind('rank')} value={ranks.includes(value.rank) ? value.rank : ''}>
        <option value="">{value.department ? 'Select rank or field' : 'Choose department first'}</option>
        {ranks.map(r => <option key={r}>{r}</option>)}
      </NativeSelect></Field>
      <Field label="Designation" hint="Your current assigned post."><Input placeholder="Job title or duty" required minLength={2} maxLength={100} {...bind('designation')} /></Field>
      <Field label="Reporting officer ID (optional)" className="sm:col-span-2"><Input maxLength={50} {...bind('reporting_officer')} /></Field>
    </fieldset>
  )
}
