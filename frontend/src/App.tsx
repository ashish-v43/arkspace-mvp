import { Sidebar } from '@/components/layout/sidebar'
import { Button } from '@/components/ui/button'
import { WorkspaceProvider, useWorkspace } from '@/context/workspace-context'
import { pageTitle } from '@/lib/navigation'
import { Menu } from 'lucide-react'
import { Route, Routes, useLocation } from 'react-router-dom'
import { AssistantPage } from '@/pages/assistant-page'
import { DashboardPage } from '@/pages/dashboard-page'
import { EvidencePage } from '@/pages/evidence-page'
import { CompliancePage } from '@/pages/compliance-page'
import { FindingsPage } from '@/pages/findings-page'
import { GapAnalysisPage } from '@/pages/gap-analysis-page'
import { ReportsPage } from '@/pages/reports-page'

export default function App() {
  return (
    <WorkspaceProvider>
      <AppShell />
    </WorkspaceProvider>
  )
}

function AppShell() {
  const { setMobileNavOpen } = useWorkspace()
  const location = useLocation()

  return (
    <div className="min-h-screen bg-canvas lg:flex">
      <Sidebar />
      <div className="min-w-0 flex-1">
        <header className="sticky top-0 z-30 flex h-16 items-center gap-3 border-b border-slate-200 bg-white/95 px-4 backdrop-blur lg:px-7">
          <Button variant="ghost" size="icon" className="lg:hidden" onClick={() => setMobileNavOpen(true)} aria-label="Open navigation">
            <Menu className="h-5 w-5" />
          </Button>
          <div>
            <p className="text-sm font-semibold text-slate-900">{pageTitle(location.pathname)}</p>
          </div>
        </header>
        <main className="mx-auto w-full max-w-7xl px-4 py-6 lg:px-7">
          <Routes>
            <Route path="/" element={<DashboardPage />} />
            <Route path="/evidence" element={<EvidencePage />} />
            <Route path="/assistant" element={<AssistantPage />} />
            <Route path="/compliance" element={<CompliancePage />} />
            <Route path="/gaps" element={<GapAnalysisPage />} />
            <Route path="/findings" element={<FindingsPage />} />
            <Route path="/reports" element={<ReportsPage />} />
            <Route path="*" element={<DashboardPage />} />
          </Routes>
        </main>
      </div>
    </div>
  )
}
