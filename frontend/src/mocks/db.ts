import type { Invitation, Membership, User } from '../api/types'

export interface MockUser extends User {
  password: string
}

interface MockInvitation extends Invitation {
  token: string
  team_id: string
  status: 'pending' | 'accepted' | 'expired'
}

interface MockDb {
  users: MockUser[]
  invitations: MockInvitation[]
  resetTokens: { token: string; user_id: string; used: boolean }[]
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

function sampleUser(id: string, name: string, email: string, memberships: Membership[], isAdmin = false): MockUser {
  return { user_id: id, name, email, is_admin: isAdmin, memberships, password: SAMPLE_PASSWORD }
}

function createSeed(): MockDb {
  return {
    users: [
      sampleUser('user-murat', 'Murat Kaya', 'murat.kaya@itu.edu.tr', [ituMembership('m-1', 'coach')]),
      sampleUser('user-selin', 'Selin Ateş', 'selin.ates@itu.edu.tr', [ituMembership('m-2', 'analyst')]),
      sampleUser('user-can', 'Can Aydın', 'can.aydin@itu.edu.tr', [ituMembership('m-3', 'player', 'player-3')]),
      sampleUser('user-elif', 'Elif Demir', 'elif.demir@example.com', []),
      sampleUser('user-deniz', 'Deniz Yıldız', 'deniz.yildiz@example.com', [], true),
    ],
    invitations: [
      {
        token: 'sample-invitation',
        email: 'kerem.demir@itu.edu.tr',
        team_id: 'team-itu',
        team_name: 'ITU Football',
        role: 'player',
        status: 'pending',
      },
      {
        token: 'expired-invitation',
        email: 'yusuf.polat@itu.edu.tr',
        team_id: 'team-itu',
        team_name: 'ITU Football',
        role: 'player',
        status: 'expired',
      },
      {
        token: 'analyst-invitation',
        email: 'elif.demir@example.com',
        team_id: 'team-itu',
        team_name: 'ITU Football',
        role: 'analyst',
        status: 'pending',
      },
    ],
    resetTokens: [],
  }
}

function load(): MockDb {
  const stored = localStorage.getItem(KEY)
  return stored ? (JSON.parse(stored) as MockDb) : createSeed()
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
