import type { MatchDetail, Side } from '../../api/types'
import { playerLabel } from './players'
import { teamName } from './shots'

interface PlayerOptionsProps {
  match: MatchDetail
  side?: Side
  /** A player who cannot be chosen. */
  disabledId?: string
}

/** The players of one team or, without `side`, of both teams. */
export function PlayerOptions({ match, side, disabledId }: PlayerOptionsProps) {
  const sides: Side[] = side ? [side] : ['home', 'away']
  return sides.map((group) => (
    <optgroup key={group} label={teamName(match, group)}>
      {match.players
        .filter((player) => player.side === group)
        .map((player) => (
          <option key={player.player_id} value={player.player_id} disabled={player.player_id === disabledId}>
            {playerLabel(player)}
          </option>
        ))}
    </optgroup>
  ))
}
