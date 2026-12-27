import { scaleSqrt } from 'd3-scale'
import type { Shot } from '../../api/types'
import { GRASS, MARKER_COLORS } from './colors'
import { placeLabels, toSharedPitch } from './geometry'
import { Pitch, PitchMessage } from './Pitch'

/** The area of a marker grows with its xG. */
const radius = scaleSqrt().domain([0, 1]).range([0.9, 3.6])
const RADIUS_WITHOUT_XG = 1.6

type MapShot = Pick<Shot, 'event_id' | 'side' | 'x' | 'y' | 'outcome' | 'xg'>

interface ShotMapProps<T> {
  shots: T[]
  selectedId?: string
  /** Without it the markers are only a picture. */
  onSelect?: (shot: T) => void
  describe: (shot: T) => string
}

export function ShotMap<T extends MapShot>({ shots, selectedId, onSelect, describe }: ShotMapProps<T>) {
  // Large markers first, so that a small one is never hidden behind them.
  const ordered = [...shots].sort((a, b) => (b.xg ?? 0) - (a.xg ?? 0))
  const markers = ordered.map((shot) => ({
    ...toSharedPitch(shot.side, shot),
    r: shot.xg === null ? RADIUS_WITHOUT_XG : radius(shot.xg),
    labelWidth: 4.6,
  }))
  const labels = placeLabels(markers)
  const selected = markers[ordered.findIndex((shot) => shot.event_id === selectedId)]

  return (
    <Pitch label="Shot map">
      {ordered.map((shot, index) => {
        const { x, y, r } = markers[index]
        const color = MARKER_COLORS[shot.side]
        const goal = shot.outcome === 'goal'
        const select = onSelect && (() => onSelect(shot))
        return (
          <circle
            key={shot.event_id}
            role={select ? 'button' : 'img'}
            tabIndex={select && 0}
            aria-label={describe(shot)}
            aria-pressed={select && shot.event_id === selectedId}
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
            style={{ cursor: select && 'pointer', outline: 'none' }}
          >
            {!select && <title>{describe(shot)}</title>}
          </circle>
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
        {shots.length === 0 && <PitchMessage>No shots for this filter</PitchMessage>}
      </g>
    </Pitch>
  )
}
