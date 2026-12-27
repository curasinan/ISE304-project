import { scaleLinear } from 'd3-scale'
import { useId } from 'react'
import type { HeatmapData } from '../../api/types'
import { HEAT_COLORS } from './colors'
import { toDensity } from './density'
import { PITCH_LENGTH, PITCH_WIDTH } from './geometry'
import { Pitch } from './Pitch'

const color = scaleLinear<string>().domain([0.1, 0.5, 1]).range(HEAT_COLORS).clamp(true)
const opacity = scaleLinear().domain([0.04, 0.3, 1]).range([0, 0.65, 0.95]).clamp(true)

/** Density of actions in the cells of `data`; the shown team always attacks to the right. */
export function Heatmap({ data, label }: { data?: HeatmapData; label: string }) {
  const id = useId()
  const density = toDensity(data?.counts ?? [])
  const height = PITCH_WIDTH / density.length

  return (
    <Pitch
      label={label}
      underLines={
        <>
          <clipPath id={`${id}-pitch`}>
            <rect width={PITCH_LENGTH} height={PITCH_WIDTH} />
          </clipPath>
          <filter id={`${id}-blur`}>
            <feGaussianBlur stdDeviation="1.6" />
          </filter>
          <g clipPath={`url(#${id}-pitch)`}>
            <g filter={`url(#${id}-blur)`}>
              {density.map((row, rowIndex) => {
                const width = PITCH_LENGTH / row.length
                return row.map(
                  (value, column) =>
                    opacity(value) > 0 && (
                      <rect
                        key={`${rowIndex}-${column}`}
                        x={column * width}
                        y={rowIndex * height}
                        width={width}
                        height={height}
                        fill={color(value)}
                        fillOpacity={opacity(value)}
                      />
                    ),
                )
              })}
            </g>
          </g>
        </>
      }
    />
  )
}
