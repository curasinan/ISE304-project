import type { Side } from '../../api/types'

/** Metres; every pitch drawing uses them as its units. */
export const PITCH_LENGTH = 105
export const PITCH_WIDTH = 68

export interface Point {
  x: number
  y: number
}

/** The data has every team attacking to the right; on a shared pitch the away team attacks to the left. */
export function toSharedPitch(side: Side, { x, y }: Point): Point {
  return side === 'home' ? { x, y } : { x: PITCH_LENGTH - x, y: PITCH_WIDTH - y }
}

export interface Marker extends Point {
  r: number
}

interface Box extends Point {
  width: number
  height: number
}

const LABEL = { width: 4.6, height: 2.2 }

function overlap(a: Box, b: Box) {
  const width = Math.min(a.x + a.width / 2, b.x + b.width / 2) - Math.max(a.x - a.width / 2, b.x - b.width / 2)
  const height = Math.min(a.y + a.height / 2, b.y + b.height / 2) - Math.max(a.y - a.height / 2, b.y - b.height / 2)
  return width > 0 && height > 0 ? width * height : 0
}

/**
 * Centre of the label of each marker: above it, or at the side where it covers the least of the other
 * markers and labels.
 */
export function placeLabels(markers: Marker[]): Point[] {
  const circles = markers.map(({ x, y, r }) => ({ x, y, width: 2 * r, height: 2 * r }))
  const placed: Box[] = []
  return markers.map(({ x, y, r }) => {
    const dx = r + LABEL.width / 2 + 0.2
    const dy = r + LABEL.height / 2 + 0.2
    const candidates = [
      [0, -dy],
      [0, dy],
      [dx, 0],
      [-dx, 0],
      [dx * 0.8, -dy * 0.8],
      [-dx * 0.8, -dy * 0.8],
      [dx * 0.8, dy * 0.8],
      [-dx * 0.8, dy * 0.8],
    ].map(([offsetX, offsetY], order) => {
      const box = { x: x + offsetX, y: y + offsetY, ...LABEL }
      const covered = [...circles, ...placed].reduce((sum, other) => sum + overlap(box, other), 0)
      return { box, cost: covered + order * 0.05 }
    })
    const best = candidates.reduce((a, b) => (b.cost < a.cost ? b : a))
    placed.push(best.box)
    return { x: best.box.x, y: best.box.y }
  })
}
