import { cn } from '@/lib/utils'

/**
 * Original editorial illustration for the sign-in page: an investigator, seen from behind,
 * reaching towards an evidence board where a statement, records, connected nodes and a
 * timeline come together. Flat shapes, brand palette, no text that implies real data.
 */
export function InvestigatorIllustration({ className }: { className?: string }) {
  const card = { fill: '#fff', filter: 'url(#kt-soft)' }
  return (
    <svg viewBox="0 0 560 440" className={cn('h-auto w-full', className)} role="img" aria-label="An investigator connecting a statement with evidence records on a board">
      <defs>
        <filter id="kt-soft" x="-30%" y="-30%" width="160%" height="160%">
          <feDropShadow dx="0" dy="10" stdDeviation="14" floodColor="#1d2327" floodOpacity="0.08" />
          <feDropShadow dx="0" dy="1" stdDeviation="1" floodColor="#1d2327" floodOpacity="0.05" />
        </filter>
        <linearGradient id="kt-board" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#ffffff" />
          <stop offset="1" stopColor="#fbfaf8" />
        </linearGradient>
        <linearGradient id="kt-sweater" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#36434a" />
          <stop offset="1" stopColor="#263035" />
        </linearGradient>
        <pattern id="kt-dots" width="16" height="16" patternUnits="userSpaceOnUse">
          <circle cx="2" cy="2" r="1" fill="#e4e1db" />
        </pattern>
      </defs>

      {/* Soft background shapes */}
      <circle cx="96" cy="96" r="84" fill="#e7f3f1" opacity="0.7" />
      <circle cx="486" cy="372" r="96" fill="#efebf9" opacity="0.8" />

      {/* Evidence board */}
      <rect x="168" y="34" width="372" height="290" rx="22" fill="url(#kt-board)" stroke="#e6e3de" filter="url(#kt-soft)" />
      <rect x="168" y="34" width="372" height="290" rx="22" fill="url(#kt-dots)" opacity="0.6" />
      <circle cx="192" cy="56" r="3" fill="#d8d4cd" />
      <circle cx="203" cy="56" r="3" fill="#d8d4cd" />
      <circle cx="214" cy="56" r="3" fill="#d8d4cd" />

      {/* Connections */}
      <g fill="none" strokeLinecap="round">
        <path d="M288 222 C 310 190, 330 160, 362 142" stroke="#0f766e" strokeWidth="1.8" />
        <path d="M362 142 C 395 125, 420 115, 452 112" stroke="#9aa2a8" strokeWidth="1.4" />
        <path d="M362 142 C 368 180, 372 210, 384 238" stroke="#9aa2a8" strokeWidth="1.4" />
        <path d="M288 222 C 320 232, 350 238, 384 238" stroke="#0f766e" strokeWidth="1.8" />
        <path d="M384 238 C 418 232, 446 222, 470 206" stroke="#8f7ad6" strokeWidth="1.6" strokeDasharray="2 5" />
        <path d="M452 112 C 466 145, 472 176, 470 206" stroke="#9aa2a8" strokeWidth="1.4" />
        {/* thread from the statement card */}
        <path d="M196 108 C 250 108, 300 120, 362 142" stroke="#0f766e" strokeWidth="1.2" strokeDasharray="3 5" opacity="0.6" />
      </g>

      {/* Nodes */}
      <circle cx="288" cy="222" r="17" fill="#0f766e" opacity="0.12" className="motion-safe:animate-pulse" />
      <circle cx="288" cy="222" r="7.5" fill="#0f766e" stroke="#fff" strokeWidth="2.5" />
      <circle cx="362" cy="142" r="9" fill="#fff" stroke="#1d2327" strokeWidth="2" />
      <circle cx="362" cy="142" r="3" fill="#1d2327" />
      <circle cx="452" cy="112" r="7" fill="#14958a" stroke="#fff" strokeWidth="2.5" />
      <circle cx="384" cy="238" r="7" fill="#fff" stroke="#0f766e" strokeWidth="2.2" />
      <circle cx="470" cy="206" r="7" fill="#efebf9" stroke="#8f7ad6" strokeWidth="2" />

      {/* Timeline */}
      <g>
        <line x1="300" y1="290" x2="516" y2="290" stroke="#e4e1db" strokeWidth="2" strokeLinecap="round" />
        <line x1="300" y1="290" x2="418" y2="290" stroke="#0f766e" strokeWidth="2" strokeLinecap="round" />
        {[318, 366, 418, 470].map((x, i) => (
          <g key={x}>
            <circle cx={x} cy="290" r={i === 2 ? 6 : 4.5} fill={i === 3 ? '#efebf9' : i === 2 ? '#0f766e' : '#fff'} stroke={i === 3 ? '#8f7ad6' : '#0f766e'} strokeWidth="2" />
            <rect x={x - 13} y="266" width="26" height="6" rx="3" fill={i === 2 ? '#0f766e' : '#e4e1db'} opacity={i === 2 ? 0.85 : 1} />
          </g>
        ))}
      </g>

      {/* Statement card */}
      <g>
        <rect x="22" y="62" width="176" height="96" rx="14" {...card} />
        <rect x="38" y="78" width="22" height="22" rx="6" fill="#e7f3f1" />
        <path d="M43 95 v-5 a4 4 0 0 1 4-4 M51 95 v-5 a4 4 0 0 1 4-4" stroke="#0f766e" strokeWidth="2.2" strokeLinecap="round" fill="none" />
        <circle cx="45" cy="93" r="2.6" fill="#0f766e" />
        <circle cx="53" cy="93" r="2.6" fill="#0f766e" />
        <rect x="68" y="81" width="58" height="6" rx="3" fill="#1d2327" opacity="0.85" />
        <rect x="68" y="92" width="38" height="5" rx="2.5" fill="#c9cdc9" />
        <rect x="38" y="114" width="140" height="6" rx="3" fill="#e4e6e3" />
        <rect x="38" y="114" width="84" height="6" rx="3" fill="#0f766e" opacity="0.75" />
        <rect x="38" y="128" width="120" height="6" rx="3" fill="#e4e6e3" />
        <rect x="38" y="142" width="96" height="6" rx="3" fill="#e4e6e3" />
      </g>

      {/* Location card */}
      <g>
        <rect x="430" y="12" width="118" height="64" rx="14" {...card} />
        <path d="M456 56 c-9-10-12-15-12-20 a12 12 0 0 1 24 0 c0 5-3 10-12 20z" fill="#0f766e" />
        <circle cx="456" cy="36" r="4.2" fill="#fff" />
        <rect x="478" y="30" width="54" height="6" rx="3" fill="#1d2327" opacity="0.8" />
        <rect x="478" y="42" width="38" height="5" rx="2.5" fill="#c9cdc9" />
      </g>

      {/* Call record card */}
      <g>
        <rect x="392" y="330" width="156" height="72" rx="14" {...card} />
        <rect x="408" y="346" width="26" height="26" rx="8" fill="#efebf9" />
        <path d="M415 352 c0 8 4 12 12 13 l2-4 -4-2 -2 2 c-2-1-4-3-5-5 l2-2 -2-4z" fill="#8f7ad6" />
        {[6, 14, 9, 18, 11, 20, 8, 15, 10, 13, 6].map((h, i) => (
          <rect key={i} x={446 + i * 8} y={359 - h / 2} width="4" height={h} rx="2" fill={i < 6 ? '#0f766e' : '#c9cdc9'} />
        ))}
        <rect x="408" y="382" width="64" height="5" rx="2.5" fill="#e4e6e3" />
      </g>

      {/* Investigator, seen from behind */}
      <g>
        <path d="M58 440 C 58 372, 92 336, 150 332 C 208 336, 242 372, 242 440 Z" fill="url(#kt-sweater)" />
        <path d="M128 334 L150 356 L172 334 Z" fill="#e7f3f1" />
        <rect x="139" y="300" width="22" height="38" rx="10" fill="#a8755c" />
        {/* raised arm reaching the board */}
        <path d="M206 352 C 236 340, 252 318, 258 296 L 268 254" stroke="url(#kt-sweater)" strokeWidth="26" strokeLinecap="round" fill="none" />
        <path d="M263 266 L 268 255" stroke="#e7f3f1" strokeWidth="27" strokeLinecap="butt" fill="none" opacity="0.9" />
        <circle cx="272" cy="244" r="10.5" fill="#c69274" />
        <path d="M276 237 l5 -6" stroke="#c69274" strokeWidth="5.5" strokeLinecap="round" />
        {/* head, from behind: hair covers it, only ears show */}
        <ellipse cx="118.5" cy="284" rx="5" ry="8" fill="#b9846a" />
        <ellipse cx="181.5" cy="284" rx="5" ry="8" fill="#b9846a" />
        <path d="M118 272 C 118 248, 132 237, 150 237 C 168 237, 182 248, 182 272 C 182 296, 168 311, 150 311 C 132 311, 118 296, 118 272 Z" fill="#1f2629" />
        <path d="M131 252 C 141 245, 160 244, 171 251" stroke="#3a464c" strokeWidth="2" fill="none" strokeLinecap="round" />
        <path d="M136 298 C 144 304, 156 304, 164 298" stroke="#2c3539" strokeWidth="2" fill="none" strokeLinecap="round" />
      </g>
    </svg>
  )
}
