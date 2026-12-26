import { ExternalLink } from 'lucide-react'
import { Card } from '../../components/ui/Card'

/** The dashboards of FR-48; they are services of their own. */
export function MonitoringPage() {
  const dashboards = [
    {
      name: 'Application dashboard (Grafana)',
      text: 'Requests, errors, response times and AI cost of the running system.',
      url: import.meta.env.VITE_GRAFANA_URL,
    },
    {
      name: 'Language-model dashboard (Langfuse)',
      text: 'Every call of a language model with its prompt version, tokens, cost and time.',
      url: import.meta.env.VITE_LANGFUSE_URL,
    },
  ]

  return (
    <div className="grid gap-4 md:grid-cols-2">
      {dashboards.map(({ name, text, url }) => (
        <Card key={name} title={name}>
          <p className="text-sm text-muted">{text}</p>
          {url ? (
            <a
              href={url}
              target="_blank"
              rel="noopener noreferrer"
              className="mt-4 inline-flex items-center gap-2 text-sm font-semibold text-brand-700 underline underline-offset-2"
            >
              Open in a new tab
              <ExternalLink size={14} aria-hidden />
            </a>
          ) : (
            <p className="mt-4 text-sm font-semibold">Not connected yet</p>
          )}
        </Card>
      ))}
    </div>
  )
}
