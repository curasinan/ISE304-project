import { ChartColumn, Files, LayoutGrid, Search, Settings, Sparkles, Upload, type LucideIcon } from 'lucide-react'
import type { Access } from '../../auth/access'

export interface NavItem {
  path: string
  label: string
  icon: LucideIcon
  allow: Access[]
}

/** The menu; the routes in App.tsx use the same access lists. */
export const NAV_ITEMS: NavItem[] = [
  { path: '/team', label: 'Team', icon: LayoutGrid, allow: ['coach', 'analyst', 'player'] },
  { path: '/matches', label: 'Matches', icon: ChartColumn, allow: ['coach', 'analyst', 'player'] },
  { path: '/import', label: 'Import', icon: Upload, allow: ['coach', 'analyst'] },
  { path: '/analyst', label: 'AI analyst', icon: Sparkles, allow: ['coach', 'analyst'] },
  { path: '/reports', label: 'Reports', icon: Files, allow: ['coach', 'analyst', 'player'] },
  { path: '/scouting', label: 'Scouting', icon: Search, allow: ['coach', 'analyst'] },
  { path: '/admin', label: 'Admin panel', icon: Settings, allow: ['admin'] },
]
