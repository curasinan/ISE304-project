# TacticLens backend

FastAPI, SQLAlchemy, Alembic and PostgreSQL. The API for the web client: accounts, teams,
invitations, matches and metrics.

| WBS | Part | Status |
|---|---|---|
| 1.1 | Database schema and migrations | Done; tables of the optional scope and the chat are not made yet |
| 1.2 | Registration, login, JWT, password reset | Done |
| 1.3 | Roles, teams, invitations, linked players | Done |
| 3.3 | Metrics API | Done on sample matches, with a first version of the metrics (see below) |
| 2.3 | Import jobs (Celery) | Done |
| 6.1 | Metric query tools for the assistant | Done in the AI layer (Sinan), which reads the metrics API with the token of the user |
| 7.1, 7.2 | Reports, PDF and sharing | Done in the API; the text is written by rules, not yet by a language model |
| 8.1, 8.2 | Player profiles and similar players | Done in the API, see [docs/scouting-api.md](docs/scouting-api.md); the web client has no page yet |
| 10.1 | Admin API | Done; the AI layer writes its use into this database and enforces the quotas |

## Start on one computer

Python 3.12. PostgreSQL comes from the compose file in the root: `docker compose up -d db`.

```bash
cd backend
python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env           # then fill in JWT_SECRET and DEMO_PASSWORD
alembic upgrade head
python -m app.seed             # demo accounts and sample matches
uvicorn --factory app.main:create_app --reload
```

Imports also need the queue and the worker: `docker compose up -d redis`, `REDIS_URL` in `.env`,
and in a second terminal `celery -A app.worker worker` (on Windows add `--pool solo`). Without
the queue everything else works, and an import is refused with 503.

The API describes itself at <http://localhost:8000/api/docs>. To use it from the web client, write
`VITE_ENABLE_MOCKS=false` into `frontend/.env.development.local` and run `npm run dev` there. The
demo accounts have the e-mail addresses of `frontend/src/mocks/db.ts` and the password
`DEMO_PASSWORD`. One of them is an administrator, so use a strong password on a server.

## Tests

```bash
pip install pytest pytest-cov ruff
pytest --cov=. --cov-fail-under=80
ruff check .
```

They use SQLite in memory, as on GitHub. `TEST_DATABASE_URL=postgresql://...` runs them on
PostgreSQL instead; **the database has to be an empty one, everything in it is deleted**. The API
contract tests of `e2e/` run against the started service:
`API_URL=http://localhost:8000 npx playwright test api-contract`.

## Endpoints beside the table in frontend/README.md

| Method and path | Body | Answer |
|---|---|---|
| `GET /api/health` | | 200 when the database answers |
| `POST /api/teams/{id}/seasons` | `label` | the season (coach) |
| `GET /api/teams/{id}/seasons/{season_id}/players` | | `label`, number of `matches` and `players`: the player summary of the season (FR-12), one row per player and `team_name` (coach, analyst) |
| `GET /api/teams/{id}/members` | | `members`; `invitations` only for the coach |
| `POST /api/teams/{id}/invitations` | `email`, `role` | the invitation; replaces an open one (coach) |
| `DELETE /api/teams/{id}/invitations/{invitation_id}` | | 204 (coach) |
| `PATCH /api/teams/{id}/members/{membership_id}` | `role?`, `linked_player_id?` | the membership (coach) |
| `DELETE /api/teams/{id}/members/{membership_id}` | | 204; 409 `last_coach` (coach) |
| `DELETE /api/matches/{id}` | | 204, with events and metrics (coach) |
| `GET /api/teams/{id}/opponents` | | `name` and number of `matches` of every opponent (coach, analyst) |
| `GET /api/reports?team_id=` | | the reports, newest first; a player gets the shared ones only |
| `POST /api/reports` | `team_id`, `type` (`post_match` or `scouting`), `match_id` or `opponent_name` | 201 with the report; 409 `no_matches_of_opponent` (coach, analyst) |
| `GET /api/reports/{id}` | | the report with its `sections` |
| `GET /api/reports/{id}/pdf` | | the PDF as a download; send the token, so no plain link |
| `PATCH /api/reports/{id}` | `shared_with_players` | the report without its sections (coach) |
| `DELETE /api/reports/{id}` | | 204 (coach) |

