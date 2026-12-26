import type { MatchDetail, Side } from '../../api/types'
import { teamName } from './shots'

/** The players of one team or, without `side`, of both teams. */
export function PlayerOptions({ match, side }: { match: MatchDetail; side?: Side }) {
  const sides: Side[] = side ? [side] : ['home', 'away']
  return sides.map((group) => (
    <optgroup key={group} label={teamName(match, group)}>
      {match.players
        .filter((player) => player.side === group)
        .map(({ player_id, name, position }) => (
          <option key={player_id} value={player_id}>
            {name} ({position})
          </option>
        ))}
    </optgroup>
  ))
}
