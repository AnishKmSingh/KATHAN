// Reusable building blocks: page header, states, status/provenance badges, icons.
import {
  AlertTriangle,
  Archive,
  Bot,
  Cctv,
  CircleCheck,
  CircleDashed,
  CircleDot,
  CircleHelp,
  Clock,
  Cpu,
  FileText,
  BadgeCheck,
  FlaskConical,
  Loader2,
  LockKeyhole,
  MapPin,
  Phone,
  RefreshCw,
  Siren,
  Smartphone,
  UserRound,
  Video,
  Wifi,
  type LucideIcon,
} from 'lucide-react'
import type { ReactNode } from 'react'
import { Link } from 'react-router'
import { KathanLettering, KathanMark } from '@/components/brand/KathanMark'
import { Button } from '@/components/ui/button'
import { Badge, Skeleton } from '@/components/ui/primitives'
import { Tooltip } from '@/components/ui/menu'
import { CASE_STATUS, FINDING_STATUS, HOLD, REVIEW_STATUS, methodInfo } from '@/lib/labels'
import { cn } from '@/lib/utils'
import type { CaseStatus, FindingStatus, HoldType, ReviewStatus } from '@/types/api'

export function PageHeader({
  title,
  description,
  crumbs,
  actions,
}: {
  title: ReactNode
  description?: ReactNode
  crumbs?: { label: string; to?: string }[]
  actions?: ReactNode
}) {
  return (
    <div className="mb-7 flex flex-wrap items-end justify-between gap-4">
      <div className="min-w-0">
        {crumbs && (
          <nav className="mb-1.5 flex items-center gap-1.5 text-xs text-muted" aria-label="Breadcrumb">
            {crumbs.map((c, i) => (
              <span key={i} className="flex items-center gap-1.5">
                {i > 0 && <span className="text-faint">/</span>}
                {c.to ? (
                  <Link to={c.to} className="hover:text-ink">
                    {c.label}
                  </Link>
                ) : (
                  <span>{c.label}</span>
                )}
              </span>
            ))}
          </nav>
        )}
        <h1 className="text-[26px] font-semibold leading-tight tracking-[-0.02em] text-ink">{title}</h1>
        {description && <p className="mt-1.5 max-w-3xl text-sm leading-relaxed text-muted">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  )
}

export function EmptyState({ icon: Icon = Archive, title, children, action }: { icon?: LucideIcon; title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center rounded-lg border border-line bg-surface px-6 py-14 text-center">
      <div className="mb-4 rounded-xl bg-brand-soft p-3.5 text-brand">
        <Icon className="size-5" />
      </div>
      <p className="text-[15px] font-semibold text-ink">{title}</p>
      {children && <div className="mt-1.5 max-w-md text-[13px] text-muted">{children}</div>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  )
}

export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="flex items-start gap-3 rounded-lg border border-danger/20 bg-danger-soft px-4 py-3 text-sm text-danger">
      <AlertTriangle className="mt-0.5 size-4 shrink-0" />
      <div className="flex-1">{message}</div>
      {onRetry && (
        <Button size="xs" variant="secondary" onClick={onRetry}>
          <RefreshCw /> Retry
        </Button>
      )}
    </div>
  )
}

export function LoadingBlock({ rows = 4, className }: { rows?: number; className?: string }) {
  return (
    <div className={cn('space-y-2', className)} aria-busy="true" aria-label="Loading">
      {Array.from({ length: rows }).map((_, i) => (
        <Skeleton key={i} className="h-10 w-full" />
      ))}
    </div>
  )
}

export function Spinner({ className }: { className?: string }) {
  return <Loader2 className={cn('size-4 animate-spin', className)} />
}

const STATUS_ICON: Record<FindingStatus, LucideIcon> = {
  potential_contradiction: AlertTriangle,
  consistent: CircleCheck,
  insufficient_evidence: CircleDashed,
  unverifiable: CircleHelp,
}

