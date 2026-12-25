import { Link } from 'react-router-dom'
import { FullPageMessage } from '../components/ui/FullPageMessage'

export function NotFoundPage() {
  return (
    <FullPageMessage title="Page not found">
      <Link to="/" className="text-sm font-semibold text-brand-600 hover:underline">
        Go to the start page
      </Link>
    </FullPageMessage>
  )
}
