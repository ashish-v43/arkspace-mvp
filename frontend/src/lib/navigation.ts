import { ClipboardCheck, FolderClosed, LayoutDashboard, MessagesSquare, ClipboardList, ScanSearch, FileBarChart2, type LucideIcon } from 'lucide-react'

export type NavItem = {
  href: string
  label: string
  icon: LucideIcon
  end?: boolean
}

export const navItems: NavItem[] = [
  { href: '/', label: 'Dashboard', icon: LayoutDashboard, end: true },
  { href: '/evidence', label: 'Evidence Vault', icon: FolderClosed },
  { href: '/compliance', label: 'Compliance Assessment', icon: ClipboardCheck },
  { href: '/gaps', label: 'Compliance Gap Analysis', icon: ScanSearch },
  { href: '/findings', label: 'Findings & Remediation', icon: ClipboardList },
  { href: '/reports', label: 'Reports', icon: FileBarChart2 },
  { href: '/assistant', label: 'AI Assistant', icon: MessagesSquare },
]

export function pageTitle(pathname: string) {
  const match = navItems.find((item) =>
    item.end ? pathname === item.href : pathname === item.href || pathname.startsWith(`${item.href}/`),
  )
  return match?.label ?? 'Overview'
}

export function isActive(pathname: string, item: NavItem) {
  return item.end ? pathname === item.href : pathname === item.href || pathname.startsWith(`${item.href}/`)
}
