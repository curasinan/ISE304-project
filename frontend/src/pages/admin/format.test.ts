import { describe, expect, it } from 'vitest'
import { formatStorage, formatUsd, matchesSearch, parseQuota, recentMonths } from './format'

describe('parseQuota (UC-14 E1)', () => {
  it.each([
    ['0', 0],
    ['15', 15],
    [' 15.50 ', 15.5],
    ['15,5', 15.5],
  ])('accepts "%s"', (text, amount) => expect(parseQuota(text)).toBe(amount))

  it.each(['', ' ', '-1', 'abc', '15.555', '1e3', '1.000,00', '$15', 'Infinity', '1234567'])('refuses "%s"', (text) =>
    expect(parseQuota(text)).toBeUndefined(),
  )
})

describe('formats', () => {
  it('does not show a small cost as zero', () => {
    expect(formatUsd(0)).toBe('$0.00')
    expect(formatUsd(0.004)).toBe('< $0.01')
    expect(formatUsd(18.7)).toBe('$18.70')
  })

  it('shows storage in MB and GB', () => {
    expect([0, 1000, 820e6, 2.3e9].map(formatStorage)).toEqual(['0 MB', '< 1 MB', '820 MB', '2.3 GB'])
  })

  it('counts months in UTC and across the year', () => {
    const months = recentMonths(new Date('2026-02-01T00:30:00Z'))
    expect(months).toHaveLength(12)
    expect(months.slice(0, 3)).toEqual([
      { value: '2026-02', label: 'February 2026' },
      { value: '2026-01', label: 'January 2026' },
      { value: '2025-12', label: 'December 2025' },
    ])
  })

  it('finds Turkish names without Turkish letters', () => {
    expect(matchesSearch('yildiz', ['Deniz Yıldız'])).toBe(true)
    expect(matchesSearch('ITU', ['ITU Football'])).toBe(true)
    expect(matchesSearch('itu', ['İTÜ Football'])).toBe(true)
    expect(matchesSearch('ankara', ['ITU Football'])).toBe(false)
  })
})
