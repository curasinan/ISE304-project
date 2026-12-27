import { TeamDot } from './TeamDot'

/** Explains the markers of a shot map; `away` is missing when it has the shots of one team. */
export function ShotLegend({ home, away }: { home: string; away?: string }) {
  return (
    <ul className="mb-3 flex flex-wrap items-center gap-x-5 gap-y-1 text-xs text-muted">
      <li className="flex items-center gap-1.5">
        <TeamDot side="home" /> {home} →
      </li>
      {away && (
        <li className="flex items-center gap-1.5">
          ← {away} <TeamDot side="away" />
        </li>
      )}
      <li className="flex items-center gap-1.5">
        <span aria-hidden className="size-3 rounded-full bg-muted" /> goal
      </li>
      <li className="flex items-center gap-1.5">
        <span aria-hidden className="size-3 rounded-full border-2 border-muted" /> no goal
      </li>
      <li>size = xG</li>
    </ul>
  )
}
