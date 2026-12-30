// Small shadcn/ui-style primitives: Badge, Input, Textarea, Label, NativeSelect, Card, Skeleton, Kbd.
import * as React from 'react'
import { cn } from '@/lib/utils'

export function Badge({ className, ...props }: React.HTMLAttributes<HTMLSpanElement>) {
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[11.5px] font-medium leading-4 whitespace-nowrap [&_svg]:size-3',
        className,
      )}
      {...props}
    />
  )
}

export const Input = React.forwardRef<HTMLInputElement, React.InputHTMLAttributes<HTMLInputElement>>(
  ({ className, ...props }, ref) => (
    <input
      ref={ref}
      className={cn(
        'h-9 w-full rounded-md border border-line-strong bg-surface px-3 text-sm text-ink transition-colors placeholder:text-faint hover:border-faint',
        'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-ring disabled:opacity-60',
        className,
      )}
      {...props}
    />
  ),
)
Input.displayName = 'Input'

export const Textarea = React.forwardRef<HTMLTextAreaElement, React.TextareaHTMLAttributes<HTMLTextAreaElement>>(
  ({ className, ...props }, ref) => (
    <textarea
      ref={ref}
      className={cn(
        'w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-sm text-ink placeholder:text-faint',
        'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-ring',
        className,
      )}
      {...props}
    />
  ),
)
Textarea.displayName = 'Textarea'

export function Label({ className, ...props }: React.LabelHTMLAttributes<HTMLLabelElement>) {
  return <label className={cn('text-[13px] font-medium text-ink-2', className)} {...props} />
}

export function Field({ label, hint, children, className }: { label: string; hint?: string; children: React.ReactNode; className?: string }) {
  return (
    <label className={cn('flex flex-col gap-1.5', className)}>
      <span className="text-[13px] font-medium text-ink-2">{label}</span>
      {children}
      {hint && <span className="text-xs text-muted">{hint}</span>}
    </label>
  )
}

export const NativeSelect = React.forwardRef<HTMLSelectElement, React.SelectHTMLAttributes<HTMLSelectElement>>(
  ({ className, children, ...props }, ref) => (
    <select
      ref={ref}
      className={cn(
        'select-chevron h-9 w-full appearance-none truncate rounded-md border border-line-strong bg-surface pl-3 pr-8 text-sm text-ink transition-colors hover:border-faint',
        'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-ring',
        className,
      )}
      {...props}
    >
      {children}
    </select>
  ),
)
NativeSelect.displayName = 'NativeSelect'

export function Card({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn('rounded-lg border border-line bg-surface shadow-card', className)} {...props} />
}

export function CardHeader({ title, description, action, className }: { title: React.ReactNode; description?: React.ReactNode; action?: React.ReactNode; className?: string }) {
  return (
    <div className={cn('flex items-start justify-between gap-4 border-b border-line px-4 py-3.5', className)}>
      <div className="min-w-0">
        <h3 className="text-[14.5px] font-semibold text-ink">{title}</h3>
        {description && <p className="mt-0.5 text-xs text-muted">{description}</p>}
      </div>
      {action}
    </div>
  )
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cn('animate-pulse rounded-md bg-subtle', className)} />
}

export function Kbd({ children }: { children: React.ReactNode }) {
  return <kbd className="rounded border border-line bg-subtle px-1 font-mono text-[11px] text-muted">{children}</kbd>
}

const HOURS_12 = ['12', '01', '02', '03', '04', '05', '06', '07', '08', '09', '10', '11']
const SIXTY = Array.from({ length: 60 }, (_, i) => String(i).padStart(2, '0'))

type DateTimeParts = { date: string; hour: string; minute: string; second: string; period: 'AM' | 'PM' }

function splitLocal(value: string): DateTimeParts {
  const [date = '', time = ''] = value.split('T')
  if (!time) return { date, hour: '', minute: '00', second: '00', period: 'AM' }
  const [h = 0, m = 0, sec = 0] = time.split(':').map(Number)
  const pad = (n: number) => String(n).padStart(2, '0')
  return { date, hour: pad(h % 12 || 12), minute: pad(m), second: pad(sec), period: h >= 12 ? 'PM' : 'AM' }
}

/**
 * Date + 12-hour time picker with AM/PM. Same value as a datetime-local input:
 * "YYYY-MM-DDTHH:mm" (or "YYYY-MM-DDTHH:mm:ss" with `seconds`), 24-hour,
 * or "" while the date or hour is missing.
 */
export function DateTime12Input({ value, onChange, seconds = false }: { value: string; onChange: (e: { target: { value: string } }) => void; seconds?: boolean }) {
  const [parts, setParts] = React.useState(() => splitLocal(value))
  const composed = (p: DateTimeParts) => {
    if (!p.date || !p.hour) return ''
    const h = (Number(p.hour) % 12) + (p.period === 'PM' ? 12 : 0)
    return `${p.date}T${String(h).padStart(2, '0')}:${p.minute}${seconds ? `:${p.second}` : ''}`
  }
  // Follow the value when the parent changes it (e.g. the form is reset).
  const [seen, setSeen] = React.useState(value)
  if (value !== seen) {
    setSeen(value)
    if (value !== composed(parts)) setParts(splitLocal(value))
  }
  const update = (k: keyof DateTimeParts) => (e: { target: { value: string } }) => {
    const next = { ...parts, [k]: e.target.value } as DateTimeParts
    setParts(next)
    onChange({ target: { value: composed(next) } })
  }
  const unit = 'w-[4.5rem] shrink-0 pr-6'
  return (
    <div className="flex gap-1.5">
      <Input type="date" className="min-w-0 flex-1" value={parts.date} onChange={update('date')} />
      <NativeSelect aria-label="Hour" className={unit} value={parts.hour} onChange={update('hour')}>
        <option value="">--</option>
        {HOURS_12.map((h) => (
          <option key={h} value={h}>
            {h}
          </option>
        ))}
      </NativeSelect>
      <NativeSelect aria-label="Minute" className={unit} value={parts.minute} onChange={update('minute')}>
        {SIXTY.map((m) => (
          <option key={m} value={m}>
            {m}
          </option>
        ))}
      </NativeSelect>
      {seconds && (
        <NativeSelect aria-label="Second" className={unit} value={parts.second} onChange={update('second')}>
          {SIXTY.map((m) => (
            <option key={m} value={m}>
              {m}
            </option>
          ))}
        </NativeSelect>
      )}
      <NativeSelect aria-label="AM or PM" className="w-[4.75rem] shrink-0 pr-6" value={parts.period} onChange={update('period')}>
        <option value="AM">AM</option>
        <option value="PM">PM</option>
      </NativeSelect>
    </div>
  )
}
