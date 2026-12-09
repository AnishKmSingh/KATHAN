import {
  Archive,
  ChevronDown,
  FileText,
  FolderOpen,
  GanttChart,
  History,
  LayoutDashboard,
  LogOut,
  Network,
  ScanSearch,
  Settings,
  UserRound,
} from 'lucide-react'
import { NavLink, Outlet, useNavigate } from 'react-router'
import { useAuth } from '@/features/auth/AuthContext'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from '@/components/ui/menu'
import { cn } from '@/lib/utils'

const NAV = [
  { to: '/', label: 'Overview', icon: LayoutDashboard, end: true },
  { to: '/cases', label: 'Cases', icon: FolderOpen },
  { to: '/evidence', label: 'Evidence Vault', icon: Archive },
  { to: '/analysis', label: 'Analysis', icon: ScanSearch },
  { to: '/timeline', label: 'Timeline', icon: GanttChart },
  { to: '/network', label: 'Evidence Network', icon: Network },
  { to: '/reports', label: 'Reports', icon: FileText },
  { to: '/audit', label: 'Audit Log', icon: History },
]

export function Logo({ className }: { className?: string }) {
  return (
    <div className={cn('flex items-center gap-2.5', className)}>
      <svg viewBox="0 0 32 32" className="size-7" aria-hidden="true">
        <rect width="32" height="32" rx="8" fill="#0f766e" />
        <path d="M11 8v16M11 16l9-8M11 16l9 8" stroke="#fff" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" fill="none" />
        <circle cx="22.5" cy="16" r="2" fill="#99d3cb" />
      </svg>
      <div className="leading-none">
        <div className="text-[15px] font-bold tracking-[0.14em] text-ink">KATHAN</div>
        <div className="mt-1 text-[10px] font-medium text-muted">Statement → Verifiable Evidence</div>
      </div>
    </div>
  )
}

function NavItem({ to, label, icon: Icon, end }: (typeof NAV)[number]) {
  return (
    <NavLink
      to={to}
      end={end}
      className={({ isActive }) =>
        cn(
          'group flex items-center gap-2.5 rounded-md px-2.5 py-[7px] text-[13.5px] font-medium transition-colors',
          isActive ? 'bg-brand-soft text-brand-strong' : 'text-ink-2 hover:bg-subtle hover:text-ink',
        )
      }
    >
      <Icon className="size-[17px] opacity-80" />
      {label}
    </NavLink>
  )
}

export function AppShell() {
  const { user, logout } = useAuth()
  const navigate = useNavigate()
  const initials = (user?.full_name ?? '?')
    .split(' ')
    .filter(Boolean)
    .slice(-2)
    .map((p) => p[0])
    .join('')

  return (
    <div className="flex h-full">
      <aside className="flex w-[232px] shrink-0 flex-col border-r border-line bg-surface">
        <div className="px-4 pb-4 pt-5">
          <Logo />
        </div>
        <nav className="flex flex-1 flex-col gap-0.5 px-2.5" aria-label="Main">
          {NAV.map((item) => (
            <NavItem key={item.to} {...item} />
          ))}
          <div className="my-2 h-px bg-line" />
          <NavItem to="/settings" label="Settings" icon={Settings} />
        </nav>
        <div className="m-3 rounded-lg border border-line bg-canvas p-3 text-[11px] leading-snug text-muted">
          Investigation-support tool. Findings are leads for human review — never conclusions about guilt or innocence.
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 shrink-0 items-center justify-end gap-3 border-b border-line bg-surface/80 px-6 backdrop-blur">
          <DropdownMenu>
            <DropdownMenuTrigger className="flex items-center gap-2.5 rounded-md px-2 py-1 text-left hover:bg-subtle focus:outline-none">
              <span className="flex size-8 items-center justify-center rounded-full bg-brand text-xs font-semibold text-white">{initials}</span>
              <span className="hidden leading-tight sm:block">
                <span className="block text-[13px] font-medium text-ink">{user?.full_name}</span>
                <span className="block text-[11px] text-muted">{user?.role}</span>
              </span>
              <ChevronDown className="size-3.5 text-muted" />
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-64">
              <div className="px-2 py-2">
                <p className="text-sm font-medium text-ink">{user?.full_name}</p>
                <p className="text-xs text-muted">{user?.email}</p>
                {user?.badge_id && <p className="mt-1 text-xs text-muted">Badge {user.badge_id} · {user.department}</p>}
              </div>
              <DropdownMenuSeparator />
              <DropdownMenuItem onSelect={() => navigate('/settings')}>
                <UserRound /> Profile & settings
              </DropdownMenuItem>
              <DropdownMenuItem
                onSelect={async () => {
                  await logout()
                  navigate('/login')
                }}
              >
                <LogOut /> Sign out
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </header>
        <main className="scroll-thin flex-1 overflow-y-auto">
          <div className="mx-auto max-w-[1400px] px-6 py-6 lg:px-8">
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  )
}