The imports are described in [docs/import-api.md](docs/import-api.md).

The admin API has the paths and bodies of `frontend/README.md`. One answer is added to
them: 409 `last_coach`, because a team always keeps a coach.

The bodies of the reports are `ReportOut` and `ReportSummary` in `app/schemas.py`.

## For the containers (docs/contracts.md, section 8)

- `backend/Dockerfile` listens on port 8000, runs the migrations first and has a health check.
- It needs `DATABASE_URL` and **`JWT_SECRET`** (at least 32 characters); without the secret it does
  not start. `docker-compose.yml` takes the secret from `backend/.env`; without one it makes a new
  secret at every start, and everybody has to log in again.
- `WEB_URL` is the address of the web client for the links in e-mails, `SMTP_*` the mail server.
- Demo data: write `DEMO_PASSWORD` into `backend/.env`; `docker compose up --detach` then adds them.

## How an import runs

The API checks the request, writes a row in `import_jobs` and puts its ID into the queue. The worker
(`app/worker.py`, the service `worker` in `docker-compose.yml`) loads the match with
`tacticlens_ml`, adds the xG and stores everything in one transaction together with the status
`succeeded` (`app/importing.py`). Then it computes the metrics.

- A failed attempt is repeated twice, after 5 and 30 seconds. Then the job is `failed`, with the
  reason.
- When the database is away, the job waits in the queue and tries again every 15 seconds.
- When the process of a job dies, the next one takes over. When the whole container dies, that
  happens after ten minutes.
- An uploaded file is kept, compressed, in its job until the match is stored.
- Open data are downloaded into `TACTICLENS_DATA_DIR`, in the container a folder in `/tmp`.

## Decisions to confirm with the team

- **Imports (Asaf).** Shirt numbers and positions are not in the common schema, so
  `app/catalogue.py` reads them from the files of StatsBomb and IDSSE. Metrica has none, and no date
  either: the user enters it. The tracking frames (FR-06) are not stored; `has_tracking` only says
  that the source has them.
- **Size of an upload.** Beside the 50 MB of FR-07, a file can have at most 20,000 events. A real
  match has less than 5,000.

- **Metrics (Asaf).** `app/metrics.py` counts the metrics from the events with the definitions of
  the specification. On 12 matches of StatsBomb, chosen at random, every team value was the same as
  the one of `tacticlens_ml.metrics` (WBS-3.1, 3.2). The xG values are read from the events.
- **Events (Asaf).** An import writes `matches`, `players`, `appearances` and `events` as
  `app/seed.py` does: metres on 105 x 68, attack towards x = 105, passes `complete` or
  `incomplete`, `situation` is `open_play` or the kind of set piece.
- **Assistant (Sinan).** It can check a token by asking `GET /api/auth/me`: a changed role or a
  deactivated user then counts at once. IDs are strings. `ai_usage` has the columns of
  docs/contracts.md, section 2.
- **Text of the reports (Sinan).** `app/report_text.py` writes the sentences by rules from the
  metrics, so no number can be invented. FR-28 and UC-12 expect a language model. For that the
  AI layer needs an endpoint that takes the statistics and returns the text, and has to accept the
  tokens of this backend (docs/contracts.md, sections 1 and 4).
- **AI cost and quotas (Sinan).** The administrator's quota is in `teams.monthly_ai_quota_micro_usd`
  (null: the default), and the use is read from `ai_usage`. The gateway uses the same two
  tables (docs/contracts.md, section 2), so a changed quota counts at once (FR-37, FR-41). The
  default quota and the budget are `AI_DEFAULT_QUOTA_USD` and `AI_MONTHLY_BUDGET_USD` and have to
  be the same on both sides.
- **Storage (FR-41)** is an estimate: rows of events and reports times their usual size.
- **Differences from the ER diagram.** Added: `events.recipient_id` (pass network), scores of a
  match, shirt number and line-up order, `users.token_version` (ends sessions). The quota is in
  micro-dollars. A metric result is one row per match.
- A match of another team gets 404, as in the mock API; UC-06 E2 says 403.

## Data and ML package

`tacticlens_ml` has the loaders, the upload template, the metrics engine and the xG model (WBS-2.1, 2.2,
3.1, 3.2, 4.1, 4.2). See [tacticlens_ml/README.md](tacticlens_ml/README.md).
