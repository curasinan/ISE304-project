import type { Invitation, Membership, User } from '../api/types'

export interface MockUser extends User {
  password: string
  is_deactivated?: boolean
}

interface MockInvitation extends Invitation {
  token: string
  team_id: string
  status: 'pending' | 'accepted' | 'expired'
  /** Missing in data that an older version stored. */
  expires_at?: string
}

interface MockDb {
  users: MockUser[]
  invitations: MockInvitation[]
  resetTokens: { token: string; user_id: string; used: boolean }[]
  /** Monthly AI quota in US dollars by team ID; other teams have the default. */
  quotas: Record<string, number>
}

/** Password of every sample account of the mock API. */
export const SAMPLE_PASSWORD = 'tacticlens1'

const KEY = 'tacticlens.mockDb'

const ITU_SEASONS = [
  { season_id: 'season-2025', label: '2025/26' },
  { season_id: 'season-2026', label: '2026/27' },
]

function ituMembership(id: string, role: Membership['role'], linkedPlayerId: string | null = null): Membership {
  return {
    membership_id: id,
    team_id: 'team-itu',
    team_name: 'ITU Football',
    role,
    linked_player_id: linkedPlayerId,
    seasons: ITU_SEASONS,
  }
}

/** A member of one of the other teams, which only the administrator sees. */
function otherMembership(teamId: string, teamName: string, role: Membership['role']): Membership {
  return {
    membership_id: `${teamId}-${role}`,
    team_id: teamId,
    team_name: teamName,
    role,
    linked_player_id: null,
    seasons: [{ season_id: `${teamId}-2026`, label: '2026/27' }],
  }
}

function sampleUser(id: string, name: string, email: string, memberships: Membership[], isAdmin = false): MockUser {
  return { user_id: id, name, email, is_admin: isAdmin, memberships, password: SAMPLE_PASSWORD }
}

export const inDays = (days: number) => new Date(Date.now() + days * 86_400_000).toISOString()

function createSeed(): MockDb {
  return {
    users: [
      sampleUser('user-murat', 'Murat Kaya', 'murat.kaya@itu.edu.tr', [ituMembership('m-1', 'coach')]),
      sampleUser('user-selin', 'Selin Ateş', 'selin.ates@itu.edu.tr', [ituMembership('m-2', 'analyst')]),
      sampleUser('user-can', 'Can Aydın', 'can.aydin@itu.edu.tr', [ituMembership('m-3', 'player', 'player-3')]),
      sampleUser('user-elif', 'Elif Demir', 'elif.demir@example.com', []),
      sampleUser('user-deniz', 'Deniz Yıldız', 'deniz.yildiz@example.com', [], true),
      sampleUser('user-ece', 'Ece Demirci', 'ece.demirci@example.com', [
        otherMembership('team-anadolu', 'Anadolu Youth Academy', 'coach'),
      ]),
      {
        ...sampleUser('user-okan', 'Okan Uysal', 'okan.uysal@example.com', [
          otherMembership('team-anadolu', 'Anadolu Youth Academy', 'analyst'),
        ]),
        is_deactivated: true,
      },
      sampleUser('user-aylin', 'Aylin Kılıç', 'aylin.kilic@example.com', [
        otherMembership('team-bogazici', 'Boğaziçi Women', 'coach'),
      ]),
      sampleUser('user-hakan', 'Hakan Uçar', 'hakan.ucar@example.com', [
        otherMembership('team-ankara', 'Ankara Amateurs', 'coach'),
      ]),
      sampleUser('user-berk', 'Berk Tunç', 'berk.tunc@example.com', [
        otherMembership('team-ege', 'Ege Scouts', 'coach'),
      ]),
    ],
    invitations: [
      {
        token: 'sample-invitation',
        email: 'kerem.demir@itu.edu.tr',
        team_id: 'team-itu',
        team_name: 'ITU Football',
        role: 'player',
        status: 'pending',
        expires_at: inDays(5),
      },
      {
        token: 'expired-invitation',
        email: 'yusuf.polat@itu.edu.tr',
        team_id: 'team-itu',
        team_name: 'ITU Football',
        role: 'player',
        status: 'expired',
        expires_at: inDays(-2),
      },
      {
        token: 'analyst-invitation',
        email: 'elif.demir@example.com',
        team_id: 'team-itu',
        team_name: 'ITU Football',
        role: 'analyst',
        status: 'pending',
        expires_at: inDays(5),
      },
    ],
    resetTokens: [],
    quotas: { 'team-anadolu': 25, 'team-itu': 10, 'team-bogazici': 10, 'team-ankara': 10 },
  }
}

function load(): MockDb {
  const stored = localStorage.getItem(KEY)
  // Data stored by an older version lack the newer parts.
  return stored ? { ...createSeed(), ...(JSON.parse(stored) as MockDb) } : createSeed()
}

export let db = load()

/** Keeps new accounts and teams when the page is reloaded. */
export function saveDb() {
  localStorage.setItem(KEY, JSON.stringify(db))
}

export function resetDb() {
  localStorage.removeItem(KEY)
  db = createSeed()
}

export function membershipFor(invitation: MockInvitation): Membership {
  const teammate = db.users.flatMap((u) => u.memberships).find((m) => m.team_id === invitation.team_id)
  return {
    membership_id: crypto.randomUUID(),
    team_id: invitation.team_id,
    team_name: invitation.team_name,
    role: invitation.role,
    linked_player_id: null,
    seasons: teammate?.seasons ?? [],
  }
}
