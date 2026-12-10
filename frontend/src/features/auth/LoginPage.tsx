import { ChartGantt, MessageSquareQuote, Waypoints } from 'lucide-react'
import { Navigate, useLocation, useNavigate } from 'react-router'
import { Wordmark } from '@/components/brand/KathanMark'
import { useAuth } from '@/features/auth/AuthContext'
import { AuthPanel } from '@/features/auth/AuthPanel'
import { InvestigatorIllustration } from '@/features/auth/InvestigatorIllustration'

const HIGHLIGHTS = [
  { icon: MessageSquareQuote, title: 'Understand Statements', text: 'Text, PDFs and recordings become clear, separate claims.' },
  { icon: Waypoints, title: 'Connect Evidence', text: 'Calls, locations and cameras linked to each claim, with reasons.' },
  { icon: ChartGantt, title: 'Reconstruct Timelines', text: 'What was said and what was recorded, on one timeline.' },
]

export function LoginPage() {
  const { user } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const next = (location.state as { from?: string } | null)?.from ?? '/'

  if (user) return <Navigate to={next} replace />

  return (
    <div className="grid min-h-full content-start lg:grid-cols-[1.2fr_1fr] lg:content-stretch">
      <section className="relative flex flex-col overflow-hidden border-b border-line bg-[#faf8f4] px-6 py-8 sm:px-10 lg:border-b-0 lg:border-r lg:px-14 lg:py-10">
        <div aria-hidden="true" className="pointer-events-none absolute -right-32 -top-32 size-[420px] rounded-full bg-brand-soft/60 blur-3xl" />
        <div aria-hidden="true" className="pointer-events-none absolute -bottom-40 -left-24 size-[380px] rounded-full bg-ai-soft/70 blur-3xl" />

        <Wordmark className="relative" />

        <div className="relative mt-10 flex flex-1 flex-col lg:mt-12">
          <h1 className="max-w-xl text-[32px] font-semibold leading-[1.08] tracking-[-0.025em] text-ink sm:text-[40px] xl:text-[46px]">
            Every story leaves a trail.
            <span className="block text-brand">Find what connects it.</span>
          </h1>
          <p className="mt-4 max-w-lg text-[15px] leading-relaxed text-muted sm:text-base">
            KATHAN turns statements and recordings into clear, checkable claims, then places each one beside the calls, locations
            and camera records that relate to it — so you can see what fits, what doesn’t, and why.
          </p>

          <div className="relative my-6 hidden max-w-[600px] flex-1 items-center sm:flex">
            <InvestigatorIllustration className="max-h-[min(38vh,420px)] [@media(max-height:800px)]:max-h-[25vh]" />
          </div>

          <ul className="hidden gap-6 sm:grid sm:grid-cols-3">
            {HIGHLIGHTS.map(({ icon: Icon, title, text }) => (
              <li key={title}>
                <Icon className="size-[18px] text-brand" strokeWidth={1.75} />
                <p className="mt-2.5 text-[13.5px] font-semibold text-ink">{title}</p>
                <p className="mt-1 text-[12.5px] leading-relaxed text-muted">{text}</p>
              </li>
            ))}
          </ul>
        </div>

        <p className="relative mt-6 text-xs text-faint">Investigation support, not a verdict. Every finding is a lead for human review.</p>
      </section>

      <section className="flex items-center justify-center bg-surface p-6 py-10">
        <div className="w-full max-w-sm">
          <AuthPanel onDone={() => navigate(next, { replace: true })} />
        </div>
      </section>
    </div>
  )
}
