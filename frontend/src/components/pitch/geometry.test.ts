import { describe, expect, it } from 'vitest'
import { toDensity } from './density'
import { placeLabels, toSharedPitch } from './geometry'

describe('toSharedPitch', () => {
  it('keeps the home team and turns the away team around', () => {
    expect(toSharedPitch('home', { x: 94, y: 20 })).toEqual({ x: 94, y: 20 })
    expect(toSharedPitch('away', { x: 94, y: 20 })).toEqual({ x: 11, y: 48 })
  })
})

describe('placeLabels', () => {
  it('puts the label of a single marker above it', () => {
    const [label] = placeLabels([{ x: 50, y: 30, r: 2, labelWidth: 4 }])
    expect(label.x).toBe(50)
    expect(label.y).toBeLessThan(28)
  })

  it('puts it below when that is preferred', () => {
    const [label] = placeLabels([{ x: 50, y: 30, r: 2, labelWidth: 4 }], 'below')
    expect(label.y).toBeGreaterThan(32)
  })

  it('moves a label away from a marker above', () => {
    const [, label] = placeLabels([
      { x: 50, y: 27, r: 2, labelWidth: 4 },
      { x: 50, y: 31, r: 2, labelWidth: 4 },
    ])
    expect(label.y).toBeGreaterThan(31)
  })
})

describe('toDensity', () => {
  it('has its maximum of 1 at the busiest cell', () => {
    const density = toDensity([
      [0, 0, 0, 0, 0],
      [0, 0, 0, 9, 0],
      [0, 0, 0, 0, 0],
    ])
    expect(density[1][3]).toBe(1)
    expect(density[1][2]).toBeGreaterThan(density[1][1])
  })

  it('stays zero without actions', () => {
    expect(toDensity([[0, 0]])).toEqual([[0, 0]])
    expect(toDensity([])).toEqual([])
  })
})
