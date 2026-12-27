import type { MatchDetail, Shot, Side } from '../../api/types'

export interface ShotFilter {
  side?: Side
  playerId?: string
  period?: number
}

export function filterShots(shots: Shot[], { side, playerId, period }: ShotFilter) {
  return shots.filter(
    (shot) =>
      (!side || shot.side === side) &&
      (!playerId || shot.player_id === playerId) &&
      (!period || shot.period === period),
  )
}

export interface ShotTotals {
  /** Null while the xG of a shot is missing. */
  xg: number | null
  shots: number
  onTarget: number
  goals: number
}

export function totalsOf(shots: Shot[]): ShotTotals {
  const goals = shots.filter((shot) => shot.outcome === 'goal').length
  return {
    xg: shots.some((shot) => shot.xg === null) ? null : shots.reduce((sum, shot) => sum + (shot.xg ?? 0), 0),
    shots: shots.length,
    onTarget: goals + shots.filter((shot) => shot.outcome === 'saved').length,
    goals,
  }
}

const PERIOD_LABELS: Record<number, string> = {
  1: '1st half',
  2: '2nd half',
  3: 'Extra time, 1st half',
  4: 'Extra time, 2nd half',
}

export const periodLabel = (period?: number) => (period ? (PERIOD_LABELS[period] ?? `Period ${period}`) : 'Full match')

export const teamName = (match: MatchDetail, side: Side) => (side === 'home' ? match.home_team : match.away_team)

const words = (value: string) => value.replaceAll('_', ' ')

/** For example: 63' Kadıköy United · Efe Gür · right foot · open play · xG 0.48 · goal */
export function describeShot(match: MatchDetail, shot: Shot) {
  return [
    `${shot.minute}' ${teamName(match, shot.side)}`,
    shot.player_name,
    words(shot.body_part),
    words(shot.situation),
    shot.xg === null ? 'xG not available' : `xG ${shot.xg.toFixed(2)}`,
    words(shot.outcome),
  ].join(' · ')
}
