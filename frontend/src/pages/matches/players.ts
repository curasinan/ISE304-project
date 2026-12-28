import type { MatchPlayer } from '../../api/types'

type Named = Pick<MatchPlayer, 'name' | 'position'>

/** Some sources have no positions; the API sends "-" then. */
export const positionOf = ({ position }: Pick<Named, 'position'>) => (position === '-' ? null : position)

/** For example "Can Aydın (LB)", or only the name. */
export const playerLabel = (player: Named) =>
  positionOf(player) ? `${player.name} (${player.position})` : player.name
