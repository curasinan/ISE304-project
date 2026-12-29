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

### Sample data of the admin panel

Sign in with the administrator account in `src/mocks/db.ts`. Users, roles and quotas are the ones of the sample accounts
and can be changed; storage, cost and use are invented (`src/mocks/admin.ts`). A browser that already has data of an
older version shows only the team ITU Football until its local storage is cleared.

### The real assistant service

With `npm run dev` the page AI analyst can ask the real service while everything else stays on the mock API:

1. Set `VITE_MOCK_ASSISTANT=false` in `.env.development.local` and restart `npm run dev`. The Vite proxy passes the
   questions on to http://localhost:8100.
2. Start the service without containers, as described in section 5 of `docs/contracts.md` ("The chat page"). The section
   has the line for the token of the sample coach and the command.

The service in `docker-compose.yml` does not work for this: it asks the backend whose token it is, and the backend does
not know the sample accounts.

Without the backend the service answers from its own sample data, which contain the matches of `team-itu`. They are a
copy (`src/tacticlens_ai/tools/fixtures/matches.json`), so a change of the numbers in `src/mocks` has to be made there too.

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
uses the same format without `field`.

E-mail links open `/invitations/{token}` and `/reset-password/{token}` in the web client.

### Import

The page Import (UI-03) uses the API of `backend/docs/import-api.md`: coaches and analysts import a match of an open
data source or upload a file in the template. The list of the jobs asks again every 2 seconds while one is not
finished. Difference from UI-03: the progress bar only shows that a job is running, because the API has no percentage.
In the mock API (`src/mocks/imports.ts`) the matches of the lists are invented, only some rules of an uploaded file are
checked, and every imported match gets the same sample events and the score 2 – 1, marked "Sample data". A failed job is
there to try "Retry import".

### Scouting

The page Scouting (UC-13) uses the API of `backend/docs/scouting-api.md`: coaches and analysts search for a player in the
matches of the team and in the open data, see the most similar players and compare two of them. The values in the table and
in the chart are per 90 minutes. The comparison is on the page itself and not on the tab Compare, because that tab belongs
to one match. In the mock API (`src/mocks/scouting.ts`) the players of the open data are invented and the others are
counted from the sample matches; the scores follow the formula of the backend with rough numbers for the spread.

### Overview of a match

The first tab of a match (UI-04) shows the metrics of both teams and the table of the players, read from
`/api/matches/{id}/metrics`. The table of the players can also show the season of the match (FR-12), read from
`/api/teams/{id}/seasons/{season_id}/players`: sums over the matches in the library, not over all matches that the team
has played. A value that is missing in one match is a dash, because a part of the sum would look like the total.
Not on the screen, because the API does not give it yet: the values of a half or of 15 minutes, the time of the
computation and the version of the xG model. A player gets 403 from the metrics, so the own summary of UC-06 A2 is only a
message until the API has it.

### Team

The page Team (UI-02) uses the member API, described in `backend/README.md`: every member sees the list; a coach invites,
changes roles, removes members, links player accounts and adds seasons. The API has no list of the players of a team, so
the client reads them from the line-ups of all matches of the team.
Not on the screen: the AI quota of the team, because the API gives it only to the administrator, and whether an account
is deactivated, because the member list does not say it.
The mock API sends no invitation e-mails; it prints the link in the browser console.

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

### Admin panel

| Method and path | Body | Answer |
|---|---|---|
| `GET /api/admin/users` | | all users with `is_admin`, `is_active` and `memberships` (team and role) |
| `PATCH /api/admin/users/{id}` | `is_admin?`, `is_active?` | 204; 409 `last_administrator` or `own_account` |
| `PATCH /api/admin/memberships/{membership_id}` | `role` | 204 |
| `GET /api/admin/usage?month=2026-12` | | `active_users`, `monthly_budget_usd` and `teams` (type `TeamUsage`) with members, matches, storage, and the AI requests, tokens and cost of the month (UTC) |
| `PUT /api/admin/teams/{id}/quota` | `monthly_quota_usd` | 204; 422 for an amount below 0 |

The endpoints under `/api/admin` are a proposal of the web client for the admin API (WBS-10.1). They are for
administrators only; everybody else gets 403. A deactivated user cannot sign in, and the next request with an old token
gets 401. `monthly_quota_usd` is the limit that applies, also when the team has the default. Amounts are US dollars with
at most two decimals for a quota; the usage records keep whole micro-dollars.

"Recent user actions" of UI-09 is not on the screen, because the data model has no record of such actions.
The tab Monitoring links to the addresses in `VITE_GRAFANA_URL` and `VITE_LANGFUSE_URL`, set for the build; without them
it says that the dashboard is not connected.
