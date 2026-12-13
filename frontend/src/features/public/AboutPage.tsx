import { Check, Minus } from 'lucide-react'
import board from '@/assets/board.webp'
import { KathanMark } from '@/components/brand/KathanMark'
import { PublicLayout } from './PublicLayout'

const PRINCIPLES = [
  { title: 'Clarity over complexity', text: 'Bring scattered information into an organised investigation workspace.' },
  { title: 'Connections over isolated records', text: 'Help investigators examine relationships between statements, claims and digital evidence.' },
  { title: 'Explainability over assumptions', text: 'Present findings with their supporting sources, limitations and context.' },
]

const SUPPORTS = ['Organises statements and digital records in one case', 'Compares claims with records and explains each comparison', 'Keeps every finding linked to its source', 'Records each review decision in the audit log']
const LEAVES = ['Decide who is telling the truth', 'Establish guilt or innocence', 'Prove who was holding a phone or device', 'Replace professional forensic examination']

export function AboutPage() {
  return (
    <PublicLayout title="About — KATHAN">
      <main>
        <section className="mx-auto grid max-w-[1240px] items-center gap-x-16 gap-y-10 px-5 py-14 sm:px-8 lg:grid-cols-[1.25fr_1fr] lg:py-20">
          <div>
            <h1 className="max-w-[17ch] text-[clamp(2rem,5.4vw,3.5rem)] font-bold leading-[1.08] tracking-[-0.035em] text-ink">
              The challenge isn’t always finding evidence. <span className="text-brand-strong">It’s understanding how it connects.</span>
            </h1>
            <div className="mt-8 max-w-[60ch] space-y-4 text-base leading-[1.75] text-ink-2">
              <p>Modern investigations can involve enormous amounts of information scattered across statements, recordings, devices, locations and digital records.</p>
              <p>
                Understanding these sources individually is only one part of the challenge. Examining how they relate, identifying inconsistencies and
                reconstructing events can require significant manual effort.
              </p>
              <p className="font-medium text-ink">KATHAN was conceived to help address this challenge.</p>
            </div>
          </div>
          <img
            src={board}
            alt="An investigation board with a statement, CCTV, location, audio, call records and Wi-Fi logs joined by thread"
            className="aspect-[4/3] w-full rounded-2xl object-cover object-[50%_20%] shadow-pop lg:aspect-[4/5]"
          />
        </section>

        <section className="bg-brand-strong text-white">
          <div className="mx-auto flex max-w-[1240px] flex-col gap-8 px-5 py-16 sm:px-8 md:flex-row md:items-center md:gap-14 lg:py-20">
            <KathanMark tone="light" className="size-24 lg:size-32" />
            <div>
              <h2 className="text-[15px] font-medium text-white/75">Our Mission</h2>
              <p className="mt-3 max-w-[34ch] text-[clamp(1.4rem,2.9vw,2.1rem)] font-semibold leading-[1.3] tracking-[-0.02em]">
                To make complex digital evidence easier to organise, examine and understand through structured, explainable and source-traceable investigative
                support.
              </p>
            </div>
          </div>
        </section>

        <section className="mx-auto max-w-[1240px] px-5 py-16 sm:px-8 lg:py-24">
          <h2 className="text-[clamp(1.6rem,3vw,2.25rem)] font-bold tracking-[-0.03em] text-ink">Why KATHAN Exists</h2>
          <dl className="mt-8 divide-y divide-line-strong border-y border-line-strong">
            {PRINCIPLES.map((p) => (
              <div key={p.title} className="grid gap-x-12 gap-y-2 py-7 md:grid-cols-2 md:items-baseline">
                <dt className="text-xl font-semibold tracking-[-0.02em] text-ink">{p.title}</dt>
                <dd className="text-base leading-relaxed text-ink-2">{p.text}</dd>
              </div>
            ))}
          </dl>
        </section>

        <section className="border-t border-line bg-surface">
          <div className="mx-auto grid max-w-[1240px] gap-x-16 gap-y-10 px-5 py-16 sm:px-8 lg:grid-cols-[1fr_1.25fr] lg:py-24">
            <div>
              <h2 className="text-[15px] font-medium text-brand-strong">Our Philosophy</h2>
              <p className="mt-3 max-w-[18ch] text-[clamp(1.6rem,3vw,2.25rem)] font-bold leading-[1.2] tracking-[-0.03em] text-ink">
                Technology should assist investigation, never replace judgement.
              </p>
              <p className="mt-5 max-w-[46ch] text-base leading-relaxed text-ink-2">
                KATHAN supports investigators rather than making decisions on their behalf. It does not establish guilt or innocence.
              </p>
            </div>
            <div className="grid gap-x-10 gap-y-8 sm:grid-cols-2">
              <div>
                <h3 className="border-b border-line-strong pb-3 text-[15px] font-semibold text-ink">What KATHAN does</h3>
                <ul className="mt-4 space-y-3.5">
                  {SUPPORTS.map((x) => (
                    <li key={x} className="flex gap-3 text-[14.5px] leading-relaxed text-ink-2">
                      <Check className="mt-1 size-4 shrink-0 text-brand" /> {x}
                    </li>
                  ))}
                </ul>
              </div>
              <div>
                <h3 className="border-b border-line-strong pb-3 text-[15px] font-semibold text-ink">What it does not do</h3>
                <ul className="mt-4 space-y-3.5">
                  {LEAVES.map((x) => (
                    <li key={x} className="flex gap-3 text-[14.5px] leading-relaxed text-ink-2">
                      <Minus className="mt-1 size-4 shrink-0 text-muted" /> {x}
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          </div>
        </section>
      </main>
    </PublicLayout>
  )
}
