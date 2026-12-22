import { Users, Bell, Archive, Cctv, ChevronDown, FileText, FolderOpen, GanttChart, History, LayoutDashboard, LogOut, Menu, Network, Plus, ScanSearch, Search, Settings, UserRound, X, type LucideIcon } from 'lucide-react'
import { Dialog as DialogPrimitive } from 'radix-ui'
import { Suspense, useEffect, useState } from 'react'
import { Link, NavLink, Outlet, useNavigate } from 'react-router'
import { Wordmark } from '@/components/brand/KathanMark'
import { LoadingBlock } from '@/components/common'
import { Button } from '@/components/ui/button'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from '@/components/ui/menu'
import { useAuth } from '@/features/auth/AuthContext'
import { api } from '@/lib/api'
import { useApi } from '@/hooks/useApi'
import { cn } from '@/lib/utils'

interface NavEntry {
  to: string
  label: string
  icon: LucideIcon
  end?: boolean
}

const NAV: { heading: string; items: NavEntry[] }[] = [
  {
    heading: 'Workspace',
    items: [
      { to: '/', label: 'Dashboard', icon: LayoutDashboard, end: true },
      { to: '/department', label: 'My Department', icon: Users },
      { to: '/cases', label: 'Cases', icon: FolderOpen },
      { to: '/evidence', label: 'Evidence Vault', icon: Archive },
    ],
  },
  {
    heading: 'Examine',
    items: [
      { to: '/analysis', label: 'Analysis & Findings', icon: ScanSearch },
      { to: '/search', label: 'Search Across Cases', icon: Search },
      { to: '/video', label: 'AI Video Intelligence', icon: Cctv },
      { to: '/network', label: 'Evidence Map', icon: Network },
      { to: '/timeline', label: 'Timeline', icon: GanttChart },
    ],
  },
  {
    heading: 'Record',
    items: [
      { to: '/reports', label: 'Reports', icon: FileText },
      { to: '/audit', label: 'Audit Log', icon: History },
      { to: '/settings', label: 'Settings', icon: Settings },
    ],
  },
]

