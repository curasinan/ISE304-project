import type { ReactNode } from 'react'
import type { ReportSections, Side } from '../../api/types'
import { ShotMap } from '../../components/pitch/ShotMap'
import { ShotLegend } from '../matches/ShotLegend'
import { formatValues } from './reportText'

const SIDES: Side[] = ['home', 'away']

/** The four sections of a report (FR-28). */
export function ReportSectionsView({ sections }: { sections: ReportSections }) {
  const { summary, columns, key_metrics, shots_and_xg, shots, tactical_observations } = sections
  const markers = shots.map(({ column, ...shot }, index) => ({
    ...shot,
    event_id: String(index),
    side: SIDES[column],
    team: columns[column],
  }))

  return (
    <div className="space-y-6">
      <Section number={1} title="Summary">
        <Sentences lines={summary} />
      </Section>
      <Section number={2} title="Key metrics">
        <p className="mb-2 text-sm text-muted">{columns.join(' – ')}</p>
        <dl className="grid grid-cols-2 gap-2 xl:grid-cols-5">
          {key_metrics.map((metric) => (
            <div key={metric.id} className="rounded-lg bg-canvas px-2.5 py-2">
              <dt className="text-xs text-muted">{metric.name}</dt>
              <dd className="font-bold tabular-nums">{formatValues(metric)}</dd>
            </div>
          ))}
        </dl>
      </Section>
      <Section number={3} title="Shots and xG">
        <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
          {markers.length > 0 && (
            <div>
              <ShotLegend home={columns[0]} away={columns[1]} />
              <ShotMap
                shots={markers}
                describe={({ team, outcome, xg }) =>
                  `${team} · ${xg === null ? 'xG not available' : `xG ${xg.toFixed(2)}`} · ${outcome.replaceAll('_', ' ')}`
                }
              />
            </div>
          )}
          <Sentences lines={shots_and_xg} />
        </div>
      </Section>
      <Section number={4} title="Tactical observations">
        <Sentences lines={tactical_observations} />
      </Section>
    </div>
  )
}

function Section({ number, title, children }: { number: number; title: string; children: ReactNode }) {
  return (
    <section>
      <h3 className="mb-2 text-xs font-semibold tracking-wide text-muted uppercase">
        {number} · {title}
      </h3>
      {children}
    </section>
  )
}

function Sentences({ lines }: { lines: string[] }) {
  return (
    <ul className="space-y-1.5 text-sm leading-relaxed">
      {lines.map((line) => (
        <li key={line}>{line}</li>
      ))}
    </ul>
  )
}
