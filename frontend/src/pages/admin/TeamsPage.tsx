import { useState } from 'react'
import { usePlatformUsage } from '../../api/admin'
import type { TeamUsage } from '../../api/types'
import { Alert } from '../../components/ui/Alert'
import { Card } from '../../components/ui/Card'
import { QueryError } from '../../components/ui/QueryError'
import { SelectField } from '../../components/ui/SelectField'
import { CostChart } from './CostChart'
import { formatCount, formatStorage, formatUsd, matchesSearch, recentMonths } from './format'
import { QuotaCell } from './QuotaCell'
import { SearchField } from './SearchField'

interface SavedQuota {
  team: TeamUsage
  quota: number
}

const sum = (teams: TeamUsage[], key: 'storage_bytes' | 'cost_usd') =>
  teams.reduce((total, team) => total + team[key], 0)

export function TeamsPage() {
  const [months] = useState(() => recentMonths())
  const [month, setMonth] = useState(months[0])
  const [search, setSearch] = useState('')
  const [saved, setSaved] = useState<SavedQuota | null>(null)
  const { data: usage, error, refetch } = usePlatformUsage(month.value)

  // A quota has no history: it always applies to the current month.
  const isCurrent = month === months[0]
  const teams = usage?.teams.filter(({ name, coaches }) =>
    matchesSearch(search, [name, ...coaches.flatMap((coach) => [coach.name, coach.email])]),
  )

  return (
    <div className="space-y-4">
      <div className="flex justify-end">
        <SelectField
          label="Month"
          value={month.value}
          onChange={(event) => {
            setMonth(months.find(({ value }) => value === event.target.value)!)
            setSaved(null)
          }}
        >
          {months.map(({ value, label }) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </SelectField>
      </div>

      {error && <QueryError error={error} onRetry={refetch} />}
      {!usage && !error && <p className="text-sm text-muted">Loading…</p>}
      {usage && teams && (
        <>
          <dl className="grid grid-cols-2 gap-4 lg:grid-cols-4">
            <Tile label="Active users" value={String(usage.active_users)} />
            <Tile label="Teams" value={String(usage.teams.length)} />
            <Tile label="Storage used" value={formatStorage(sum(usage.teams, 'storage_bytes'))} />
            <Tile
              label={isCurrent ? 'AI cost this month' : `AI cost in ${month.label}`}
              value={formatUsd(sum(usage.teams, 'cost_usd'))}
              note={`of ${formatUsd(usage.monthly_budget_usd)} budget`}
            />
          </dl>

          <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_22rem]">
            <Card
              title="Teams"
              action={<SearchField label="Search team, coach or e-mail" value={search} onChange={setSearch} />}
            >
              {saved && (
                <div className="mb-3">
                  <QuotaNotice {...saved} monthLabel={month.label} />
                </div>
              )}
              {teams.length > 0 ? (
                <TeamTable
                  teams={teams}
                  isCurrent={isCurrent}
                  onSaved={(team, quota) => setSaved({ team, quota })}
                />
              ) : (
                <p className="py-8 text-center text-sm text-muted">
                  {usage.teams.length > 0 ? 'No team matches the search.' : 'There are no teams yet.'}
                </p>
              )}
            </Card>
            <Card title={`AI cost per team · ${month.label}`}>
              <CostChart teams={usage.teams} />
            </Card>
          </div>
        </>
      )}
    </div>
  )
}

function Tile({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="rounded-xl border border-line bg-white px-5 py-4">
      <dt className="text-sm text-muted">{label}</dt>
      <dd className="mt-1 flex flex-wrap items-baseline gap-x-2 text-2xl font-bold tabular-nums">
        {value}
        {note && <span className="text-xs font-normal text-muted">{note}</span>}
      </dd>
    </div>
  )
}

/** What the new quota means for the team (UC-14 step 5). */
function QuotaNotice({ team, quota, monthLabel }: SavedQuota & { monthLabel: string }) {
  const change = `The monthly quota of ${team.name} is now ${formatUsd(quota)} (was ${formatUsd(team.monthly_quota_usd)}).`
  if (quota > team.cost_usd) return <Alert tone="success">{change} It applies from the next AI request on.</Alert>
  return (
    <Alert tone="warning">
      {change} The team has already used {formatUsd(team.cost_usd)}, so its AI requests are refused until the end of{' '}
      {monthLabel}.
    </Alert>
  )
}

interface TeamTableProps {
  teams: TeamUsage[]
  isCurrent: boolean
  onSaved: (team: TeamUsage, quota: number) => void
}

function TeamTable({ teams, isCurrent, onSaved }: TeamTableProps) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead className="text-xs text-muted">
          <tr>
            <th className="py-2 pr-2 font-semibold">Team and coach</th>
            <th className="px-2 py-2 text-right font-semibold">Members</th>
            <th className="px-2 py-2 text-right font-semibold">Matches</th>
            <th className="px-2 py-2 text-right font-semibold">Storage</th>
            <th className="px-2 py-2 text-right font-semibold">AI requests</th>
            <th className="px-2 py-2 text-right font-semibold">AI cost</th>
            {isCurrent && <th className="py-2 pl-4 font-semibold">Monthly quota</th>}
          </tr>
        </thead>
        <tbody>
          {teams.map((team) => {
            const isUsedUp = isCurrent && team.cost_usd >= team.monthly_quota_usd
            return (
              <tr key={team.team_id} className="border-t border-line align-top">
                <th scope="row" className="py-3 pr-2 font-semibold">
                  {team.name}
                  <span className="block text-xs font-normal text-muted">
                    {team.coaches.map((coach) => coach.name).join(', ') || 'No coach'}
                  </span>
                </th>
                <td className="px-2 py-3 text-right tabular-nums">{team.members}</td>
                <td className="px-2 py-3 text-right tabular-nums">{team.matches}</td>
                <td className="px-2 py-3 text-right whitespace-nowrap tabular-nums">{formatStorage(team.storage_bytes)}</td>
                <td className="px-2 py-3 text-right tabular-nums">
                  {team.requests}
                  <span className="block text-xs whitespace-nowrap text-muted">{formatCount(team.tokens)} tokens</span>
                </td>
                <td className={`px-2 py-3 text-right tabular-nums ${isUsedUp ? 'font-semibold text-red-700' : ''}`}>
                  {formatUsd(team.cost_usd)}
                  {isUsedUp && <span className="block text-xs whitespace-nowrap">quota used up</span>}
                </td>
                {isCurrent && (
                  <td className="w-52 py-3 pl-4">
                    <QuotaCell team={team} onSaved={onSaved} />
                  </td>
                )}
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
