import type { LibraryPlayer, TeamMember } from '../../api/types'
import { playerLabel } from '../matches/players'

const nameOf = (player: LibraryPlayer) =>
  `${player.shirt_number === null ? '' : `#${player.shirt_number} `}${playerLabel(player)}`

interface LinkedPlayerProps {
  member: TeamMember
  /** Undefined until the line-ups of the matches are read. */
  players: LibraryPlayer[] | undefined
  teamName: string
  /** Undefined for a user who may not change the link. */
  onLink?: (player: LibraryPlayer | null) => void
  disabled: boolean
}

/** The player of the match data who belongs to a player account; a coach can choose one (UC-03 A3). */
export function LinkedPlayer({ member, players, teamName, onLink, disabled }: LinkedPlayerProps) {
  const { name, role, linked_player_id: linkedId } = member
  if (role !== 'player') return <span className="text-muted">—</span>

  const linked = players?.find((player) => player.player_id === linkedId)
  const unknown = players ? 'Linked, not in the matches' : 'Linked'
  if (!onLink) return linked ? nameOf(linked) : <span className="text-muted">{linkedId ? unknown : 'Not linked'}</span>
  if (!linkedId && players?.length === 0) return <span className="text-muted">No players in the matches yet</span>

  // The own team first, then the opponents.
  const teams = [...new Set(players?.map((player) => player.team))].sort(
    (a, b) => Number(b === teamName) - Number(a === teamName) || a.localeCompare(b, 'tr'),
  )
  return (
    <select
      aria-label={`Linked player of ${name}`}
      value={linkedId ?? ''}
      disabled={disabled || !players}
      onChange={(event) => onLink(players?.find((player) => player.player_id === event.target.value) ?? null)}
      className="w-full max-w-60 min-w-44 truncate rounded-lg border border-line bg-white px-2 py-1"
    >
      <option value="">{linkedId ? 'Remove the link' : 'Select player…'}</option>
      {linkedId && !linked && <option value={linkedId}>{unknown}</option>}
      {teams.map((team) => (
        <optgroup key={team} label={team}>
          {players
            ?.filter((player) => player.team === team)
            .map((player) => (
              <option key={player.player_id} value={player.player_id}>
                {nameOf(player)}
              </option>
            ))}
        </optgroup>
      ))}
    </select>
  )
}
