import { Link } from 'react-router-dom'
import { toApiError } from '../../api/client'
import { Alert } from '../../components/ui/Alert'

/** Why an import was not started; a match of the library can be opened instead (UC-04 A1). */
export function ImportError({ error }: { error: unknown }) {
  const { message, match_id } = toApiError(error)
  return (
    <Alert tone={match_id ? 'info' : 'error'}>
      {message}{' '}
      {match_id && (
        <Link to={`/matches/${encodeURIComponent(match_id)}`} className="font-semibold underline">
          Open match
        </Link>
      )}
    </Alert>
  )
}
