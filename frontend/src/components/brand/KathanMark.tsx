import { useId } from 'react'
import { cn } from '@/lib/utils'

type Tone = 'brand' | 'light'

/**
 * The KATHAN mark, redrawn as vector art from the approved logo: a geometric K whose stem carries a
 * fingerprint, a magnifying glass holding the scales of justice, and focus brackets around it.
 * `light` is a single-colour version for coloured or dark backgrounds. Cut-outs are transparent.
 * `brackets={false}` crops to the K alone, for very small sizes.
 */
export function KathanMark({ className, tone = 'brand', brackets = true, title }: { className?: string; tone?: Tone; brackets?: boolean; title?: string }) {
  const id = useId().replace(/:/g, '')
  const fill = (name: string) => (tone === 'light' ? '#fff' : `url(#${id}-${name})`)
  const solid = tone === 'light' ? '#fff' : '#084a46'
  return (
    <svg
      viewBox={brackets ? '52 45 971 910' : '165 140 820 810'}
      className={cn('size-9 shrink-0', className)}
      role={title ? 'img' : undefined}
      aria-label={title}
      aria-hidden={title ? undefined : true}
    >
      <defs>
        <linearGradient id={`${id}-stem`} x1="300" y1="160" x2="230" y2="856" gradientUnits="userSpaceOnUse">
          <stop offset="0" stopColor="#0c5a54" />
          <stop offset="1" stopColor="#053f3c" />
        </linearGradient>
        <linearGradient id={`${id}-arm`} x1="900" y1="180" x2="430" y2="610" gradientUnits="userSpaceOnUse">
          <stop offset="0" stopColor="#1f9d8a" />
          <stop offset="0.55" stopColor="#0f6c62" />
          <stop offset="1" stopColor="#06453f" />
        </linearGradient>
        <linearGradient id={`${id}-leg`} x1="640" y1="530" x2="880" y2="840" gradientUnits="userSpaceOnUse">
          <stop offset="0" stopColor="#04282c" />
          <stop offset="0.45" stopColor="#0d6159" />
          <stop offset="1" stopColor="#158876" />
        </linearGradient>
        <mask id={`${id}-cut`} maskUnits="userSpaceOnUse" x="0" y="0" width="1080" height="1000">
          <rect width="1080" height="1000" fill="#fff" />
          <circle cx="468" cy="697" r="172" fill="#000" />
          <path d="M388 786 278 908" stroke="#000" strokeWidth="102" />
        </mask>
        <mask id={`${id}-print`} maskUnits="userSpaceOnUse" x="0" y="0" width="1080" height="1000">
          <rect width="1080" height="1000" fill="#fff" />
          <g stroke="#000" strokeWidth="18" strokeLinecap="round" fill="none">
            <path d="M212 271C285 225 360 224 440 266" />
            <path d="M197 331C270 258 360 258 440 318" />
            <path d="M172 414C238 298 370 280 440 384" />
            <path d="M172 498C246 440 232 360 320 360C398 360 424 430 406 486C404 494 403 499 400 506" />
            <path d="M172 546C262 506 240 402 317 402C376 402 384 462 355 520C329 570 290 618 240 648" />
            <path d="M208 570C276 538 270 443 315 443C350 443 326 500 306 532C280 576 250 600 208 617" />
          </g>
        </mask>
      </defs>
      {brackets && (
        <g fill="none" stroke={tone === 'light' ? '#fff' : '#147a6d'} strokeWidth="16">
          <path d="M69 207V124Q69 63 130 63H220" />
          <path d="M854 63H944Q1005 63 1005 124V207" />
          <path d="M69 785V876Q69 937 130 937H220" />
          <path d="M1005 792V876Q1005 937 944 937H854" />
        </g>
      )}
      <g mask={`url(#${id}-cut)`}>
        <path d="M187 160H424Q428 160 428 164V480L386 526V720L268 856H187Q183 856 183 852V164Q183 160 187 160Z" fill={fill('stem')} mask={`url(#${id}-print)`} />
        <path d="M386 526 722 176Q737 160 757 160H934Q942 161 937 168L592 575 468 697H386Z" fill={fill('arm')} />
        <path d="M656 510 965 848Q970 855 962 856H718Q703 856 693 845L600 748 594 579Z" fill={fill('leg')} />
      </g>
      <path d="M352 792 264 893Q254 905 265 917L279 928Q292 936 303 925L392 825Z" fill={solid} />
      <circle cx="468" cy="697" r="137" fill="none" stroke={solid} strokeWidth="28" />
      <g fill={solid} stroke={solid}>
        <circle cx="470" cy="625" r="8.5" stroke="none" />
        <path d="M465 632H476L479 735Q482 745 504 749Q513 752 514 764H428Q429 752 438 749Q460 745 463 735Z" stroke="none" />
        <path d="M413 645Q441 648 470 643Q499 648 529 645" fill="none" strokeWidth="8" strokeLinecap="round" />
        <path d="M413 648 390 704M413 648 437 704M528 648 504 704M528 648 552 704" fill="none" strokeWidth="4" />
        <path d="M384 704H443Q439 725 414 725Q388 725 384 704ZM498 704H557Q553 725 528 725Q502 725 498 704Z" stroke="none" />
      </g>
    </svg>
  )
}

/** The KATHAN lettering, as drawn in the logo (vector, so no extra font is needed). */
export function KathanLettering({ className, tone = 'brand' }: { className?: string; tone?: Tone }) {
  return (
    <svg viewBox="330 657 877 123" className={cn('h-[15px] w-auto', className)} role="img" aria-label="KATHAN" fill={tone === 'light' ? '#fff' : '#18202a'} fillRule="evenodd">
      <path d="M330 657H358V714L414 657H448L394 712 450 780H415L374 733 358 749V780H330Z" />
      <path d="M536 657H562L622 780H591L579 755H519L507 780H477ZM548 689 526 736H571Z" />
      <path d="M632 657H744V677H702V780H673V677H632Z" />
      <path d="M783 657H811V705H869V657H898V780H869V728H811V780H783Z" />
      <path d="M983 657H1009L1069 780H1038L1026 755H966L954 780H924ZM995 689 973 736H1018Z" />
      <path d="M1097 657H1120L1181 733V657H1207V780H1184L1122 702V780H1097Z" />
    </svg>
  )
}

export function Wordmark({ tagline = true, size = 'md', tone = 'brand', className }: { tagline?: boolean; size?: 'md' | 'lg'; tone?: Tone; className?: string }) {
  const lg = size === 'lg'
  return (
    <div className={cn('flex items-center', lg ? 'gap-3.5' : 'gap-2.5', className)}>
      <KathanMark tone={tone} className={lg ? 'size-14' : 'size-10'} />
      <div className="leading-none">
        <KathanLettering tone={tone} className={lg ? 'h-5' : 'h-[15px]'} />
        {tagline && (
          <div className={cn('whitespace-nowrap font-medium', lg ? 'mt-2 text-[12.5px]' : 'mt-1.5 text-[10.5px]', tone === 'light' ? 'text-white/80' : 'text-muted')}>
            From Statement to Verifiable Evidence
          </div>
        )}
      </div>
    </div>
  )
}
