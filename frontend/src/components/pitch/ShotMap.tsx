import { scaleSqrt } from 'd3-scale'
import type { Shot } from '../../api/types'
import { GRASS, MARKER_COLORS } from './colors'
import { placeLabels, toSharedPitch } from './geometry'
import { Pitch } from './Pitch'

/** The area of a marker grows with its xG. */
const radius = scaleSqrt().domain([0, 1]).range([0.9, 3.6])
const RADIUS_WITHOUT_XG = 1.6

interface ShotMapProps {
  shots: Shot[]
  selectedId?: string
  onSelect?: (shot: Shot) => void
  describe: (shot: Shot) => string
}

export function ShotMap({ shots, selectedId, onSelect, describe }: ShotMapProps) {
  // Large markers first, so that a small one is never hidden behind them.
  const ordered = [...shots].sort((a, b) => (b.xg ?? 0) - (a.xg ?? 0))
  const markers = ordered.map((shot) => ({
    ...toSharedPitch(shot.side, shot),
    r: shot.xg === null ? RADIUS_WITHOUT_XG : radius(shot.xg),
  }))
  const labels = placeLabels(markers)
  const selected = markers[ordered.findIndex((shot) => shot.event_id === selectedId)]

  return (
    <Pitch label="Shot map">
      {ordered.map((shot, index) => {
        const { x, y, r } = markers[index]
        const color = MARKER_COLORS[shot.side]
        const goal = shot.outcome === 'goal'
        const select = () => onSelect?.(shot)
        return (
          <circle
            key={shot.event_id}
            role="button"
            tabIndex={0}
            aria-label={describe(shot)}
            aria-pressed={shot.event_id === selectedId}
            onClick={select}
            onFocus={select}
            onMouseEnter={select}
            cx={x}
            cy={y}
            r={r}
            fill={color}
            fillOpacity={goal ? 1 : 0.25}
            stroke={goal ? '#ffffff' : color}
            strokeWidth="0.4"
            style={{ cursor: 'pointer', outline: 'none' }}
          />
        )
      })}
      <g pointerEvents="none">
        {selected && (
          <circle
            data-testid="selected-shot"
            cx={selected.x}
            cy={selected.y}
            r={selected.r + 0.9}
            fill="none"
            stroke="#ffffff"
            strokeWidth="0.35"
            strokeDasharray="1 0.7"
          />
        )}
        <g
          fill="#ffffff"
          stroke={GRASS}
          strokeWidth="0.5"
          paintOrder="stroke"
          fontSize="1.9"
          fontWeight="600"
          textAnchor="middle"
          aria-hidden
        >
          {ordered.map(
            ({ event_id, xg }, index) =>
              xg !== null && (
                <text key={event_id} x={labels[index].x} y={labels[index].y + 0.7}>
                  {xg.toFixed(2)}
                </text>
              ),
          )}
        </g>
        {shots.length === 0 && (
          <g>
            <rect x="32.5" y="29.5" width="40" height="9" rx="1.5" fill="#10291f" />
            <text x="52.5" y="35" fontSize="2.8" fontWeight="600" textAnchor="middle" fill="#ffffff">
              No shots for this filter
            </text>
          </g>
        )}
      </g>
    </Pitch>
  )
}
