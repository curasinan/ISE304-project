import { Link } from 'react-router-dom'

export function ForbiddenPage() {
  return (
    <section className="py-16 text-center">
      <h1 className="text-xl font-bold">You do not have access to this page</h1>
      <p className="mt-2 text-sm text-muted">Your role does not include it. Ask the coach of your team if you need it.</p>
      <Link to="/" className="mt-4 inline-block text-sm font-semibold text-brand-600 hover:underline">
        Go to the start page
      </Link>
    </section>
  )
}
