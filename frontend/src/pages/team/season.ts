/** The label of the season after this one: 2026/27 follows 2025/26. Empty for a label of another form. */
export function nextSeason(label = '') {
  const start = Number(/^(\d{4})\/\d{2}$/.exec(label)?.[1])
  return start ? `${start + 1}/${String((start + 2) % 100).padStart(2, '0')}` : ''
}
