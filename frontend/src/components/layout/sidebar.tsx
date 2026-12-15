import { SidebarTip } from '@/components/ui/tooltip'
import { Button } from '@/components/ui/button'
import { useWorkspace } from '@/context/workspace-context'
import { isActive, navItems } from '@/lib/navigation'
import { cn } from '@/lib/utils'
import { Building2, PanelLeftClose, PanelLeftOpen } from 'lucide-react'
import { Link, useLocation } from 'react-router-dom'

export function Sidebar() {
  const location = useLocation()
  const {
    sidebarCollapsed,
    toggleSidebar,
    mobileNavOpen,
    setMobileNavOpen,
  } = useWorkspace()
  const showTip = sidebarCollapsed && !mobileNavOpen

  return (
    <aside
      className={cn(
        'fixed inset-y-0 left-0 z-40 flex w-[248px] flex-col bg-navy-900 text-slate-100',
        mobileNavOpen ? 'translate-x-0' : '-translate-x-full',
        'lg:static lg:translate-x-0',
        sidebarCollapsed && 'lg:w-[72px]',
      )}
    >
      <div className={cn('flex items-center gap-2.5 px-3 py-4', sidebarCollapsed && 'lg:justify-center lg:px-2')}>
        <span className="grid h-8 w-8 shrink-0 place-items-center rounded-md bg-white/10 text-sm font-semibold">A</span>
        <span className={cn('min-w-0', sidebarCollapsed && 'lg:hidden')}>
          <span className="block text-sm font-semibold leading-4">ArkSpace</span>
          <span className="block text-[11px] text-slate-400">Single-workspace demo</span>
        </span>
      </div>

      <div className="px-3 pb-3">
        <div
          className={cn(
            'flex w-full items-center gap-2 rounded-md border border-white/10 bg-white/5 px-2.5 py-2 text-left',
            sidebarCollapsed && 'lg:justify-center lg:px-0',
          )}
          role="group"
          aria-label="Current workspace: ArkSpace Demo Workspace. One shared demonstration dataset."
          title="ArkSpace Demo Workspace · One shared dataset"
        >
          <Building2 className="h-4 w-4 shrink-0 text-slate-300" aria-hidden="true" />
          <span className={cn('min-w-0 flex-1', sidebarCollapsed && 'lg:hidden')}>
            <span className="block truncate text-sm font-medium">ArkSpace Demo Workspace</span>
            <span className="block text-[11px] text-slate-400">Single shared dataset</span>
          </span>
        </div>
      </div>

      <nav className="min-h-0 flex-1 space-y-1 overflow-y-auto px-3" aria-label="Primary">
        {navItems.map((item) => {
          const active = isActive(location.pathname, item)
          const Icon = item.icon
          return (
            <SidebarTip key={item.href} label={item.label} enabled={showTip}>
              <Link
                to={item.href}
                aria-current={active ? 'page' : undefined}
                onClick={() => setMobileNavOpen(false)}
                className={cn(
                  'relative flex h-9 items-center gap-2.5 rounded-md px-2.5 text-sm',
                  active ? 'bg-white/10 font-medium text-white' : 'text-slate-300 hover:bg-white/5 hover:text-white',
                )}
              >
                <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span className={cn('truncate', sidebarCollapsed && 'lg:sr-only')}>{item.label}</span>
              </Link>
            </SidebarTip>
          )
        })}
      </nav>

      <div className="space-y-2 border-t border-white/10 p-3">
        <Button
          type="button"
          variant="ghost"
          className="hidden w-full text-slate-300 hover:bg-white/10 hover:text-white lg:inline-flex"
          onClick={toggleSidebar}
          aria-label={sidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
        >
          {sidebarCollapsed ? <PanelLeftOpen className="h-4 w-4" /> : <PanelLeftClose className="h-4 w-4" />}
          <span className={cn(sidebarCollapsed && 'lg:sr-only')}>{sidebarCollapsed ? 'Expand' : 'Collapse'}</span>
        </Button>
        <p className={cn('px-2.5 text-[11px] text-slate-500', sidebarCollapsed && 'lg:hidden')}>Single-workspace demo</p>
      </div>
    </aside>
  )
}
