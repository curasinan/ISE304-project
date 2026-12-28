import type { MetricValues } from '../../api/types'
import { barLengths, formatMetric, type Metric } from './metrics'

export interface ComparedItem {
  id: string
  name: string
  color: string
  values: MetricValues
}

/** One pair of bars per metric, each with its name and value. */
export function ComparisonChart({ items, metrics }: { items: ComparedItem[]; metrics: Metric[] }) {
  return (
    <div className="space-y-5">
      {metrics.map((metric) => {
        const lengths = barLengths(
          metric,
          items.map((item) => item.values[metric.id]),
        )
        return (
          <section key={metric.id} aria-label={metric.label}>
            <h3 className="mb-1.5 text-sm font-semibold">
              {metric.label}
              {metric.note && <span className="ml-2 text-xs font-normal text-muted">{metric.note}</span>}
            </h3>
            <ul className="space-y-1">
              {items.map(({ id, name, color, values }, index) => (
                <li key={id} className="grid grid-cols-[8rem_minmax(0,1fr)_4rem] items-center gap-3 text-sm">
                  <span className="truncate text-muted" title={name}>
                    {name}
                  </span>
                  <span aria-hidden className="h-3">
                    <span
                      className="block h-full rounded-r"
                      style={{ width: `${lengths[index]}%`, backgroundColor: color }}
                    />
                  </span>
                  <span className="text-right font-semibold tabular-nums">
                    {formatMetric(metric, values[metric.id])}
                  </span>
                </li>
              ))}
            </ul>
          </section>
        )
      })}
    </div>
  )
}
