import { useId } from 'react'
import { cn } from '@/lib/utils'

/**
 * The KATHAN mark: a geometric "K" drawn as connected evidence nodes.
 * The stem is a statement; the arms are two records that connect to it.
 * The lower node is lavender, the colour KATHAN uses for AI-derived links.
 */
export function KathanMark({ className }: { className?: string }) {
  const id = useId()
  return (
    <svg viewBox="0 0 32 32" className={cn('size-7', className)} aria-hidden="true">
      <defs>
        <linearGradient id={`${id}-bg`} x1="0" y1="0" x2="32" y2="32" gradientUnits="userSpaceOnUse">
          <stop offset="0" stopColor="#13897f" />
          <stop offset="1" stopColor="#0b5f58" />
        </linearGradient>
      </defs>
      <rect width="32" height="32" rx="9" fill={`url(#${id}-bg)`} />
      <g stroke="#fff" strokeWidth="2.2" strokeLinecap="round" fill="none">
        <path d="M10.5 8.5v15" />
        <path d="M21.5 8.5 10.5 17" />
        <path d="M15 13.6 21.5 23.5" strokeOpacity="0.85" />
      </g>
      <circle cx="10.5" cy="8.5" r="2.4" fill="#fff" />
      <circle cx="10.5" cy="23.5" r="2.4" fill="#fff" />
      <circle cx="21.5" cy="8.5" r="2.4" fill="#fff" />
      <circle cx="21.5" cy="23.5" r="2.4" fill="#d9cff7" />
      <circle cx="15" cy="13.6" r="1.5" fill="#fff" />
    </svg>
  )
}

export function Wordmark({ tagline = true, className }: { tagline?: boolean; className?: string }) {
  return (
    <div className={cn('flex items-center gap-2.5', className)}>
      <KathanMark />
      <div className="leading-none">
        <div className="text-[15px] font-bold tracking-[0.16em] text-ink">KATHAN</div>
        {tagline && <div className="mt-1 text-[10px] font-medium text-muted">Statement → Verifiable Evidence</div>}
      </div>
    </div>
  )
}