export function FindingStatusBadge({ status, className, size = 'md' }: { status: FindingStatus; className?: string; size?: 'md' | 'lg' }) {
  const s = FINDING_STATUS[status]
  const Icon = STATUS_ICON[status]
  return (
    <Tooltip content={s.description}>
      <Badge className={cn('ring-1 ring-inset', s.tone, size === 'lg' && 'px-2 py-1 text-[13px] [&_svg]:size-3.5', className)}>
        <Icon /> {s.label}
      </Badge>
    </Tooltip>
  )
}

const CASE_STATUS_ICON: Record<CaseStatus, LucideIcon> = {
  active: CircleDot,
  under_review: Clock,
  solved: CircleCheck,
  archived: Archive,
}

/** The case status, in the same colour and with the same icon everywhere. */
export function CaseStatusBadge({ status, className }: { status: CaseStatus; className?: string }) {
  const s = CASE_STATUS[status]
  if (!s) return null
  const Icon = CASE_STATUS_ICON[status]
  return (
    <Tooltip content={s.description}>
      <Badge className={cn('ring-1 ring-inset', s.tone, className)}>
        <Icon /> {s.label}
      </Badge>
    </Tooltip>
  )
}

/** A hold is in place: the case must be kept. */
export function HoldBadge({ type }: { type: HoldType }) {
  return (
    <Tooltip content={`${HOLD[type].description} The case cannot be permanently deleted.`}>
      <Badge className="bg-info-soft text-info ring-1 ring-inset ring-info/20">
        <LockKeyhole /> {HOLD[type].label}
      </Badge>
    </Tooltip>
  )
}

/** Shown only when an investigator has marked the case urgent. */
export function UrgentBadge({ className }: { className?: string }) {
  return (
    <Tooltip content="Marked urgent by an investigator.">
      <Badge className={cn('bg-danger-soft text-danger ring-1 ring-inset ring-danger/20', className)}>
        <Siren /> Urgent
      </Badge>
    </Tooltip>
  )
}

export function ReviewBadge({ status }: { status: ReviewStatus }) {
  const s = REVIEW_STATUS[status] ?? REVIEW_STATUS.pending
  return <Badge className={s.tone}>{s.label}</Badge>
}

/** Where a piece of information came from: AI, rule-based fallback, source record, investigator. */
export function ProvenanceBadge({ kind, label }: { kind: 'ai' | 'fallback' | 'source' | 'investigator' | 'system' | 'manual' | 'none'; label?: string }) {
  const map = {
    ai: { icon: Bot, text: 'AI-extracted', tone: 'bg-ai-soft text-ai', tip: 'Produced by an AI model. Review against the original source.' },
    fallback: { icon: Cpu, text: 'Rule-based (no AI)', tone: 'bg-subtle text-ink-2 ring-1 ring-inset ring-line-strong', tip: 'Produced by the deterministic demonstration fallback — no AI model was used.' },
    source: { icon: FileText, text: 'Source record', tone: 'bg-brand-soft text-brand-strong', tip: 'Imported data, shown as recorded in the original file.' },
    investigator: { icon: UserRound, text: 'Investigator', tone: 'bg-ink text-white', tip: 'Entered or confirmed by an investigator.' },
    manual: { icon: UserRound, text: 'Manual', tone: 'bg-ink text-white', tip: 'Entered manually by an investigator.' },
    system: { icon: Cpu, text: 'Deterministic engine', tone: 'bg-subtle text-ink-2', tip: 'Produced by KATHAN’s deterministic correlation rules.' },
    none: { icon: CircleDashed, text: 'Not extracted', tone: 'bg-subtle text-muted', tip: '' },
  }[kind]
  const Icon = map.icon
  return (
    <Tooltip content={map.tip || map.text}>
      <Badge className={map.tone}>
        <Icon /> {label ?? map.text}
      </Badge>
    </Tooltip>
  )
}

export function MethodBadge({ method }: { method: string | null | undefined }) {
  const m = methodInfo(method)
  return <ProvenanceBadge kind={m.kind} label={m.label} />
}

export function VerifiedBadge() {
  return (
    <Tooltip content="Verified by a server administrator.">
      <Badge className="bg-brand-soft text-brand-strong">
        <BadgeCheck /> Verified
      </Badge>
    </Tooltip>
  )
}

