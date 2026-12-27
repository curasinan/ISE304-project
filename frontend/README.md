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

### Sample answers of the AI analyst

No language model is involved: `src/mocks/assistant.ts` chooses a prepared sentence by key words (pressing, xG, shots,
field tilt, the full name of a player), takes the numbers from the sample matches and marks it "Sample answer". A
question about distance, halves or passes gets "no data"; anything else is refused. These words in a question show the
other cases:

| Word | Case |
|---|---|
| `#fallback` | answer of the local model |
| `#slow` | answer after 20 seconds |
| `#session` | 401, back to the sign-in page |
| `#quota` | 402, monthly quota used up |
| `#forbidden` | 403 |
| `#rejected`, `#ungrounded` | 502 |
| `#models`, `#metrics` | 503 |

### The real assistant service

Set `VITE_MOCK_ASSISTANT=false` in `.env.development.local` and restart `npm run dev`. Questions then go through the Vite
proxy to http://localhost:8100, the address in `docker-compose.yml`; everything else can stay on the mock API. The
service has to know the same users, teams and matches as the client:

- the token of the sample coach, in the `.env` of the service:
  `DEV_AUTH_TOKENS={"mock-token-user-murat": {"user_id": "user-murat", "teams": {"team-itu": "coach"}}}`
- the matches of `team-itu` (`match-kadikoy`, `match-moda`, `match-galata`) in its metrics provider. Its own sample
  matches belong to the team `t-01`, so until then every question gets 403.

When deployed, the reverse proxy passes `/assistant/` of the same origin on to the service, so no CORS settings are needed.

The production build never uses the mock API unless `VITE_ENABLE_MOCKS=true` is set for the build.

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

Errors are JSON with `code`, `message` and, when one input is wrong, `field`. The assistant
puts `code` and `message` inside `error`.

E-mail links open `/invitations/{token}` and `/reset-password/{token}` in the web client.

### Reports

The page Reports (UI-08) uses `/api/reports` and `/api/teams/{id}/opponents`, described in `backend/README.md`. A coach
makes, shares and deletes reports, an analyst makes scouting reports, and a player reads the shared ones.
With the mock API the sentences are shorter than the real ones and the PDF is one page that says that it is a sample.
The status "Generation failed" of UI-08 is not in the list, because the API does not keep a failed report; the error is
shown under the buttons with "Try again".

### Assistant

`POST /assistant/ask` (no `/api`) with `team_id`, `match_id` and `question` is specified in section 5 of
`docs/contracts.md`. The Requirements Analysis describes a stream (SSE); the service sends one JSON answer, and
the client waits at most three minutes for it. The parts of UI-07 that the service does not send are not on the screen:
usage of the quota, cost, prompt version, feedback and the period of a statistic. The conversation is only in the memory
of the client; signing out, loading the page again or "New session" ends it.
