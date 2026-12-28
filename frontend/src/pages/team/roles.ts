import type { Role } from '../../api/types'

export const ROLES: Role[] = ['coach', 'analyst', 'player']

export const ROLE_TEXT: Record<Role, string> = {
  coach: 'Coach: manages the team, its members and its reports.',
  analyst: 'Analyst: metrics, AI analyst and scouting reports.',
  player: 'Player: read-only, sees the matches and the reports that a coach shares.',
}

export const ROLE_COLORS: Record<Role, string> = {
  coach: 'bg-brand-50 text-brand-700',
  analyst: 'bg-blue-50 text-blue-900',
  player: 'bg-amber-50 text-amber-900',
}
