import { useState } from 'react'
import { useScoutingPlayers } from '../../api/scouting'
import type { ScoutingPlayer } from '../../api/types'
import { Card } from '../../components/ui/Card'
import { QueryError } from '../../components/ui/QueryError'
import { TextField } from '../../components/ui/TextField'
import { useSettled } from '../../components/ui/useSettled'
import { describePlayer } from './profile'

interface PlayerSearchProps {
  teamId: string
  selectedId: string | undefined
  onSelect: (player: ScoutingPlayer) => void
}

/** Steps 1 to 3 of UC-13: search for a player and select one. */
export function PlayerSearch({ teamId, selectedId, onSelect }: PlayerSearchProps) {
  const [search, setSearch] = useState('')
  const { data, error, isPending, refetch } = useScoutingPlayers(teamId, useSettled(search.trim()))

  return (
    <Card title="Find a player">
      <div className="space-y-4">
        <TextField
          type="search"
          label="Search name, team, competition or season"
          maxLength={200}
          value={search}
          onChange={(event) => setSearch(event.target.value)}
        />
        {error && <QueryError error={error} onRetry={refetch} />}
        {isPending && (
          <p role="status" className="text-sm text-muted">
            Loading the players… The first time this can take a moment.
          </p>
        )}
        {data && (
          <>
            <ul aria-label="Players" className="max-h-80 space-y-2 overflow-y-auto xl:max-h-[32rem]">
              {data.players.map((player) => (
                <li key={player.profile_id}>
                  <button
                    type="button"
                    aria-pressed={player.profile_id === selectedId}
                    onClick={() => onSelect(player)}
                    className={`w-full rounded-lg border px-3 py-2 text-left text-sm focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-brand-600 ${
                      player.profile_id === selectedId
                        ? 'border-brand-600 bg-brand-50'
                        : 'border-line hover:border-brand-600'
                    }`}
                  >
                    <span className="block font-semibold">{player.name}</span>
                    <span className="block text-xs text-muted">{describePlayer(player)}</span>
                    {player.origin === 'library' && (
                      <span className="mt-1 block text-xs font-semibold text-brand-700">From your matches</span>
                    )}
                  </button>
                </li>
              ))}
            </ul>
            <p role="status" className="text-xs text-muted">
              {data.total === 0 && 'No player found.'}
              {data.total > data.players.length &&
                `The first ${data.players.length} of ${data.total.toLocaleString('en')} players. Search to see others.`}
            </p>
            <p className="text-xs leading-relaxed text-muted">{data.attribution}</p>
          </>
        )}
      </div>
    </Card>
  )
}
