import type { ReactNode } from 'react'
import { createBrowserRouter, Navigate, RouterProvider, useLocation } from 'react-router'
import { BrandLoader } from '@/components/common'
import { AnalysisPage, AnalysisTab } from '@/features/analysis/AnalysisPages'
import { ActivityTab, AuditPage } from '@/features/audit/AuditPage'
import { useAuth } from '@/features/auth/AuthContext'
import { CaseLayout, useCase } from '@/features/cases/CaseLayout'
import { CaseOverviewTab } from '@/features/cases/CaseOverviewTab'
import { CasePickerPage } from '@/features/cases/CasePickerPage'
import { CasesPage } from '@/features/cases/CasesPage'
import { NewCasePage } from '@/features/cases/NewCasePage'
import { ClaimsTab } from '@/features/claims/ClaimsTab'
import { DashboardPage } from '@/features/dashboard/DashboardPage'
import { EvidenceTab, EvidenceVaultPage } from '@/features/evidence/EvidencePages'
import { NetworkView } from '@/features/network/NetworkView'
import { AboutPage } from '@/features/public/AboutPage'
import { HowItWorksPage } from '@/features/public/HowItWorksPage'
import { LandingPage } from '@/features/public/LandingPage'
import { ReportsPage, ReportsTab } from '@/features/reports/ReportPages'
import { SettingsPage } from '@/features/settings/SettingsPage'
import { StatementsTab } from '@/features/statements/StatementsTab'
import { TimelineView } from '@/features/timeline/TimelineView'
import { AppShell } from '@/layouts/AppShell'

function RequireAuth({ children }: { children: ReactNode }) {
  const { user, ready } = useAuth()
  const location = useLocation()
  if (!ready) return <BrandLoader />
  if (!user) return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />
  return <>{children}</>
}

function CaseTimelineTab() {
  const { caseData } = useCase()
  return <TimelineView caseId={caseData.id} timezone={caseData.timezone} />
}

function CaseNetworkTab() {
  const { caseData } = useCase()
  return <NetworkView caseId={caseData.id} timezone={caseData.timezone} />
}

const router = createBrowserRouter([
  { path: '/login', element: <LandingPage /> },
  { path: '/how-it-works', element: <HowItWorksPage /> },
  { path: '/about', element: <AboutPage /> },
  {
    path: '/',
    element: (
      <RequireAuth>
        <AppShell />
      </RequireAuth>
    ),
    children: [
      { index: true, element: <DashboardPage /> },
      { path: 'cases', element: <CasesPage /> },
      { path: 'cases/new', element: <NewCasePage /> },
      {
        path: 'cases/:caseId',
        element: <CaseLayout />,
        children: [
          { index: true, element: <Navigate to="overview" replace /> },
          { path: 'overview', element: <CaseOverviewTab /> },
          { path: 'statements', element: <StatementsTab /> },
          { path: 'evidence', element: <EvidenceTab /> },
          { path: 'claims', element: <ClaimsTab /> },
          { path: 'analysis', element: <AnalysisTab /> },
          { path: 'timeline', element: <CaseTimelineTab /> },
          { path: 'network', element: <CaseNetworkTab /> },
          { path: 'reports', element: <ReportsTab /> },
          { path: 'activity', element: <ActivityTab /> },
        ],
      },
      { path: 'evidence', element: <EvidenceVaultPage /> },
      { path: 'analysis', element: <AnalysisPage /> },
      {
        path: 'timeline',
        element: (
          <CasePickerPage
            title="Timeline"
            description="Claimed events and recorded events on one chronological axis. Inferred times are never shown as recorded timestamps."
            tab="timeline"
            render={(c) => <TimelineView caseId={c.id} timezone={c.timezone} />}
          />
        ),
      },
      {
        path: 'network',
        element: (
          <CasePickerPage
            title="Evidence Map"
            description="People, statements, claims, records, devices and places — every relationship labelled with its basis."
            tab="network"
            render={(c) => <NetworkView caseId={c.id} timezone={c.timezone} />}
          />
        ),
      },
      { path: 'reports', element: <ReportsPage /> },
      { path: 'audit', element: <AuditPage /> },
      { path: 'settings', element: <SettingsPage /> },
      { path: '*', element: <Navigate to="/" replace /> },
    ],
  },
])

export default function App() {
  return <RouterProvider router={router} />
}
