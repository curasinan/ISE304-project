import type { ScoutingPlayer } from '../../api/types'
import type { Metric } from '../matches/metrics'

/** The measures of a profile in the order in which they are shown; the last three are not per 90 minutes. */
export const PROFILE_METRICS: Metric[] = [
  { id: 'passes', label: 'Passes', decimals: 1 },
  { id: 'progressive_passes', label: 'Progressive passes', decimals: 1 },
  { id: 'shots', label: 'Shots', decimals: 1 },
  { id: 'xg', label: 'xG', decimals: 2 },
  { id: 'defensive_actions', label: 'Defensive actions', decimals: 1, note: 'tackles and interceptions' },
  { id: 'clearances', label: 'Clearances', decimals: 1 },
  { id: 'dribbles', label: 'Dribbles', decimals: 1, note: 'attempts' },
  { id: 'passing_accuracy', label: 'Passing accuracy', unit: '%', decimals: 1 },
  { id: 'advance', label: 'Distance from the own goal line', unit: ' m', decimals: 0, note: 'where the passes start' },
  { id: 'width', label: 'Distance from the middle of the pitch', unit: ' m', decimals: 0, note: 'where the passes start' },
]

/** For example "LCB · Northland · Sample League · 2024/2025". */
export const describePlayer = ({ position, team, competition, season }: ScoutingPlayer) =>
  [position, team, competition, season].filter(Boolean).join(' · ')
