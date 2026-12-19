import { cn } from '@/lib/utils'

const SLATE = '#a9b9cc'
const DEEP = '#33475b'

/** Small drawings that tell the kinds of source apart at a glance. They are symbols only and show nothing of the content. */
const ART: Record<string, { bg: string; art: React.ReactNode }> = {
  statement: {
    bg: '#e8eef5',
    art: (
      <>
        <path d="M14 8h22l8 8v34H14z" fill="#fff" stroke={SLATE} />
        <path d="M36 8v8h8" fill="#dfe7f0" stroke={SLATE} />
        <path d="M19 22h20M19 28h20M19 34h20M19 40h12" stroke={SLATE} strokeWidth="2" strokeLinecap="round" />
      </>
    ),
  },
  audio: {
    bg: '#e8eef5',
    art: <path d="M11 25v8M17 19v20M23 13v32M29 21v16M35 16v26M41 22v14M47 26v6" stroke={DEEP} strokeWidth="3" strokeLinecap="round" />,
  },
  call: {
    bg: '#e5eef7',
    art: (
      <>
        <rect x="19" y="8" width="20" height="42" rx="4" fill={DEEP} />
        <rect x="21.5" y="13" width="15" height="29" rx="1" fill="#cfe0f1" />
        <circle cx="29" cy="46" r="1.6" fill="#cfe0f1" />
        <path d="M43 22q5 7 0 14M48 18q8 11 0 22M15 22q-5 7 0 14M10 18q-8 11 0 22" fill="none" stroke={SLATE} strokeWidth="2" strokeLinecap="round" />
      </>
    ),
  },
  gps: {
    bg: '#e9efe6',
    art: (
      <>
        <path d="M0 37C16 33 24 48 58 39V58H0z" fill="#bcd6f2" />
        <path d="M18 0v58M0 21h58" stroke="#f3cf7a" strokeWidth="4" />
        <rect x="24" y="5" width="13" height="10" rx="1.5" fill="#9db38f" />
        <rect x="4" y="6" width="9" height="9" rx="1.5" fill={SLATE} />
        <path d="M37 16a8 8 0 0 1 8 8c0 6-8 14-8 14s-8-8-8-14a8 8 0 0 1 8-8z" fill="#087d73" />
        <circle cx="37" cy="24" r="3" fill="#fff" />
      </>
    ),
  },
  wifi: {
    bg: '#e6f2ef',
    art: (
      <>
        <path d="M11 25a26 26 0 0 1 36 0M17 32a17 17 0 0 1 24 0M23 39a9 9 0 0 1 12 0" fill="none" stroke="#087d73" strokeWidth="3.4" strokeLinecap="round" />
        <circle cx="29" cy="45" r="2.8" fill="#087d73" />
      </>
    ),
  },
  device: {
    bg: '#edeff2',
    art: (
      <>
        <rect x="13" y="14" width="32" height="22" rx="2.5" fill={DEEP} />
        <rect x="16" y="17" width="26" height="16" rx="1" fill="#cfe0f1" />
        <path d="M8 39h42l-3 5H11z" fill={SLATE} />
      </>
    ),
  },
  cctv: {
    bg: '#e7eaee',
    art: (
      <>
        <path d="M11 20l30-8 4 13-30 8z" fill={DEEP} />
        <path d="M44 17l6 1-2 7-3-1z" fill={SLATE} />
        <path d="M23 31l4 11h-9" fill="none" stroke={DEEP} strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />
        <path d="M14 36v12" stroke={DEEP} strokeWidth="4" strokeLinecap="round" />
        <circle cx="19" cy="24" r="2" fill="#e0604f" />
      </>
    ),
  },
  other: {
    bg: '#edeff2',
    art: (
      <>
        <path d="M9 17h15l4 5h21v24H9z" fill={SLATE} />
        <path d="M9 26h40v20H9z" fill="#c6d1de" />
      </>
    ),
  },
}
ART.video = ART.cctv

export function SourceArt({ kind, className }: { kind: string; className?: string }) {
  const { bg, art } = ART[kind] ?? ART.other
  return (
    <svg viewBox="0 0 58 58" aria-hidden="true" className={cn('size-14 shrink-0 rounded-[3px]', className)} style={{ background: bg }}>
      {art}
    </svg>
  )
}
