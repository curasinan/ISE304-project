import { useState } from 'react'
import type { ImportJob, Membership, Season } from '../../api/types'
import { useTeam } from '../../auth/TeamContext'
import { Alert } from '../../components/ui/Alert'
import { ImportJobs } from './ImportJobs'
import { OpenDataImport } from './OpenDataImport'
import { UploadImport } from './UploadImport'

/** Screen UI-03: a match from open data or from a file, and the imports of the team. */
export function ImportPage() {
  const { membership, season } = useTeam()
  return membership && season && <Imports key={membership.team_id} membership={membership} season={season} />
}

function Imports({ membership, season }: { membership: Membership; season: Season }) {
  const [started, setStarted] = useState<ImportJob>()
  const target = { membership, season, onStarted: setStarted }

  return (
    <>
      <h1 className="text-xl font-bold">Import a match</h1>
      <p className="mt-1 mb-4 text-sm text-muted">
        Add a match to the library of {membership.team_name}. Imports run in the background; you can keep working.
      </p>
      {started && (
        <div className="mb-4">
          <Alert tone="success">The import of {started.title} was started. Its status is in the list “Import jobs”.</Alert>
        </div>
      )}
      <div className="grid items-start gap-4 md:grid-cols-2 xl:grid-cols-3">
        <OpenDataImport {...target} />
        <UploadImport {...target} />
        <ImportJobs teamId={membership.team_id} />
      </div>
    </>
  )
}
