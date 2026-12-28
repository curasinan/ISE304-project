import { useEffect, useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { useImportOffers, useStartImport } from '../../api/imports'
import type { ImportOffer, ImportSource } from '../../api/types'
import { Button } from '../../components/ui/Button'
import { Card } from '../../components/ui/Card'
import { QueryError } from '../../components/ui/QueryError'
import { TextField } from '../../components/ui/TextField'
import { ImportError } from './ImportError'
import { SeasonField } from './SeasonField'
import { SOURCE_LABELS, type ImportTarget } from './target'

const SOURCES: ImportSource[] = ['statsbomb', 'metrica', 'idsse']
const SEARCH_DELAY_MS = 300

/** The value after it has not changed for a moment, so that not every letter asks the API. */
function useSettled(value: string) {
  const [settled, setSettled] = useState(value)
  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), SEARCH_DELAY_MS)
    return () => clearTimeout(timer)
  }, [value])
  return settled
}

/** Chooses a match of an open data source and imports it (UC-04). */
export function OpenDataImport({ membership, season, onStarted }: ImportTarget) {
  const [source, setSource] = useState<ImportSource>('statsbomb')
  const [search, setSearch] = useState('')
  const [selected, setSelected] = useState<ImportOffer>()
  const [date, setDate] = useState('')
  const [seasonId, setSeasonId] = useState<string>()
  const offers = useImportOffers(source, membership.team_id, useSettled(search.trim()))
  const startImport = useStartImport()

  const needsDate = selected?.match_date === null

  function choose(offer: ImportOffer | undefined) {
    setSelected(offer)
    setDate('')
    startImport.reset()
  }

  function handleSubmit(event: FormEvent) {
    event.preventDefault()
    if (!selected || (needsDate && !date)) return
    startImport.mutate(
      {
        team_id: membership.team_id,
        season_id: seasonId ?? season.season_id,
        source,
        source_match_id: selected.source_match_id,
        match_date: needsDate ? date : undefined,
      },
      {
        onSuccess: (job) => {
          choose(undefined)
          onStarted(job)
        },
      },
    )
  }

  return (
    <Card title="From an open dataset">
      <form onSubmit={handleSubmit} className="space-y-4">
        <fieldset className="grid grid-cols-3 gap-2 text-center text-sm">
          <legend className="sr-only">Source</legend>
          {SOURCES.map((id) => (
            <label
              key={id}
              className="cursor-pointer rounded-lg border border-line px-1 py-2 has-checked:border-brand-600 has-checked:bg-brand-50 has-checked:font-semibold has-focus-visible:outline-2 has-focus-visible:outline-brand-600"
            >
              <input
                type="radio"
                name="source"
                className="sr-only"
                checked={source === id}
                onChange={() => {
                  setSource(id)
                  choose(undefined)
                }}
              />
              {SOURCE_LABELS[id]}
            </label>
          ))}
        </fieldset>
        <TextField
          type="search"
          label="Search competition, team or date"
          maxLength={200}
          value={search}
          onChange={(event) => setSearch(event.target.value)}
        />
        {offers.error && <QueryError error={offers.error} onRetry={offers.refetch} />}
        {offers.isPending && (
          <p role="status" className="text-sm text-muted">
            Loading the matches of {SOURCE_LABELS[source]}… The first time this can take a moment.
          </p>
        )}
        {offers.data && (
          <>
            <ul aria-label="Matches" className="max-h-80 space-y-2 overflow-y-auto">
              {offers.data.matches.map((offer) => (
                <Offer
                  key={offer.source_match_id}
                  offer={offer}
                  isSelected={offer.source_match_id === selected?.source_match_id}
                  onSelect={() => choose(offer)}
                />
              ))}
            </ul>
            <p role="status" className="text-xs text-muted">
              {offers.data.total === 0 && 'No match was found.'}
              {offers.data.total > offers.data.matches.length &&
                `The newest ${offers.data.matches.length} of ${offers.data.total} matches. Search to see others.`}
            </p>
          </>
        )}
        {needsDate && (
          <TextField
            type="date"
            required
            label="Date of the match"
            hint="This source has no date."
            value={date}
            onChange={(event) => setDate(event.target.value)}
          />
        )}
        <SeasonField seasons={membership.seasons} value={seasonId ?? season.season_id} onChange={setSeasonId} />
        {startImport.error && <ImportError error={startImport.error} />}
        <Button type="submit" className="w-full" disabled={!selected || startImport.isPending}>
          {startImport.isPending ? 'Starting…' : 'Start import'}
        </Button>
        {offers.data && <p className="text-xs leading-relaxed text-muted">{offers.data.attribution}</p>}
      </form>
    </Card>
  )
}

interface OfferProps {
  offer: ImportOffer
  isSelected: boolean
  onSelect: () => void
}

function Offer({ offer, isSelected, onSelect }: OfferProps) {
  const { home_team, away_team, home_score, away_score, competition, season, match_date, match_id } = offer
  const score = home_score !== null && away_score !== null && `${home_score} – ${away_score}`
  const content = (
    <>
      <span className="block font-semibold">
        {home_team} – {away_team}
      </span>
      <span className="block text-xs text-muted">
        {[competition, season, match_date, score].filter(Boolean).join(' · ')}
      </span>
    </>
  )

  if (match_id) {
    return (
      <li className="rounded-lg border border-line bg-canvas px-3 py-2 text-sm">
        {content}
        <span className="mt-1 flex justify-between gap-3 text-xs">
          In your library
          <Link to={`/matches/${encodeURIComponent(match_id)}`} className="font-semibold text-brand-700 hover:underline">
            Open match
          </Link>
        </span>
      </li>
    )
  }
  return (
    <li>
      <button
        type="button"
        aria-pressed={isSelected}
        onClick={onSelect}
        className={`w-full rounded-lg border px-3 py-2 text-left text-sm focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-brand-600 ${
          isSelected ? 'border-brand-600 bg-brand-50' : 'border-line hover:border-brand-600'
        }`}
      >
        {content}
      </button>
    </li>
  )
}
