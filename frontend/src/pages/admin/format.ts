const usd = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' })
const compact = new Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: 1 })
const monthName = new Intl.DateTimeFormat('en-US', { month: 'long', year: 'numeric', timeZone: 'UTC' })

export function formatUsd(amount: number) {
  // A small cost must not look like no cost.
  return amount > 0 && amount < 0.01 ? '< $0.01' : usd.format(amount)
}

export const formatCount = (count: number) => compact.format(count)

export function formatStorage(bytes: number) {
  if (bytes >= 1e9) return `${(bytes / 1e9).toFixed(1)} GB`
  return `${bytes > 0 && bytes < 1e6 ? '< 1' : Math.round(bytes / 1e6)} MB`
}

/** The current month and the eleven before it. The AI layer counts months in UTC. */
export function recentMonths(now = new Date()) {
  return Array.from({ length: 12 }, (_, age) => {
    const date = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() - age, 1))
    return { value: date.toISOString().slice(0, 7), label: monthName.format(date) }
  })
}

/** An amount such as 15, 15.50 or 15,50; undefined for anything else (UC-14 E1). */
export function parseQuota(text: string) {
  const trimmed = text.trim()
  return /^\d{1,6}([.,]\d{1,2})?$/.test(trimmed) ? Number(trimmed.replace(',', '.')) : undefined
}

/** Lower case without accents, so that "yildiz" finds "Yıldız". */
function simplify(text: string) {
  return text.toLocaleLowerCase('tr').normalize('NFD').replace(/\p{M}/gu, '').replaceAll('ı', 'i')
}

export function matchesSearch(search: string, texts: string[]) {
  const wanted = simplify(search.trim())
  return texts.some((text) => simplify(text).includes(wanted))
}
