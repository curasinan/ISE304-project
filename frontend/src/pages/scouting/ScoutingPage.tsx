import { useState } from 'react'
import type { Membership, ScoutingPlayer } from '../../api/types'
import { useTeam } from '../../auth/TeamContext'
import { PlayerSearch } from './PlayerSearch'
import { SimilarPlayers } from './SimilarPlayers'

/** Finds players with a similar statistical profile (UC-13). */
export function ScoutingPage() {
  const { membership } = useTeam()
  return membership && <Scouting key={membership.team_id} membership={membership} />
}

function Scouting({ membership }: { membership: Membership }) {
  const [player, setPlayer] = useState<ScoutingPlayer>()

  return (
    <>
      <h1 className="text-xl font-bold">Scouting</h1>
      <p className="mt-1 mb-4 text-sm text-muted">
        Find players whose statistics are similar, among the open data and the matches of {membership.team_name}.
      </p>
      <div className="grid items-start gap-4 xl:grid-cols-[20rem_minmax(0,1fr)]">
        <PlayerSearch teamId={membership.team_id} selectedId={player?.profile_id} onSelect={setPlayer} />
        {player ? (
          <SimilarPlayers key={player.profile_id} teamId={membership.team_id} player={player} />
        ) : (
          <p className="rounded-xl border border-dashed border-line bg-white px-4 py-16 text-center text-sm text-muted">
            Choose a player to see the most similar ones.
          </p>
        )}
      </div>
    </>
  )
}
