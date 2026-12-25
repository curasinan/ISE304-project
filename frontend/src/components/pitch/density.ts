function smoothRow(row: number[]) {
  return row.map((value, i) => ((row[i - 1] ?? value) + 2 * value + (row[i + 1] ?? value)) / 4)
}

function transpose(grid: number[][]) {
  return (grid[0] ?? []).map((_, column) => grid.map((row) => row[column]))
}

const smooth = (grid: number[][]) => transpose(transpose(grid.map(smoothRow)).map(smoothRow))

/** Spreads the counts over the neighbouring cells and scales them to 0–1, so that zones show instead of single actions. */
export function toDensity(counts: number[][]): number[][] {
  const smoothed = smooth(smooth(counts))
  const max = Math.max(0, ...smoothed.flat())
  return max === 0 ? smoothed : smoothed.map((row) => row.map((value) => value / max))
}