export function SyntheticBadge() {
  return (
    <Tooltip content="Synthetic demonstration data — not a real investigation.">
      <Badge className="bg-ai-soft text-ai ring-1 ring-inset ring-ai/20">
        <FlaskConical /> Synthetic
      </Badge>
    </Tooltip>
  )
}

export function SyntheticBanner() {
  return (
    <div className="flex items-center gap-2 rounded-md border border-ai/15 bg-ai-soft px-3 py-1.5 text-xs font-medium text-ai">
      <FlaskConical className="size-3.5" />
      SYNTHETIC DEMONSTRATION DATA — NOT A REAL INVESTIGATION
    </div>
  )
}

export const CATEGORY_ICON: Record<string, LucideIcon> = {
  gps: MapPin,
  location: MapPin,
  call: Phone,
  sms: Phone,
  wifi: Wifi,
  device: Smartphone,
  device_event: Smartphone,
  cctv: Cctv,
  video: Video,
  other: FileText,
  statement: FileText,
}

export function CategoryIcon({ category, className }: { category: string; className?: string }) {
  const Icon = CATEGORY_ICON[category] ?? FileText
  return <Icon className={cn('size-4', className)} />
}

/** One figure inside a MetricStrip. */
export function Stat({ label, value, hint, tone }: { label: string; value: ReactNode; hint?: ReactNode; tone?: 'warn' | 'brand' }) {
  return (
    <div className="bg-surface px-5 py-4">
      <p className="text-xs font-medium text-muted">{label}</p>
      <p className={cn('mt-1 text-[26px] font-semibold leading-tight tabular tracking-tight', tone === 'warn' ? 'text-warn' : tone === 'brand' ? 'text-brand' : 'text-ink')}>{value}</p>
      {hint && <p className="mt-0.5 text-xs text-muted">{hint}</p>}
    </div>
  )
}

/** Full-screen loading state with the KATHAN mark. */
export function BrandLoader({ label = 'Opening your workspace…' }: { label?: string }) {
  return (
    <div className="flex min-h-dvh flex-col items-center justify-center bg-canvas" role="status">
      <KathanMark className="size-20 animate-pulse" />
      <KathanLettering className="mt-5 h-4" />
      <p className="mt-3 text-[13px] text-muted">{label}</p>
    </div>
  )
}

/** Statement text with claim spans highlighted (using character offsets). */
export function HighlightedText({
  text,
  spans,
  activeId,
  onSelect,
}: {
  text: string
  spans: { id: string; start: number | null; end: number | null; label: string }[]
  activeId?: string | null
  onSelect?: (id: string) => void
}) {
  const valid = spans
    .filter((s): s is { id: string; start: number; end: number; label: string } => s.start !== null && s.end !== null)
    .sort((a, b) => a.start - b.start)
  const parts: ReactNode[] = []
  let cursor = 0
  for (const s of valid) {
    if (s.start < cursor) continue
    if (s.start > cursor) parts.push(<span key={`t${cursor}`}>{text.slice(cursor, s.start)}</span>)
    const active = s.id === activeId
    parts.push(
      <mark
        key={s.id}
        onClick={() => onSelect?.(s.id)}
        className={cn(
          'cursor-pointer rounded-sm px-0.5 text-ink decoration-brand/50 underline-offset-4 transition-colors',
          active ? 'bg-brand/15 underline decoration-2' : 'bg-brand-soft hover:bg-brand/10',
        )}
        title={s.label}
      >
        <sup className="mr-0.5 font-mono text-[9px] font-semibold text-brand">{s.label}</sup>
        {text.slice(s.start, s.end)}
      </mark>,
    )
    cursor = s.end
  }
  if (cursor < text.length) parts.push(<span key="tail">{text.slice(cursor)}</span>)
  return <p className="whitespace-pre-wrap text-[15px] leading-7 text-ink-2">{parts}</p>
}

export function KeyValue({ items, className }: { items: [string, ReactNode][]; className?: string }) {
  return (
    <dl className={cn('grid grid-cols-[minmax(110px,max-content)_1fr] gap-x-4 gap-y-2 text-[13px]', className)}>
      {items.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-muted">{k}</dt>
          <dd className="min-w-0 break-words text-ink">{v}</dd>
        </div>
      ))}
    </dl>
  )
}
