# TacticLens web client

React 18, TypeScript, Vite, Tailwind CSS, React Router, TanStack Query and Axios.

```bash
npm install
npm run dev
```

The app opens at http://localhost:5173.

| Command | Purpose |
|---|---|
| `npm test` | Component tests (Vitest, React Testing Library) |
| `npm run coverage` | Tests with the 80 % coverage gate |
| `npm run lint` | Lint |
| `npm run build` | Type check and production build |

## Mock API

In development the client runs against a mock API (`src/mocks`), so no backend is needed. The sample
accounts for each role, their password and the sample invitation links are in `src/mocks/db.ts`. New
accounts are kept in the local storage of the browser; clear it to start again. Password-reset links
are printed in the browser console.

To use the real backend at http://localhost:8000, set `VITE_ENABLE_MOCKS=false` in `.env.development.local`.
The sample matches are in `src/mocks/matches.ts`. They are invented and are marked "Sample data" on the screen.

The production build never uses the mock API unless this variable is set for the build.

## API contract

The client expects these endpoints. The types are in `src/api/types.ts`.

| Method and path | Body | Answer |
|---|---|---|
| `POST /api/auth/token` | form: `username`, `password` | `access_token`, `token_type` |
| `POST /api/auth/register` | `name`, `email`, `password`, `invitation_token?` | 201 |
| `GET /api/auth/me` | | user with memberships and seasons |
| `POST /api/auth/forgot-password` | `email` | 202, also for an unknown address |
| `POST /api/auth/reset-password` | `token`, `password` | 204 |
| `GET /api/invitations/{token}` | | `email`, `team_name`, `role` |
| `POST /api/invitations/{token}/accept` | | 204 |
| `POST /api/teams` | `name`, `season_label` | the new membership |
| `GET /api/matches?season_id=` | | the matches of the season, for members of the team |
| `GET /api/matches/{id}` | | match with `periods` and `players` in line-up order |
| `GET /api/matches/{id}/shots` | | all shots without penalty shoot-outs; `xg` is null until it is computed |
| `GET /api/matches/{id}/heatmap?side=&player_id=&period=` | | `events` and `counts[row][column]`; `player_id` and `period` are optional |
| `GET /api/matches/{id}/pass-network?side=&period=&until_substitution=` | | `first_substitution` (minute or null), `nodes` (average position, completed passes) and `links` (passes between two players in both directions, every pair once); `period` and `until_substitution=true` are optional |
| `GET /api/matches/{id}/metrics` | | `teams.home`, `teams.away` and `players[player_id]` with the metrics of `MetricId`; percentages from 0 to 100, null when not available |

These views of a match (shots, heatmap, pass network, metrics) are for coaches and analysts; a player gets 403.

Coordinates are metres on a 105 x 68 pitch. Every team attacks towards x = 105 in both periods, and y = 0 is the
touchline on its left. The heatmap and the pass network use the same axes.
The client accepts any grid size of the heatmap (the mock API sends 21 x 14).

Errors are JSON with `code`, `message` and, when one input is wrong, `field`.

E-mail links open `/invitations/{token}` and `/reset-password/{token}` in the web client.
