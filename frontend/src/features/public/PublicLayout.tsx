import { ArrowRight, Info, Menu, ShieldCheck } from 'lucide-react'
import { useEffect, type ReactNode } from 'react'
import { Link, NavLink, useLocation, useNavigate } from 'react-router'
import { Wordmark } from '@/components/brand/KathanMark'
import { Button } from '@/components/ui/button'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/menu'
import { useAuth } from '@/features/auth/AuthContext'
import { cn } from '@/lib/utils'

const LINKS = [
  { to: '/login', label: 'Why KATHAN' },
  { to: '/how-it-works', label: 'How It Works' },
  { to: '/about', label: 'About' },
]

function PublicNav() {
  const { user } = useAuth()
  const { pathname } = useLocation()
  const navigate = useNavigate()
  const onLanding = pathname === '/login'
  return (
    <header className="relative z-20 border-b border-line bg-canvas">
      <div className="flex h-[72px] items-center justify-between gap-4 px-5 sm:px-8 lg:grid lg:grid-cols-[1fr_auto_1fr] xl:px-[4vw]">
        <Link to="/login" aria-label="KATHAN home" className="rounded-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-ring">
          <Wordmark />
        </Link>
        <nav className="hidden items-center gap-10 self-stretch md:flex" aria-label="Public">
          {LINKS.map((l) => (
            <NavLink
              key={l.to}
              to={l.to}
              className={({ isActive }) =>
                cn(
                  'flex items-center border-b-2 pt-0.5 text-[15px] font-medium transition-colors focus-visible:outline-none focus-visible:text-brand',
                  isActive ? 'border-brand text-brand' : 'border-transparent text-ink hover:text-brand',
                )
              }
            >
              {l.label}
            </NavLink>
          ))}
        </nav>
        <div className="flex items-center justify-end gap-2">
          {onLanding ? (
            <span className="hidden items-center gap-2 rounded-full border border-brand/40 bg-brand-soft/60 px-4 py-2 text-[13px] font-medium text-brand-strong lg:inline-flex">
              <ShieldCheck className="size-4" /> Investigation Support Platform
            </span>
          ) : (
            <Button asChild className="hidden sm:inline-flex">
              <Link to={user ? '/' : '/login'}>
                {user ? 'Open workspace' : 'Sign in'} <ArrowRight />
              </Link>
            </Button>
          )}
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="ghost" size="icon" className="md:hidden" aria-label="Open menu">
                <Menu />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-52">
              {LINKS.map((l) => (
                <DropdownMenuItem key={l.to} onSelect={() => navigate(l.to)}>
                  {l.label}
                </DropdownMenuItem>
              ))}
              {!onLanding && <DropdownMenuItem onSelect={() => navigate(user ? '/' : '/login')}>{user ? 'Open workspace' : 'Sign in'}</DropdownMenuItem>}
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </div>
    </header>
  )
}

export function TrustStatement({ className }: { className?: string }) {
  return (
    <div className={cn('flex flex-col gap-x-6 gap-y-1.5 px-5 py-3.5 sm:flex-row sm:items-center sm:justify-center', className)}>
      <p className="flex items-center gap-2.5 whitespace-nowrap text-[15px] font-semibold text-ink">
        <Info className="size-5 text-brand" strokeWidth={1.75} /> Investigation support, not a verdict.
      </p>
      <span className="hidden h-6 w-px bg-line-strong sm:block" />
      <p className="text-[13px] leading-relaxed text-ink-2">
        KATHAN presents traceable, explainable findings to assist human decision-making. It does not determine guilt or innocence.
      </p>
    </div>
  )
}

/** Shared frame for the pages anyone can open without signing in. */
export function PublicLayout({ children, title, footer = true }: { children: ReactNode; title: string; footer?: boolean }) {
  const { pathname } = useLocation()
  useEffect(() => {
    const previous = document.title
    document.title = title
    window.scrollTo(0, 0)
    return () => {
      document.title = previous
    }
  }, [pathname, title])
  return (
    <div className="flex min-h-dvh flex-col bg-canvas">
      <PublicNav />
      {children}
      {footer && (
        <footer className="border-t border-line bg-surface">
          <TrustStatement className="py-6" />
        </footer>
      )}
    </div>
  )
}
