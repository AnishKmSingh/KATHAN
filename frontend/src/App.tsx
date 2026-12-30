import { lazy, Suspense, type ReactNode } from 'react'
import { createBrowserRouter, Navigate, RouterProvider, useLocation } from 'react-router'
import { BrandLoader } from '@/components/common'
import { useAuth } from '@/features/auth/AuthContext'
import { CaseLayout, useCase } from '@/features/cases/CaseLayout'
import { LandingPage } from '@/features/public/LandingPage'
import { AppShell } from '@/layouts/AppShell'

// Each page is downloaded the first time it is opened, so the sign-in page loads quickly.
const AnalysisPage = lazy(() => import('@/features/analysis/AnalysisPages').then((m) => ({ default: m.AnalysisPage })))
const AskKathanTab = lazy(() => import('@/features/assistant/AskKathan').then((m) => ({ default: m.AskKathanTab })))
const AnalysisTab = lazy(() => import('@/features/analysis/AnalysisPages').then((m) => ({ default: m.AnalysisTab })))
const AccessTab = lazy(() => import('@/features/cases/AccessTab').then((m) => ({ default: m.AccessTab })))
const ActivityTab = lazy(() => import('@/features/audit/AuditPage').then((m) => ({ default: m.ActivityTab })))
const AuditPage = lazy(() => import('@/features/audit/AuditPage').then((m) => ({ default: m.AuditPage })))
const CaseOverviewTab = lazy(() => import('@/features/cases/CaseOverviewTab').then((m) => ({ default: m.CaseOverviewTab })))
const CasePickerPage = lazy(() => import('@/features/cases/CasePickerPage').then((m) => ({ default: m.CasePickerPage })))
const CasesPage = lazy(() => import('@/features/cases/CasesPage').then((m) => ({ default: m.CasesPage })))
const ArchivedCasesPage = lazy(() => import('@/features/cases/ArchivedCasesPage').then((m) => ({ default: m.ArchivedCasesPage })))
const NewCasePage = lazy(() => import('@/features/cases/NewCasePage').then((m) => ({ default: m.NewCasePage })))
const ClaimsTab = lazy(() => import('@/features/claims/ClaimsTab').then((m) => ({ default: m.ClaimsTab })))
const DepartmentPage = lazy(() => import('@/features/auth/DepartmentPage'))
const DashboardPage = lazy(() => import('@/features/dashboard/DashboardPage').then((m) => ({ default: m.DashboardPage })))
const GapsTab = lazy(() => import('@/features/gaps/GapsTab').then((m) => ({ default: m.GapsTab })))
const EvidenceTab = lazy(() => import('@/features/evidence/EvidencePages').then((m) => ({ default: m.EvidenceTab })))
const EvidenceVaultPage = lazy(() => import('@/features/evidence/EvidencePages').then((m) => ({ default: m.EvidenceVaultPage })))
const NetworkView = lazy(() => import('@/features/network/NetworkView').then((m) => ({ default: m.NetworkView })))
const AboutPage = lazy(() => import('@/features/public/AboutPage').then((m) => ({ default: m.AboutPage })))
const HowItWorksPage = lazy(() => import('@/features/public/HowItWorksPage').then((m) => ({ default: m.HowItWorksPage })))
const VideoIntelligencePage = lazy(() => import('@/features/videoIntel/VideoIntelligencePage').then((m) => ({ default: m.VideoIntelligencePage })))
const SearchAcrossCasesPage = lazy(() => import('@/features/crossCase/SearchAcrossCasesPage').then((m) => ({ default: m.SearchAcrossCasesPage })))
const ReportsPage = lazy(() => import('@/features/reports/ReportPages').then((m) => ({ default: m.ReportsPage })))
const ReportsTab = lazy(() => import('@/features/reports/ReportPages').then((m) => ({ default: m.ReportsTab })))
const SettingsPage = lazy(() => import('@/features/settings/SettingsPage').then((m) => ({ default: m.SettingsPage })))
const StatementsTab = lazy(() => import('@/features/statements/StatementsTab').then((m) => ({ default: m.StatementsTab })))
const TimelineView = lazy(() => import('@/features/timeline/TimelineView').then((m) => ({ default: m.TimelineView })))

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
      { path: 'department', element: <DepartmentPage /> },
      { path: 'cases', element: <CasesPage /> },
      { path: 'cases/new', element: <NewCasePage /> },
      { path: 'cases/archived', element: <ArchivedCasesPage /> },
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
          { path: 'gaps', element: <GapsTab /> },
          { path: 'timeline', element: <CaseTimelineTab /> },
          { path: 'ask', element: <AskKathanTab /> },
          { path: 'network', element: <CaseNetworkTab /> },
          { path: 'reports', element: <ReportsTab /> },
          { path: 'activity', element: <ActivityTab /> },
          { path: 'access', element: <AccessTab /> },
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
            description="Who is involved, what was claimed, and which records relate to each claim. Every link shows what it is based on."
            tab="network"
            render={(c) => <NetworkView caseId={c.id} timezone={c.timezone} />}
          />
        ),
      },
      { path: 'search', element: <SearchAcrossCasesPage /> },
      { path: 'video', element: <VideoIntelligencePage /> },
      { path: 'reports', element: <ReportsPage /> },
      { path: 'audit', element: <AuditPage /> },
      { path: 'settings', element: <SettingsPage /> },
      { path: '*', element: <Navigate to="/" replace /> },
    ],
  },
])

export default function App() {
  return (
    <Suspense fallback={<BrandLoader label="Loading…" />}>
      <RouterProvider router={router} />
    </Suspense>
  )
}
