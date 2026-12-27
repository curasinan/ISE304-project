import type { Side } from '../../api/types'

/** Hex values, so that a pitch also renders outside the page, for example in an exported image. */
export const GRASS = '#2b7347'
export const GRASS_STRIPE = '#317c4f'
export const LINES = '#e8f1ec'

/** Team colours that stand out on the grass. */
export const MARKER_COLORS: Record<Side, string> = { home: '#86f0b4', away: '#ffb27a' }

export const HEAT_COLORS = ['#f7e463', '#f79a2b', '#e3262b']

/** Fill of the player nodes; white text on it is readable. */
export const NODE_COLORS: Record<Side, string> = { home: '#1a7544', away: '#b04a1b' }
