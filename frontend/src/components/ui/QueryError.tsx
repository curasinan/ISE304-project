import { toApiError } from '../../api/client'
import { Alert } from './Alert'

export function QueryError({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  return (
    <Alert tone="error">
      {toApiError(error).message}{' '}
      <button type="button" onClick={onRetry} className="font-semibold underline">
        Try again
      </button>
    </Alert>
  )
}
