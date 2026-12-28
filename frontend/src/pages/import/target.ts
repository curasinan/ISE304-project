import type { ImportJob, Membership, Season } from '../../api/types'

/** Where the match goes; both ways to import need it. */
export interface ImportTarget {
  membership: Membership
  /** The season chosen in the top bar. */
  season: Season
  onStarted: (job: ImportJob) => void
}

export const SOURCE_LABELS = {
  statsbomb: 'StatsBomb',
  metrica: 'Metrica',
  idsse: 'IDSSE/DFL',
  upload: 'Uploaded file',
}
