import { ArrowRight, FileText, Layers, Link2, Waypoints } from 'lucide-react'
import { Link, Navigate, useLocation, useNavigate } from 'react-router'
import board from '@/assets/board.webp'
import hero from '@/assets/hero.webp'
import { Button } from '@/components/ui/button'
import { useAuth } from '@/features/auth/AuthContext'
import { AuthPanel } from '@/features/auth/AuthPanel'
import { PublicLayout, TrustStatement } from './PublicLayout'

const THEMES = [
  { icon: FileText, label: 'Organise statements' },
  { icon: Link2, label: 'Relate digital evidence' },
  { icon: Waypoints, label: 'Reconstruct events' },
]

const BOARD_ALT = 'An investigation board: a statement, CCTV, GPS location, audio, call records and Wi-Fi logs pinned up and joined by red thread'

/** Public landing page (/login): the problem KATHAN addresses, next to the investigator sign-in. */
export function LandingPage() {
  const { user } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const next = (location.state as { from?: string } | null)?.from ?? '/'

  if (user) return <Navigate to={next} replace />

  return (
    <PublicLayout title="KATHAN — From Statement to Verifiable Evidence" footer={false}>
      <main className="relative isolate flex flex-1 flex-col overflow-hidden">
        {/* Wide screens: the scene sits behind the headline and the sign-in card */}
        <div className="absolute inset-0 -z-10 hidden xl:block">
          <img src={hero} alt={BOARD_ALT} className="size-full object-cover" />
          <div className="absolute inset-y-0 left-0 w-[46%] bg-gradient-to-r from-canvas/90 via-canvas/60 to-transparent" />
        </div>

        <div className="grid flex-1 items-center gap-x-12 gap-y-10 px-5 py-10 sm:px-8 md:py-12 lg:grid-cols-[minmax(0,1fr)_400px] xl:grid-cols-[minmax(0,1fr)_clamp(390px,27.5vw,480px)] xl:py-5 xl:pl-[4.2vw] xl:pr-[3vw]">
          <section>
            <p className="inline-flex items-center gap-2.5 rounded-full border border-line-strong bg-surface/80 px-4 py-2 text-[13px] font-medium text-brand-strong">
              <Layers className="size-4" /> Digital investigation intelligence
            </p>
            <h1 className="mt-7 text-[clamp(1.4rem,6.6vw,2.75rem)] font-bold leading-[1.18] tracking-[-0.03em] text-ink lg:text-[2.5rem] xl:text-[clamp(1.9rem,2.5vw,3.1rem)]">
              <span className="block">Multiple statements.</span>
              <span className="block">Disparate digital records.</span>
              <span className="block text-brand-strong">A complex story to untangle.</span>
            </h1>
            <p className="mt-5 max-w-[34rem] text-base leading-relaxed text-ink-2 xl:max-w-[31vw] xl:text-[clamp(0.95rem,1.12vw,1.2rem)]">
              KATHAN brings statements, recordings and digital evidence together, helps uncover their connections and presents explainable findings for
              investigator review.
            </p>
            <ul className="mt-8 grid max-w-[27rem] grid-cols-3 gap-x-5">
              {THEMES.map(({ icon: Icon, label }) => (
                <li key={label}>
                  <Icon className="size-6 text-brand-strong" strokeWidth={1.75} />
                  <p className="mt-2.5 text-[14.5px] font-medium leading-snug text-ink">{label}</p>
                </li>
              ))}
            </ul>
            <Button asChild size="xl" className="mt-9 hidden sm:inline-flex">
              <Link to="/how-it-works">
                Explore KATHAN <ArrowRight />
              </Link>
            </Button>
          </section>

          <section aria-label="Investigator access" className="w-full max-w-[480px] justify-self-center rounded-2xl border border-line bg-surface p-6 shadow-pop sm:p-8 lg:justify-self-end">
            <AuthPanel onDone={() => navigate(next, { replace: true })} />
          </section>
        </div>

        {/* Smaller screens: the scene becomes a picture below the form */}
        <picture className="xl:hidden">
          <source media="(min-width: 700px)" srcSet={hero} />
          <img src={board} alt={BOARD_ALT} className="h-[420px] w-full object-cover md:h-[400px]" loading="lazy" />
        </picture>

        <TrustStatement className="border-t border-line bg-surface xl:mx-[2vw] xl:mb-4 xl:rounded-xl xl:border-0 xl:bg-surface/85 xl:shadow-card xl:backdrop-blur-md" />
      </main>
    </PublicLayout>
  )
}