function Sidebar({ onNavigate }: { onNavigate?: () => void }) {
  return (
    <>
      <nav className="scroll-thin flex-1 space-y-6 overflow-y-auto px-3 pb-4" aria-label="Main">
        {NAV.map((group) => (
          <div key={group.heading}>
            <p className="mb-1.5 px-3 text-[11px] font-semibold text-faint">{group.heading}</p>
            <ul className="space-y-0.5">
              {group.items.map(({ to, label, icon: Icon, end }) => (
                <li key={to}>
                  <NavLink
                    to={to}
                    end={end}
                    onClick={onNavigate}
                    className={({ isActive }) =>
                      cn(
                        'flex items-center gap-3 rounded-md px-3 py-2 text-[13.5px] font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-ring',
                        isActive ? 'bg-brand text-white shadow-card' : 'text-ink-2 hover:bg-subtle hover:text-ink',
                      )
                    }
                  >
                    <Icon className="size-[17px]" strokeWidth={1.8} />
                    {label}
                  </NavLink>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </nav>
      <p className="border-t border-line px-6 py-4 text-[11.5px] leading-relaxed text-muted">
        <span className="font-semibold text-ink-2">Investigation support, not a verdict.</span> Every finding needs human review.
      </p>
    </>
  )
}

interface EvidenceNotice {
  id: string
  case_id: string | null
  item_id: string | null
  message: string
  read_at: string | null
}

function Notifications() {
  const navigate = useNavigate()
  const { data, reload, error } = useApi(() => api.get<EvidenceNotice[]>('/notifications').then((r) => r.data))
  useEffect(() => {
    const timer = window.setInterval(reload, 60000)
    return () => window.clearInterval(timer)
  }, [reload])
  const unread = data?.filter((notice) => !notice.read_at).length ?? 0
  return (
    <DropdownMenu onOpenChange={(open) => { if (open) void reload() }}>
      <DropdownMenuTrigger aria-label={`Notifications, ${unread} unread`} className="relative rounded-md p-2 hover:bg-subtle">
        <Bell className="size-5" />
        {unread > 0 && <span className="absolute -right-1 -top-1 rounded-full bg-brand px-1.5 text-xs text-white">{unread}</span>}
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="max-h-96 w-80 max-w-[90vw] overflow-y-auto">
        <p className="px-2 py-2 text-sm font-semibold">Notifications</p>
        <DropdownMenuSeparator />
        {error ? <p className="p-2 text-sm text-danger">{error}</p> : data?.length ? data.map((notice) => (
          <DropdownMenuItem key={notice.id} className={cn('whitespace-normal break-words py-3', !notice.read_at && 'bg-brand-soft font-semibold')}
            onSelect={() => {
              navigate(notice.item_id ? `/cases/${notice.case_id}/evidence?item=${notice.item_id}`
                : notice.case_id ? `/cases/${notice.case_id}` : '/department')
              if (!notice.read_at) void api.post(`/notifications/${notice.id}/read`).then(reload, reload)
            }}>
            {notice.message}
          </DropdownMenuItem>
        )) : <p className="p-2 text-sm text-muted">{data ? 'No notifications yet' : 'Loading...'}</p>}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

export function AppShell() {
  const { user, logout, canCreate } = useAuth()
  const navigate = useNavigate()
  const [menuOpen, setMenuOpen] = useState(false)
  const parts = (user?.full_name ?? '?').split(' ').filter(Boolean)
  const initials = (parts[0]?.[0] ?? '?') + (parts.length > 1 ? parts[parts.length - 1][0] : '')

  return (
    <div className="flex h-dvh">
      <aside className="hidden w-[276px] shrink-0 flex-col border-r border-line bg-surface lg:flex">
        <Link to="/" className="px-4 pb-6 pt-5" aria-label="KATHAN dashboard">
          <Wordmark />
        </Link>
        <Sidebar />
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-16 shrink-0 items-center gap-3 border-b border-line bg-surface px-4 sm:px-6 lg:px-8">
          <DialogPrimitive.Root open={menuOpen} onOpenChange={setMenuOpen}>
            <DialogPrimitive.Trigger asChild>
              <Button variant="ghost" size="icon" className="-ml-2 lg:hidden" aria-label="Open menu">
                <Menu />
              </Button>
            </DialogPrimitive.Trigger>
            <DialogPrimitive.Portal>
              <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-ink/30" />
              <DialogPrimitive.Content className="fixed inset-y-0 left-0 z-50 flex w-[280px] max-w-[85vw] flex-col bg-surface shadow-pop focus:outline-none">
                <DialogPrimitive.Title className="sr-only">Menu</DialogPrimitive.Title>
                <DialogPrimitive.Description className="sr-only">Main navigation</DialogPrimitive.Description>
                <div className="flex items-center justify-between px-5 pb-6 pt-5">
                  <Wordmark tagline={false} />
                  <DialogPrimitive.Close asChild>
                    <Button variant="ghost" size="icon-sm" aria-label="Close menu">
                      <X />
                    </Button>
                  </DialogPrimitive.Close>
                </div>
                <Sidebar onNavigate={() => setMenuOpen(false)} />
              </DialogPrimitive.Content>
            </DialogPrimitive.Portal>
          </DialogPrimitive.Root>
          <Link to="/" className="lg:hidden" aria-label="KATHAN dashboard">
            <Wordmark tagline={false} />
          </Link>
          <p className="hidden text-[13px] text-muted lg:block">Investigation workspace</p>

          <div className="ml-auto flex items-center gap-2 sm:gap-3">
            {canCreate && <Button asChild size="sm" variant="secondary" className="hidden sm:inline-flex">
              <Link to="/cases/new">
                <Plus /> New case
              </Link>
            </Button>}
            <Notifications key={user?.id} />
            <DropdownMenu>
              <DropdownMenuTrigger aria-label="Account menu" className="flex items-center gap-2.5 rounded-md px-1.5 py-1 text-left transition-colors hover:bg-subtle focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-ring">
                <span className="flex size-9 items-center justify-center rounded-full bg-brand-strong text-xs font-semibold uppercase text-white">{initials}</span>
                <span className="hidden leading-tight md:block">
                  <span className="block text-[13px] font-medium text-ink">{user?.full_name}</span>
                  <span className="block text-[11.5px] text-muted">{user?.badge_id ?? user?.role}</span>
                </span>
                <ChevronDown className="size-3.5 text-muted" />
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="w-64">
                <div className="px-2 py-2">
                  <p className="text-sm font-medium text-ink">{user?.full_name}</p>
                  <p className="truncate text-xs text-muted">{user?.email}</p>
                  {user?.badge_id && <p className="mt-1 text-xs text-muted">Investigator ID {user.badge_id}</p>}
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
          </div>
        </header>
        <main className="scroll-thin flex-1 overflow-y-auto">
          <div className="mx-auto max-w-[1400px] px-4 py-6 sm:px-6 lg:px-8 lg:py-8">
            <Suspense fallback={<LoadingBlock rows={6} />}>
              <Outlet />
            </Suspense>
          </div>
        </main>
      </div>
    </div>
  )
}
