import type { MetricId } from '../../api/types'

/** The colours of two compared players. */
export const PLAYER_COLORS = ['#1f8a50', '#4f6fd0']

export interface Metric {
  id: MetricId
  label: string
  unit?: '%' | ' m'
  decimals?: number
  teamOnly?: boolean
  playerOnly?: boolean
  note?: string
}

/** The metrics of a comparison in the order in which they are shown. */
export const METRICS: Metric[] = [
  { id: 'minutes', label: 'Minutes', playerOnly: true },
  { id: 'possession', label: 'Possession', unit: '%', teamOnly: true, note: 'share of all passes' },
  { id: 'passes', label: 'Passes' },
  { id: 'passing_accuracy', label: 'Passing accuracy', unit: '%' },
  { id: 'progressive_passes', label: 'Progressive passes' },
  { id: 'shots', label: 'Shots' },
  { id: 'shots_on_target', label: 'Shots on target' },
  { id: 'goals', label: 'Goals' },
  { id: 'xg', label: 'xG', decimals: 2 },
  { id: 'ppda', label: 'PPDA', teamOnly: true, note: 'lower = more intensive pressing' },
  { id: 'field_tilt', label: 'Field tilt', unit: '%', teamOnly: true },
]

export const DEFAULT_METRICS: MetricId[] = [
  'possession',
  'passes',
  'passing_accuracy',
  'progressive_passes',
  'shots',
  'xg',
]

export function formatMetric({ unit, decimals }: Metric, value: number | null | undefined) {
  if (value === null || value === undefined) return '–'
  return `${decimals === undefined ? value : value.toFixed(decimals)}${unit ?? ''}`
}

/** Lengths of two bars in percent: percentages on a scale to 100, other metrics compared with the larger value. */
export function barLengths({ unit }: Metric, values: (number | null | undefined)[]) {
  const max = unit === '%' ? 100 : Math.max(...values.map((value) => value ?? 0))
  return values.map((value) => (max > 0 ? ((value ?? 0) / max) * 100 : 0))
}

/** Part of the first value in percent; null when it cannot be told. */
export function splitShare(first: number | null | undefined, second: number | null | undefined) {
  if (first == null || second == null || first + second === 0) return null
  return (first / (first + second)) * 100
}
