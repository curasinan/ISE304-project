import { scaleLinear, scaleSqrt } from 'd3-scale'
import type { MatchPlayer, PassNetworkData, Side } from '../../api/types'
import { GRASS, NODE_COLORS } from './colors'
import { placeLabels } from './geometry'
import { Pitch, PitchMessage } from './Pitch'

const surname = (name: string) => name.split(' ').at(-1) ?? name

interface PassNetworkProps {
  data?: PassNetworkData
  players: MatchPlayer[]
  side: Side
  /** Links with fewer passes are not drawn. */
  minPasses: number
  label: string
}

/** Players at their average position and the passes between them; the team attacks to the right. */
export function PassNetwork({ data, players, side, minPasses, label }: PassNetworkProps) {
  const playersById = new Map(players.map((player) => [player.player_id, player]))
  // Large nodes first, so that a small one is never hidden behind them.
  const nodes = (data?.nodes ?? [])
    .flatMap((node) => {
      const player = playersById.get(node.player_id)
      return player && node.passes > 0 ? [{ ...node, player }] : []
    })
    .sort((a, b) => b.passes - a.passes)
  const nodesById = new Map(nodes.map((node) => [node.player_id, node]))
  const maxLink = Math.max(1, ...(data?.links ?? []).map((link) => link.passes))

  const radius = scaleSqrt().domain([0, nodes[0]?.passes ?? 1]).range([1.4, 3.9])
  // The scales start at one pass, so that the filter does not change the look of a link.
  const width = scaleLinear().domain([1, maxLink]).range([0.2, 1.7])
  const opacity = scaleLinear().domain([1, maxLink]).range([0.35, 0.95])

  const links = (data?.links ?? [])
    .flatMap((link) => {
      const a = nodesById.get(link.player_a)
      const b = nodesById.get(link.player_b)
      return a && b && link.passes >= minPasses ? [{ a, b, passes: link.passes }] : []
    })
    .sort((a, b) => a.passes - b.passes)

  const labels = placeLabels(
    nodes.map(({ x, y, passes, player }) => ({
      x,
      y,
      r: radius(passes),
      labelWidth: surname(player.name).length * 1.1,
    })),
    'below',
  )

  return (
    <Pitch label={label}>
      {links.map(({ a, b, passes }) => (
        <line
          key={`${a.player_id}-${b.player_id}`}
          role="img"
          aria-label={`${a.player.name} – ${b.player.name}: ${passes} passes`}
          x1={a.x}
          y1={a.y}
          x2={b.x}
          y2={b.y}
          stroke="#ffffff"
          strokeWidth={width(passes)}
          strokeOpacity={opacity(passes)}
          strokeLinecap="round"
        >
          <title>{`${a.player.name} – ${b.player.name}: ${passes} passes`}</title>
        </line>
      ))}
      {nodes.map(({ player_id, x, y, passes, player }) => (
        <g key={player_id} role="img" aria-label={`${player.name}: ${passes} passes`} textAnchor="middle">
          <title>{`${player.name}: ${passes} passes`}</title>
          <circle cx={x} cy={y} r={radius(passes)} fill={NODE_COLORS[side]} stroke="#ffffff" strokeWidth="0.4" />
          <text x={x} y={y + 0.7} fontSize="2" fontWeight="700" fill="#ffffff">
            {player.shirt_number}
          </text>
        </g>
      ))}
      <g
        fill="#ffffff"
        stroke={GRASS}
        strokeWidth="0.6"
        paintOrder="stroke"
        fontSize="1.9"
        fontWeight="600"
        textAnchor="middle"
        pointerEvents="none"
        aria-hidden
      >
        {nodes.map(({ player_id, player }, index) => (
          <text key={player_id} x={labels[index].x} y={labels[index].y + 0.7}>
            {surname(player.name)}
          </text>
        ))}
      </g>
      {data && nodes.length === 0 && <PitchMessage>No passes in this period</PitchMessage>}
    </Pitch>
  )
}
