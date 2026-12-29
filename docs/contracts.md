# Contracts between the AI platform layer and the rest of TacticLens

**Status: v0.22 (2026-12-29). Section 6 is agreed with Mehmet. Mert has built the
chat page from section 5 and answered its questions. Sections 1, 2, 3 and 8 are built on
Zeynep's backend (pull requests 13 to 15), in the way that `backend/README.md` offers. The
rest is not agreed.**
Each section names the teammate who owns the other side; a contract counts as
agreed only after that person confirms it. Points that are the choice of this
proposal, and not a requirement, are marked *(proposal)*.

**Implementation status (sections A and B, gateway and assistant):** the
interfaces of sections 1 to 5 exist in `src/tacticlens_ai/` (`auth`, `usage`,
`tools`, `gateway`, `assistant`, `api`), with the stand-ins named there, and are
covered by unit tests that run without a network and without an API key. One
real question has been answered by Claude (`docs/runs/e2e-01.json`), and with
Claude out of reach by the local model (`docs/runs/e2e-02.json`).
The evaluation (section C) exists; the primary model has passed both of its
question sets (`evals/README.md`).
The containers (section D) have been started on one computer and, since 2026-12-29, on a server;
the status table in `README.md` says what has run. Version 0.22 records in sections 6 and 8 that
`ai-deploy.yml` deploys `main` to this server. Version 0.21 records there the files of the
deployment. Version 0.20 records in section 6 the failed
evaluations of 2026-12-27 and 2026-12-28 and decision 7, on starting such an evaluation again.
Version 0.19 records the worker of the import jobs
(section 8) and what the assistant can say about an imported match (section 3). Version 0.18 records in section 8 what is around the backend
in its container: the numbers for the monitoring, the dashboard of the application and the sample
report. Version 0.17 records in section 6 that a merge also needs
the API contract tests, and that the audit stays out of that rule. Version 0.16 records in section 6 the audit of this
layer's packages and the checks that a merge needs. Version 0.15 lets the assistant read the metrics of
the backend (section 3), with the token of the user (section 1). Version 0.14 joins this layer with the backend: the
login (section 1), the usage records and quotas in its database (section 2), a new error
(section 5) and all containers (section 8). Version 0.13 changes the format of the errors
(section 5) to the one that the web client reads, records Mert's answers to the questions of
that section, adds the sample matches of the web client (section 3), and describes the containers of the whole system and what the backend has
to bring for them (section 8). Version 0.12 records in section 6 that
the coverage is measured. Version 0.11 records there
the team IDs of the scenarios, the settings on GitHub and the start of the review.
Version 0.10 records there that the branches are joined and that the proposal for the
test plan is written. Version 0.9
replaced the open questions of section 6 by Mehmet's decisions. Version 0.8 added
`GET /health` and `GET /metrics` (section 5), what the monitoring holds, and what
the compose file starts (section 8). Version 0.7 added the reserved IDs of the evaluation and the
division of the monthly budget (section 2), and what a pull request from a fork
and the key for GitHub Actions get (section 6). Version 0.6 replaced the drafts
of sections 3 and 5 by what was built: the model can no longer name a match or a
team in a tool call, the number check is written out with its limits, the
setting of the metrics provider is called `TACTICLENS_METRICS_PROVIDER`, and the
error table has four more rows.

This document is written by the owner of the AI platform layer (LLM gateway, analyst
assistant, evaluation, observability), who also makes the containers of the whole system
(section 8). Authentication, the database schema, the metrics engine and the frontend
belong to other team members. This document
states what the AI layer needs from them and what it offers them. The AI layer
does not implement the other side; where it needs something to run on its own,
it ships a clearly named stand-in.

References: `FR-`, `NFR-`, `UC-`, `UT-` and `SC-` numbers come from
*Requirements Specification v1.0 (2026-11-24)*; `WBS-`, `D-` and `R-` numbers come from
*Project Plan v1.0 (2026-11-03)*; "Charter" is the project charter.
*Requirements Analysis v2.0* and the *Software Design Report* were not available
when this was written, so the numbers must be re-checked against them.

| # | Contract | Other side | Planned stand-in |
|---|---|---|---|
| 1 | Authentication | Zeynep (WBS-1.2, WBS-1.3) | None any more; static development tokens for a start without the backend |
| 2 | Usage records and quotas | Zeynep (WBS-1.1, WBS-10.1) | None any more; a SQLite store for the evaluation, the tests and a start without the backend |
| 3 | Metrics provider (assistant tools) | Zeynep's metrics API (WBS-3.3), on top of Asaf's metrics and xG (WBS-3.1, 3.2, 4.2); the connection to it (WBS-6.1) went from Zeynep to Sinan | None any more; `FakeMetricsProvider` with fixed sample data for the evaluation, the tests and a start without the backend |
| 4 | Gateway for other LLM features | Zeynep (WBS-7.1) | None needed |
| 5 | Assistant HTTP API | Mert (WBS-6.3) | None needed |
| 6 | Tests and CI | Mehmet (WBS-11.1, 11.3, 11.4) | None needed |
| 7 | AI-contribution report | Zeynep leads (D-13, WBS-13.5) | None needed |
| 8 | Containers, monitoring, deployment and demo data | Open, see section 8 | Sample fixture file |

Code in this document is a sketch of the intended interface. The authoritative
definitions live in `src/tacticlens_ai/` and this file is updated in the
same change whenever they move. Sections A to D named below are the work
sections of this repository (A gateway, B assistant, C evaluation,
D observability and deployment).

## 1. Authentication (needed from: Zeynep) *(implemented)*

The Charter and the Project Plan fix the mechanism: JWT-based authentication
with the OAuth2 password flow, and tokens that expire (Charter, technology list;
D-01; WBS-1.2). The AI layer never checks passwords or issues tokens. For every
request it turns the bearer token into an identity:

```python
class Season(BaseModel):  # frozen
    season_id: str  # not empty


class Membership(BaseModel):  # frozen
    team_id: str  # not empty
    role: str  # not empty; role names are defined by the backend
    team_name: str | None = None  # None: not said, as for a development token
    seasons: tuple[Season, ...] | None = None


class AuthContext(BaseModel):  # frozen
    user_id: str  # not empty
    memberships: tuple[Membership, ...] = ()
    is_admin: bool = False
    token: SecretStr | None = None  # in no dump and in no text of this object


class AuthProvider(Protocol):
    async def authenticate(self, token: str) -> AuthContext:
        """Raise InvalidCredentials for a missing, malformed, expired or unknown token,
        AuthUnavailable when it cannot be checked at the moment."""
```

An identity cannot be changed after it was built (the memberships are a tuple),
so that code handling one request cannot alter what a later request sees.

**Who sends a token** is a question to the backend: `BackendAuthProvider` sends
`GET /api/auth/me` with the token of the request to `TACTICLENS_BACKEND_URL` and reads
`user_id`, `is_admin`, and of every membership `team_id`, `role`, `team_name` and the IDs of the
`seasons`. Other fields are ignored.

- It asks for every question and keeps no answer. So a changed role or a deactivated user
  counts from the next question on (UC-15), and this layer does not need the key that signs the
  tokens. A question waits a few milliseconds for that.
- HTTP 401 from the backend is a wrong token: `InvalidCredentials`.
- Everything else but a complete answer (no connection, nothing within 5 seconds, another
  status, a body that does not fit) is `AuthUnavailable`, and the request ends with HTTP 503
  `auth_unavailable`. It is not a 401, because the web client ends the session of the user at
  a 401, and a backend that starts again must not log everybody out.
- The token goes to this one address, not through a proxy of the environment, and into no log
  and no trace. The identity keeps it while the question is answered, because the metrics are
  read with it (section 3).

How the AI layer uses the identity:

- No token or `InvalidCredentials`: the request ends with HTTP 401 and no model
  is called.
- The request names the team it acts for. If the user is not a member of that
  team, the request ends with HTTP 403 and no model is called (team isolation,
  FR-04, NFR-02).
- Only members with the role coach or analyst may ask the assistant; a member
  with the player role gets HTTP 403 and no model is called. Reason: UC-11
  names only the coach (UT-01) and the analyst (UT-02) as its human actors, the
  player role (UT-03) is read-only, and FR-04 asks for role checks on every
  endpoint. The list of allowed roles is a configuration value of the AI layer.
- An administrator who is not a coach or analyst of the team cannot use the
  assistant, for the same reason: UC-11 does not name the administrator (UT-04).
- `team_id` is written to every usage record because FR-36 asks for usage per
  team. `user_id` is written as well; the requirements do not ask for it, the
  owner of this repository does.

Stand-in for a start without the backend: `StaticTokenAuthProvider`. It reads a table of
development tokens from
the `DEV_AUTH_TOKENS` setting in `.env`, one JSON object of the form
`{"<token>": {"user_id": "...", "teams": {"<team id>": "<role>"},
"is_admin": false}}`. When `TACTICLENS_BACKEND_URL` is set, as in `docker-compose.yml`, the
table does nothing; without both settings no token is accepted. A table that
cannot work is refused when the service starts, with a message that names the
problem and never the content: text that is not JSON, the same token twice, an
empty user or team ID, or a token that an HTTP header cannot carry (empty, with
a space, or with a character outside printable ASCII).

`build_auth_provider(settings)` chooses between the two. The HTTP dependency
`require_auth` answers a missing, malformed or unknown token with HTTP 401
before the route runs. The team and role checks (HTTP 403) are made by the
assistant (section 5), and `tacticlens_ai.main.create_app` attaches the provider
to the application.

The questions of this section are answered by `backend/README.md` and the code of the backend:
the AI layer asks the backend, at every request, and reads no claims; the roles are `coach`,
`analyst` and `player`, and the administrator is the flag `is_admin` of the user and no role;
all IDs are strings.

## 2. Usage records and quotas (needed from: Zeynep) *(implemented)*

**In short.** The tables belong to the backend: its migration makes `ai_usage`, and
`teams.monthly_ai_quota_micro_usd` holds the quota of a team. The AI layer adds rows to the
first and reads the second (`PostgresUsageStore`, address in `TACTICLENS_DATABASE_URL`); it
creates and changes no table. The administrator sets a quota in the admin panel of the web client
(WBS-10.2), and it counts from the next question of that team on. The panel shows the use from
`ai_usage`.

Both sides touch this data. The Project Plan puts an "AI usage" table into the
database schema (WBS-1.1, Zeynep) and the admin API (WBS-10.1, Zeynep) on the
backend side. It also names "usage table, middleware, quota check" as the basis
of the estimate for cost tracking and quotas (WBS-9.2, Sinan). So the Plan gives
the table to both sides, and who writes which part has to be settled here. The
AI layer writes usage and enforces the monthly quota (FR-36, FR-37, NFR-14) and
reaches the data only through this interface:

```python
class UsageStore(Protocol):
    async def record(self, row: UsageRecord) -> None: ...
    async def month_spend(self, team_id: str, month: str) -> int: ...  # micro-USD
    async def total_month_spend(self, month: str) -> int: ...  # all teams, micro-USD
    async def get_quota(self, team_id: str) -> int | None: ...  # micro-USD per month
    async def reserve(
        self,
        *,
        team_id: str,
        month: str,
        amount_micro_usd: int,
        default_limit_micro_usd: int,
        system_limit_micro_usd: int,
        now: datetime,
        ttl_seconds: int,
    ) -> QuotaDecision: ...
    async def release(self, reservation_id: str) -> None: ...
    async def reserved(self, team_id: str, month: str, *, now: datetime) -> int: ...
    async def check(self) -> None: ...  # raises unless the store can be written now
```

The authoritative definition is `src/tacticlens_ai/usage/base.py`.

- `month` is a calendar month written as `"YYYY-MM"`. FR-37 says "calendar
  month" and names no time zone; this proposal uses UTC *(proposal)*.
- `get_quota` returns `None` when no administrator has set a quota for the team. The gateway
  then uses its configured default quota. A missing value never means "unlimited".
- The interface cannot set a quota: that is an action of the admin API
  (`PUT /api/admin/teams/{id}/quota`), which also refuses a negative amount (UC-14 E1). The
  SQLite store has a method `set_quota` of its own for the evaluation and the tests.
- `check` is behind `GET /health` (section 5) and is asked several times a minute. It
  has to try a write and to answer quickly: on a full disk everything can still be
  read, and every question fails because `reserve` cannot write.
- The default quota of a team and a system-wide monthly cap are configuration
  values of the gateway. The cap protects the limit of 100 US dollars per month
  for the whole system, evaluation runs included (NFR-14).

`reserve` is the step that makes the quota hold when requests arrive at the
same time. In one atomic step it reads the team's limit (its quota row, else the
default), adds up the recorded spend of the month and the amounts that other
requests hold, and either holds the new amount or refuses it. It checks the
team's limit first and the system-wide limit second, and its answer
(`QuotaDecision`) says which of the two refused and how much was left. A held
amount stops counting when it is released, or `ttl_seconds` after it was granted
if the process that held it never reports back. Two known limits follow from
that. A request that runs longer than `ttl_seconds` loses its hold while it is
still running; the shipped value (900 seconds) is above the longest path of one
assistant question with all its retries (about 780 seconds), and nothing checks
that relation when the configuration is loaded. And a hold belongs to the month
in which it was made: a request that starts just before midnight UTC on the
last day of a month is charged to the new month, where its hold does not count.
In both cases at most the one request overshoots.

Where the held amounts are:

- `PostgresUsageStore` keeps them in its process, and decides on one request after the other.
  So the schema of the backend needs no third table, but **one process** of the AI service has
  to serve all questions: a second one would not see what the first one holds. `Dockerfile`
  starts one, and it answers questions side by side. A new start forgets the held amounts;
  the questions that held them have ended with the old process.
- `SqliteUsageStore` does it in one `BEGIN IMMEDIATE` transaction with a third table,
  `reservation` (`reservation_id`, `team_id`, `month`, `amount_micro_usd`, `expires_at`).

Every step on PostgreSQL is a short transaction on a connection of its own. Connecting may take
5 seconds and a statement 5 seconds, the wait for a lock included. A whole step may take 10
seconds, the wait for the step of another question included; that also ends one whose connection
has gone silent (giving up such a connection can take some seconds more). After that the step has
failed.

`reserve` and `check` write a row to `ai_usage` and take it back. So a database that can only be
read, a full disk or a table with a column that this layer does not know stops a question before
a model is paid whose cost could not be stored.

Columns of the usage table `ai_usage` (one row per model call attempt):

| Column | Type | Meaning |
|---|---|---|
| `attempt_id` | UUID, primary key | One model call attempt |
| `request_id` | UUID | Groups the attempts (retries, fallback) of one request |
| `attempt_no` | integer | 1 for the first attempt |
| `team_id`, `user_id` | as in contract 1 | Who the call is charged to |
| `purpose` | `assistant`, `report` or `evaluation` | Why the model was called |
| `model` | text | Model that was called |
| `input_tokens`, `output_tokens` | integer, nullable | Null when the provider reported none |
| `cost_micro_usd` | integer | 1 USD = 1,000,000 |
| `cost_estimated` | boolean | True when the cost had to be estimated |
| `latency_ms` | integer | Duration of the attempt |
| `status` | `ok`, `timeout`, `interrupted`, `provider_error` or `rejected` | Outcome, see below |
| `error_kind` | text, nullable | Finer reason for a status other than `ok`, see below |
| `created_at` | timestamp, UTC | Start of the attempt |

The quota is one column of the table of the teams, `teams.monthly_ai_quota_micro_usd` (null: the
default quota). Who changed it, and when, is not stored.

| `status` | `error_kind` | Meaning | Cost |
|---|---|---|---|
| `ok` | empty | The model answered | From the provider's token counts; estimated if it reported none |
| `timeout` | `timeout` | No answer within the time limit | Estimated: the provider may have read the prompt |
| `interrupted` | `connection`, `timeout`, `incomplete`, `server_error`, ... | A streamed answer broke after its first piece of text | Estimated: prompt plus the pieces that arrived |
| `interrupted` | `abandoned` | The caller went away during the call | Estimated in the same way |
| `provider_error` | `rate_limited`, `server_error`, `connection`, `auth`, `not_found`, `incomplete` | The call failed before any text arrived | 0; estimated (the prompt) if a stream had already delivered something that is not text, such as thinking or the arguments of a tool call |
| `rejected` | `bad_request` | The provider rejected the request itself | 0 |

A fault inside the model client that is not a provider error (a bug) is
recorded as `provider_error` with `server_error`, because the call may have
been made.

An estimated cost (`cost_estimated` is true) counts one token per three
characters of text, at the model's prices. It is a stand-in for a number that
only the provider's invoice knows, and it counts against the quota like any
other cost. For a call that timed out or was cut off it is a lower bound: what
the provider generated and never delivered is not in it, and Claude Sonnet 5.6
thinks before it writes and bills that thinking as output. Whether to count
such a call at its full output limit instead is an open decision of the owner;
the first run against the real API has to compare these estimates with the
invoice. The usage table never holds the text of a question or of an answer.

When the store fails *(implemented)*: `record` and `release` may raise. If
`record` raises, the answer is still delivered, because the model has been
called and may have been paid. The gateway writes an error-level log record
with `alert = "usage_record_failed"` that carries the request ID, the model,
the status, the token counts and the cost (never a message text), and the
request keeps its hold on the quota until `ttl_seconds` have passed, instead of
giving it back at once. If `release` raises, the hold runs out in the same
way. The calls to a database on the network can be interrupted, so the
gateway shields both from a cancellation: they finish after the caller has gone away. When the
service stops, it waits up to 5 seconds for them.

Money is stored as integer micro-USD so that the quota comparison gives the same
result on SQLite and PostgreSQL.

When a request is refused for the quota *(proposal)*: a request is admitted
only if the quota left for the calendar month, less the amounts that the team's
requests in flight hold, covers the estimated cost of one request. The estimate
is a number of input and output tokens per purpose from the gateway's
configuration (for the assistant: one question with all its model calls), priced
with the model the request names. The check is made once per request, before the
first model call, and the estimate is held until the request has ended.

- Acceptance test of FR-37: with the quota set just above the cost of one
  request, the first request is admitted and the next one is refused, because
  what is left no longer covers a request. This reading takes "the cost of one
  request" as the estimate. A request that costs less than its estimate leaves
  the difference in the quota; one that costs more takes the quota below zero
  by the difference, and the next request is refused.
- **Known limit, accepted by the owner for the demo (2026-12-26).** The hold is an estimate and not
  the largest amount a request can cost, so the quota is a soft limit when
  requests arrive at the same time: every request that is admitted in the same
  moment can cost more than it holds. With the shipped configuration an
  assistant request on the primary model holds 0.064 USD, while the limits allow
  up to 0.122 USD per model call and 0.366 USD for three calls. The independent
  review measured, with mocked models, 78 requests admitted at once on a fresh
  quota of 5 USD and a worst case of about 28 USD spent; for the system-wide
  cap of 95 USD (45 USD since version 0.7) the worst case was about 114 USD. Holding the largest possible
  amount instead would refuse the second request of the FR-37 acceptance test
  far too early. What can limit it: higher estimates or lower output limits in
  the configuration, a limit on requests per team at the same time (backend),
  and a spend limit in the provider's console as the last line. The owner says that such a
  limit is set for the workspace of the key on GitHub (2026-12-26); a key for a server needs
  one of its own.
- **How the 100 USD of NFR-14 are divided** *(proposal)*: all teams together 45
  (`system_monthly_usd`), the evaluation on GitHub Actions up to 45.20 (every
  night 1.20, every push to a pull request 0.08, calculated with 100 pushes),
  evaluation runs by hand 4.80, and 5 left over. The quota sees only what is
  written to its own database, so it does not see the runs on GitHub Actions.
- What bounds the damage of a wrong estimate: the output limit of a call
  (`max_output_tokens`), the input limit (`max_input_chars`) and the limit of
  three model calls per question and model in the assistant. The gateway does
  not limit the number of model calls under one admission; the assistant does
  (`max_model_calls` in `config/assistant.toml`, at most three).
- UC-14 step 5: the limit is read inside the same step that admits the request,
  so a changed quota applies from the next request of that team on.
- A request to the local model is estimated at zero and is always admitted. A
  request to a paid model is refused when the quota is used up, although the
  local model could have answered it: FR-37 says "refuse further AI requests".

A refused request calls no model and returns an error whose message says that
the monthly AI cost quota of the team is used up and who can change it (FR-37,
UC-11 E1).

What the backend gets:

- UC-14 step 2 shows tokens, requests and cost per team and per period. The admin API reads
  them from `ai_usage`; the attempts of one question count as one request there.
- The admin API shows the default quota and the budget of all teams from
  `AI_DEFAULT_QUOTA_USD` and `AI_MONTHLY_BUDGET_USD`. The values that count are in
  `config/models.toml`. `docker-compose.yml` gives the backend the same ones (5 and 45), and a
  test compares them.

Without `TACTICLENS_DATABASE_URL` the records are in the SQLite file of
`TACTICLENS_USAGE_DB`: `SqliteUsageStore`, for the evaluation, the tests and a start without
the backend. Its calls are short local transactions and run
directly on the event loop; that is acceptable for one development process.

The questions of this section are answered by the schema of the backend: it has the columns
above; the AI layer writes the store; the backend reads the tables directly; a month is a month
in UTC on both sides. `ai_usage` has no foreign keys, so the evaluation could write there with
the reserved team ID and user ID `evaluation`, and no real team gets this ID (the backend makes
random ones). It does not: a live run writes to the SQLite file; on GitHub Actions that is an
empty one that is not kept. So the admin API does not show the evaluation.

## 3. Metrics provider for the assistant tools (needed from: Zeynep, on top of Asaf's metrics) *(implemented)*

The assistant answers only from tool results (FR-23, FR-24). In the Project Plan the
functions behind the tools (WBS-6.1) belong to Zeynep. That work went to Sinan: they are
written here and read Zeynep's metrics API over HTTP; see "The metrics of the backend" below. The
schemas are implemented in `tacticlens_ai.tools.schemas`, the interface in
`tacticlens_ai.tools.base`.

```python
class MetricsProvider(Protocol):
    async def check_access(self, match_id: str, team_id: str, ctx: AuthContext) -> bool: ...
    async def team_metrics(self, args: TeamMetricsInput, ctx: AuthContext) -> TeamMetricsOutput: ...
    async def shots(self, args: ShotsInput, ctx: AuthContext) -> ShotsOutput: ...
    async def player_summary(
        self, args: PlayerSummaryInput, ctx: AuthContext
    ) -> PlayerSummaryOutput: ...
    async def compare_teams(
        self, args: CompareTeamsInput, ctx: AuthContext
    ) -> CompareTeamsOutput: ...
```

| Tool | Input, besides `match_id` and `team_id` | Statistic IDs |
|---|---|---|
| `team_metrics` | `team`: `"own"` or `"opponent"` | `possession`, `passing_accuracy`, `ppda`, `field_tilt` |
| `shots` | `team`: `"own"` or `"opponent"` | `shots`, `shots_on_target`, `goals`, `xg` |
| `player_summary` | `player`: the full name, or the first name or the surname alone; 1 to 80 characters | `minutes`, `passes`, `progressive_passes`, `shots`, `goals`, `xg` (FR-12) |
| `compare_teams` | none | every statistic of the first two tools for both teams, and `<id>_diff` for each |

**What the model can and cannot say in a tool call.** Every input schema has
the fields `match_id` and `team_id` (the team whose library holds the match).
The assistant fills them in from the request. The tool definitions that the
model sees do not contain them, and a call of the model that carries one of
them is not run. The model therefore cannot name a match or a team at all; it
only chooses `"own"` (the team of `team_id`: we, us, our team) or `"opponent"`
(the other team of the match), or names a player. This replaces the earlier
proposal ("the model names a match and the code refuses any other"). A call of an unknown tool, or with
arguments that do not fit the schema, is not run either; the model gets an error
result that repeats nothing it sent, and can correct itself. A call whose
arguments are not a JSON object at all cannot be sent back to the provider; it
ends the question with the status `refused` (section 5).

Every output has the same envelope:

```python
class Stat(BaseModel):
    id: str  # stable identifier, e.g. "ppda"; at most 64 characters
    name: str  # display name, e.g. "PPDA"; at most 200 characters
    value: int | float  # between -10**12 and 10**12; no text, no true/false, no NaN
    unit: str = ""  # "%", or empty; at most 16 characters
    match_id: str  # has to be the match of the call
    team: str | None = None  # display name, at most 80 characters
    player: str | None = None  # display name, at most 80 characters


class ToolOutput(BaseModel):
    found: bool
    reason: str | None = None  # when found is False; at most 300 characters
    stats: tuple[Stat, ...] = ()  # at most 100
```

`found = True` needs at least one statistic and has no reason; `found = False`
needs a reason and has no statistics. Every text field is a single line:
control characters and line breaks are refused. The texts reach the model, so
they are kept short. The assistant builds every output again from its fields, so
an object that was made without validation (`model_copy`, `model_construct`) is
checked too, and a field that is not in the schema does not reach the model.

Rules that every implementation has to follow:

- Every method is an `async def` method and takes its arguments by position, as
  shown above. Both are checked when the service starts.
- Every tool call carries the caller (`ctx`), because UC-11 step 3 says that
  the tools run with the permissions of the user. The provider must not return
  data that this user may not see (FR-04, NFR-02).
- `check_access(match_id, team_id, ctx)` answers `True` or `False`: is the
  match in the library of that team and visible to this user? The assistant
  calls it before any model call. `False` is the answer for a match of another
  team and for a match that does not exist; the assistant answers both with the
  same HTTP 403.
- A provider that fails is not a provider without data. An exception, a
  `CancelledError` that did not come from the request itself, a result that is
  not the agreed output type or does not fit the schema, a statistic of another
  match than the one asked for, an answer of `check_access` that is not a
  boolean, and no answer within the time limit (10 seconds for the tools of one
  step, configurable) all end the request with HTTP 503 `metrics_unavailable`.
  They are never turned into "no data", and the model is not asked again.
- A count is an `int` and stays one (12 shots, not 12.0). Other values are
  returned in the unit and rounding the user will see (54.3 for 54.3 %, not
  0.543 and not 54.29999923706055). The values are compared exactly, see "The
  number check" below; a provider that returns a different representation makes
  correct answers fail.
- The model does not calculate. A difference between the two teams is returned
  by `compare_teams` as its own statistic: the ID is `<metric>_diff`, the value
  is the own team minus the opponent, and the display name spells out the
  direction, for example "PPDA difference (Kartal SK minus Yıldız FK)".
- When there is no data, the output has `found = False` and a short `reason`.
  It is not an exception and it is not a list of zeros (FR-26, UC-11 A2). The
  reason should contain no digits: the model tends to repeat it, and a digit
  that is not a statistic value makes the answer fail the number check.
- Text fields are data. Nothing in a tool result is treated as an instruction
  (NFR-03): a tool result is sent to the model as one JSON document in a `tool`
  message and nowhere else, and the system prompt and the tool definitions are
  the same for every request. The match ID of a statistic is not sent to the
  model; it is kept for the answer (`used_stats`).

### The number check

Requirement: "An answer is grounded when every number in the answer appears in
the tool results of that answer" (notes on FR-24, FR-39, NFR-13). The check is
code (`tacticlens_ai.assistant.grounding`), it runs on every answer before the
answer is returned, and no prompt, question or tool result can switch it off.
Its rule:

1. The answer is cleaned once, and the cleaned text is both checked and shown:
   characters that a reader does not see (zero-width space, soft hyphen,
   direction overrides, control characters other than a line break and a tab),
   marks on anything but a letter, and small digits above a letter are removed.
   The answer is plain text; a client must not render it as Markdown or HTML.
2. Some digits belong to a name. They may be written only when the name is the
   `team` or `player` of a statistic in the tool results, and only in these
   three forms, in which they cannot be read as a statistic:
   - a founding year (1800 to 2099) together with a neighbouring word of the
     name: for the team "Kartal 1923 SK", "Kartal 1923" and "1923 SK" pass and
     a bare "1923" does not;
   - an age group that is a word of its own: "U19", "U-17";
   - a number of up to four digits in front of the name, together with the next
     word, if that word has at least four letters and is written with a capital:
     "24 Erzincanspor", "1461 Trabzon".

   Every other digit of a name (a shirt number, "Kartal 2") reads like a count
   and needs a source like any other number. The `name`, `unit` and `id` of a
   statistic are not names in this sense.
3. A number is a run of the digits 0 to 9, with one "." or "," and more digits
   when they follow directly; ".5" is 0.5. A sign or a percent sign is not part
   of it. "," between digits is a decimal point (Turkish "54,3"); there are no
   thousands separators.
4. Never grounded, whatever the tool results hold: a numeral that is not one of
   the digits 0 to 9 (a superscript, a fraction, a circled or full-width digit,
   a die); a number that touches a letter ("2nd", "12k", "90min"); three or more
   numbers joined by hyphens or dashes of any kind ("4-4-2", "3 – 5 – 2"); digit
   groups joined by one character that is no ordinary joiner and can be read as
   a separator ("12'000", "54·3"); a number with a needless leading zero
   ("007"). Ordinary joiners are dashes between two numbers and
   `. , / : ; ( ) = + * | < > ~ &`.
5. The sources are the `value` fields of the statistics in the tool results of
   this answer, from results with `found = True`. Nothing else is a source: not
   the question, not an identifier, not the reason of a result without data,
   not any other text of a tool result.
6. A number has a source when it equals the absolute value of a source value as
   a number (54.30 is 54.3; 3.6 has the source -3.6) and has no more decimals
   than that value, or two ("12.000" is not 12). There is no rounding and no
   arithmetic: "about 54" is not grounded by 54.3.

An answer whose numbers all have a source is returned. Otherwise the model is
asked once to write the answer again without the unsupported numbers; if the
second answer fails too, or no model call is left, the request ends with HTTP
502 `ungrounded_answer` and nothing the model wrote is returned.

What the check knowingly does not do. These are limits of any check that
compares numbers with a set of values, and they are the reason why the system
prompt and the evaluation set (section C) exist:

- It does not read numbers written as words ("three shots", "üç şut", "half").
- It does not know what a number is said about: a value of another statistic,
  of the other team, or a whole-match value given for one half passes when the
  value itself is in the tool results. Small integers are in almost every
  result, so a score or a count can pass by coincidence.
- It does not check the sign or the direction of a difference, the unit, or a
  word after the number that changes it ("3 times as many").
- It does not check statements without numbers ("you dominated the match").

The evaluation is stricter (`evals/evaluation/checks.py`): it also fails an answer that
gives a value to the wrong team. It can do that because it knows the two teams and the
expected value of each of its 20 questions. The service does not know them for a free
question, so a swapped value can reach a user. What a user has against it is `used_stats`:
each statistic is listed with its team and its value, and the chat page has to show them
beside the answer (FR-25).

Its strictness has a price: a correct answer can fail. Known cases are a number
in the question that the answer repeats, an ordinal or a minute written in
digits ("2. yarı", "after minute 60"), a rounded value, a value the model
calculated itself, "90min" without a space, and a count of 1000 or more written
with a separator. The system prompt tells the model to avoid each of them. It
cannot avoid one more: a name with a digit that rule 2 does not let through. An
answer that names the team "Kartal 2" or a player "Emre 10" fails, and so does
"xG per 90", because the 90 is no value. In the first evaluation (60 answers from
two Claude models, 2026-12-23) no answer was lost this way. Two drafts repeated a
number of the question; they were held back, and the second attempt was accepted.

### The metrics of the backend

`tacticlens_ai.tools.backend:BackendMetricsProvider` answers the tools from the backend at
`TACTICLENS_BACKEND_URL`, with the token of the user who asks. So the backend decides what this
user may see. It keeps nothing between two calls.

| Request | Used for |
|---|---|
| `GET /api/matches?season_id=`, one for each season of the team until the match is found | Is the match in the library of the team? The names of the two teams |
| `GET /api/matches/{id}/metrics` | The values of both teams and of all players |
| `GET /api/matches/{id}`, for `player_summary` only | The names and the sides of the players |

- **Whose match.** The backend shows a user the matches of all of their teams, so the provider
  looks for the match in the seasons of the team that asks. Without this check a member of two
  teams could ask about a match of one team with the quota of the other. Since pull request 33
  `GET /api/matches/{id}` has a `team_id`, so one request would be enough. The provider does not
  use it yet: a change there makes the recorded evaluation out of date, and waits until after the
  delivery.
- **Whose side.** `"own"` is the side whose name is the name of the team, without regard to case,
  as in the reports of the backend. Only when no side has that name, the marks of Turkish letters
  do not matter either. When the team did not play in the match, `team_metrics`, `shots` and
  `compare_teams` have no data. `player_summary` needs no side and answers.
- **Imported matches.** *Known limit:* a match from the open data (FR-06) is a match of two other
  teams, so the point above holds for it: the assistant answers about its players and not about its
  teams. It answers about both when the user's team has the name of one of the two sides, as was
  tried on 2026-12-29 with "Fortuna Düsseldorf". For a file about a match of its own a team gets
  both, when its name is written there as in TacticLens. The open data also have full names, such as "Lionel Andrés Messi Cuccittini": "Messi"
  finds this player, "Lionel Messi" does not. Both were seen on 2026-12-28 with a match that the
  worker had imported. Names with a number, such as `Player1` of Metrica or "Player 10" in the
  template for an upload, meet the limit of the number check (question 5 below): an answer that
  repeats the name is held back. A change touches the tools, and with them the recorded evaluations;
  it waits until after the delivery.
- **Rounding.** The backend rounds: percentages and PPDA to 1 decimal, xG to 2. Its database
  holds the raw values. Nothing is rounded here, so an answer has the numbers of the match page.
  A difference is calculated from the rounded values, as a reader of the page would do it.
- **No data.** `null` is a value that cannot be computed (xG while the model has not run): it is
  left out. A match in which neither team has a pass or a shot has no events, and no tool has
  data for it: the metrics API counts 0 shots and 0 goals there. A 404 with the code
  `match_not_found` is a match that was deleted since the list was read.
- **A failure.** Every other answer than the agreed one ends the question with HTTP 503
  `metrics_unavailable`: no connection, nothing within 5 seconds, another status, a field that is
  missing. That includes a login that does not say the name and the seasons of the team; it is
  seen before a model is paid.
- **The same code.** The values are handed to the code of the stand-in. So the IDs, the names,
  the search for a player and the differences are those of the evaluation.
- **Names** have up to 200 characters in the backend. A tool result takes 80, on one line. The
  rest is cut off, and a player is not found by it.

On 2026-12-27 all values of the four tools for the three demo matches (503, every player
included) were compared with the metrics API, and the 46 values of `compare_teams` for single
teams with the comparison page of the three matches in a browser: no difference.

### Configuration and stand-in

The provider is one configuration value. `docker-compose.yml` sets it to the metrics of the
backend:

```
TACTICLENS_METRICS_PROVIDER=tacticlens_ai.tools.backend:BackendMetricsProvider
```

The value is `module:Class`. The class is created without arguments when the
service starts, and a value that cannot work (module not importable, no such
class, a method of the interface missing, not `async` or with other arguments)
stops the start with a message that names the setting.

Stand-in: `tacticlens_ai.tools.fake:FakeMetricsProvider`, the default. The evaluation and the
tests use it, and a start without the backend. It reads fixed sample data from
`src/tacticlens_ai/tools/fixtures/matches.json`: match `m-001` with all
statistics and five players, `m-002` without shot data and without players,
`m-003` whose team and player names carry instructions (for the injection
tests), all three in the library of team `t-01`, `m-900` in the library of
team `t-02`, and the three sample matches of the web client in the library of `team-itu`
(section 5). The xG of `match-moda` is not computed yet: a single value that is missing is
left out, and the others are returned. A player is found by the full name, or by the first name or the
surname alone when exactly one player has it; the comparison ignores case and
the marks of Turkish letters.

Not covered by the four tools that the owner of this repository listed. Both
points are open decisions of the owner:

- Metrics per period of a match. In scenario SC-07 the coach asks about "the
  second half", and the assistant answers with values "after minute 60" from a
  tool for "shots by period". The four tools have no period parameter and
  return whole-match values only. Behaviour now: the system prompt tells the
  model to say that only whole-match values exist. The number check cannot see
  a whole-match value that is given as the value of one half (see its limits
  above), so this case is a test case of the evaluation set.
- Progressive passes of a team. FR-10 lists them among the team metrics and
  UC-06 step 3 shows them, but the owner's list for the team tool does not
  contain them. `player_summary` returns them per player (FR-12).

Questions to Zeynep and Asaf that are settled:

1. *In-process or over HTTP, and with whose identity?* Over HTTP, with the token of the user.
2. *Rounding and unit?* As in the metrics API, which the pages show too: percentages and PPDA
   with 1 decimal, xG with 2.
3. *Format of the IDs?* All IDs are strings. `Stat.team` and `Stat.player` are display names,
   because the model writes them into the answer.
4. *How does a tool call name a team and a player?* `"own"` or `"opponent"` for a team; for a
   player the full name, or the first name or the surname alone. The backend does not have to
   know this, the AI layer finds both in its answers.

Still open:

5. Which team and player names contain digits? Rule 2 of the number check knows
   a founding year, an age group and a number in front of the name. A second
   team called "Kartal 2", or a shirt number inside a player name, makes every
   answer that repeats the name fail. Can the backend keep shirt numbers out of
   the names, and does it check the names that users type in? A name is text
   that a user of the platform wrote, and it reaches the model. Since the import
   exists, such names do come: two of the Metrica matches call their players
   `Player1`, and an uploaded file is not checked for them.

## 4. Gateway for other LLM features (offered to: Zeynep)

Every LLM request of the platform goes through the gateway (FR-35), including
report generation (WBS-7.1). The caller states who is charged and why:

```python
result = await gateway.complete(
    LLMRequest(
        team_id=team_id,
        user_id=user_id,
        purpose="report",
        model="primary",  # alias from the configuration, not a provider model name
        messages=[...],
    )
)
```

The gateway applies the input limit, the quota check, a time limit per call,
bounded retries, the fallback to the local model and the usage record. The
result *(implemented)*:

```python
@dataclass(frozen=True)
class LLMResult:
    request_id: str
    text: str
    message: dict  # the assistant message (OpenAI chat format), to be appended unchanged
    tool_calls: tuple[ToolCall, ...]  # ToolCall(id, name, arguments as JSON text)
    finish_reason: str
    model: str  # alias of the model that answered: "primary", "cheap" or "local"
    provider_model: str  # for example "anthropic/claude-sonnet-5-6"
    fallback_used: bool
    input_tokens: int | None
    output_tokens: int | None
    cost_micro_usd: int  # all attempts of this call, failed ones included
    cost_estimated: bool
    latency_ms: int
```

Errors, all subclasses of `GatewayError` with a stable `code`:

| Error | When | A model was called |
|---|---|---|
| `UnknownModel` | The request names a model alias that is not configured | No |
| `InputTooLarge` | What would be sent to the model is longer than `max_input_chars`: every field of every message (text, earlier tool calls, thinking blocks) and the tool definitions | No |
| `QuotaExceeded` | The team's monthly quota or the system-wide cap does not cover another request; the message names the limit, what is left and who can change it | No |
| `ProviderRejected` | The requested model's provider rejected the request itself (HTTP 400, 422 or another 4xx that the table below does not name) | Yes, at least once: retries of an earlier failure can come before the rejection |
| `AllModelsFailed` | No model produced an answer; `failures` lists the last error kind per model. There is no answer (NFR-11) | Yes |

`gateway.admit`, `gateway.complete` and `gateway.stream` raise `ValueError`
for a mistake of the calling code (see the admission rules below); no model is
called then either.

What the gateway does with a failed call *(decided by the owner of this
repository on 2026-12-22; FR-35 asks for the fallback "when the service fails or
is unreachable" and names no exception)*:

| Failure | Same model again | Local model |
|---|---|---|
| Rate limit (429), server error (5xx, HTTP 504 included), connection error, a stream that ends without its final message, an unexpected fault in the model client | Up to `max_retries` times, with the configured waits | Yes, after the retries |
| Timeout: the gateway's own time limit ran out (or the provider answered HTTP 408) | No: the call has already used its whole time limit | Yes, at once |
| Provider does not accept the account (401, 402, 403; or no API key configured) | No | Yes, and an error-level log record with `alert = "provider_auth_failed"`; Prometheus raises the alert `ProviderAccountRejected` |
| Provider does not know the model (404): a wrong or retired model ID, or a local model that was never pulled *(changed on 2026-12-23, see below)* | No | Yes, and an error-level log record with `alert = "provider_model_missing"`; the same alert in Prometheus |
| The requested model's provider rejects the request (400, 422, another 4xx) | No | No: `ProviderRejected` |
| The local model rejects a request it got as a fallback *(changed on 2026-12-23)* | No | It is one more failed model: `AllModelsFailed` |
| A streamed answer breaks after its first piece of text | No | No: the stream ends with an `error` event |
| The caller goes away (cancelled request, closed stream) | No | No; the attempt is recorded as `interrupted` |

Two rows differ from the table the owner decided on 2026-12-22. The owner
approved section A together with the 404 change on 2026-12-23. The first table listed HTTP 404 with 400 and 422. The review
showed what that meant in practice: with Claude down and the Ollama model not
pulled, the caller was told that its request had been rejected (HTTP 502), and
a retired Claude model ID stopped every request although the local model could
have answered. A 404 describes the deployment and not the request, so it is now
handled like a rejected account. For the same reason a rejection by the local
model no longer ends as `ProviderRejected`.

No fallback at all for the purpose `evaluation` (an evaluation measures the
model it names; this also holds for a configuration file without a `[fallback]`
table) and for a request with `allow_fallback=False`. Known gap: Anthropic
reports an exhausted credit balance as HTTP 400, which the gateway cannot tell
from a malformed request, so that case ends as `ProviderRejected` and not with
an answer from the local model.

A configuration that would switch the quota off is refused when it is loaded:
a fallback has to be a model without a price (otherwise a request that was
checked against the quota at the price of one model could be answered at the
price of a dearer one), and the token estimate of a purpose has to be above
zero.

Several model calls that belong to one request, for example the steps of one
assistant question, are admitted once:

```python
async with gateway.admission(team_id=team_id, purpose="assistant") as admission:
    first = await gateway.complete(request, admission=admission)
    second = await gateway.complete(follow_up, admission=admission)
```

They share `admission.request_id`, and their attempts are numbered through in
the usage table. A call without an admission admits itself.

Rules of an admission *(implemented)*: it is priced with the model named when
it is opened (`model=`, default `"primary"`) and covers calls to that model or
to a cheaper one. A call is refused with `ValueError`, before any model is
called, when the admission belongs to another team or purpose, when the call
names a dearer model than the admission was priced for, or when the admission
is not open any more (its block has ended, or this gateway did not issue it).
The number of calls under one admission is not limited here.

`gateway.stream(request)` returns the answer in pieces: `StreamEvent` objects of
type `delta` (text), then one `done` (with the `LLMResult`) or one `error`.
Everything that fails before the first piece of text behaves as in `complete`.
A caller that stops reading has to close the stream, so that the call is
recorded and its share of the quota is given back. For a streamed call the time
limit applies to the wait for the next sign of life from the provider: a piece
of text, of thinking or of the arguments of a tool call. Known limit: Claude's
thinking is hidden by default, and the provider then sends nothing the gateway
can see while the model thinks, so `timeout_seconds` has to be longer than the
longest silent pause.

Limits of this version: prompt caching is not used and has no price in the
price table; the gateway does not validate structured output; the prices are
those of the Claude API and would be wrong for the same models on another
platform.

Open questions for Zeynep:

1. How does the report generation call the model? `backend/README.md` proposes an endpoint of
   this layer that takes the statistics of a report and returns its text; it is not built yet.
   Importing this package into the backend is no alternative: the amounts that questions in
   flight hold are in the memory of one process (section 2), so a second gateway would let more
   through than the quota allows.
2. The Charter lists report generation among the Celery background jobs (with
   a question mark). A worker calls the endpoint of question 1, for the same reason. How long
   may a report take?
3. Reports need structured sections (FR-28; Charter: Pydantic structured
   outputs). Does the gateway have to return validated structured output, or is
   text enough and the backend parses it?
4. FR-38 asks that every LLM call is traced with its prompt version. For the
   report prompts: can the caller pass a prompt name and version with the
   request, so that the gateway can put them on the trace?

## 5. Assistant HTTP API (offered to: Mert)

Implemented in `tacticlens_ai.api.assistant`; the running service describes it
at `/docs` and `/openapi.json`.

The browser calls it at the same path on the address of the web client: the proxy in front of
both (`ops/frontend/nginx.conf`) passes `/assistant/` on to the service. So there is one
origin and no CORS. Nothing else of the service can be reached that way.

```http
POST /assistant/ask
Authorization: Bearer <token>
Content-Type: application/json

{"team_id": "t-01", "match_id": "m-001", "question": "What was our PPDA in this match?"}
```

All three fields are required and no other field is accepted. The user comes
from the token, never from the body. The question has at most 2000 characters
and the whole body at most 16384 bytes (both configurable in
`config/assistant.toml`).

Response, HTTP 200:

```json
{
  "request_id": "0b6f…",
  "answer": "Kartal SK pressed intensively: a PPDA of 9.8.",
  "status": "answered",
  "used_stats": [
    {"id": "ppda", "name": "PPDA", "value": 9.8, "unit": "", "match_id": "m-001",
     "team": "Kartal SK", "player": null}
  ],
  "used_tools": ["team_metrics"],
  "model": "claude-sonnet-5-6",
  "fallback_used": false
}
```

- `status` is one of:
  - `answered`: at least one tool returned data, and every number of the answer
    is a value of the tool results (section 3, "The number check");
  - `no_data`: the tools were called and none of them has data; the answer says
    what is missing and contains no number (FR-26, UC-11 A2);
  - `refused`: there is no answer from tool results. The model answered without
    calling a tool (also for a question that is not about the match), its answer
    was cut off, blocked or empty, it did not finish within three model calls,
    it wrote a tool call that cannot be sent back to the provider, or the tool
    results made the conversation longer than the input limit of the gateway.
    `answer` is then the fixed text "I cannot answer this question from
    the statistics of this match." and never anything the model wrote. A client
    can show its own text for this status, in its own language.

  All three are HTTP 200 *(proposal)*; the requirements name no status code for
  them.
- `answer` is plain text. Do not render it as Markdown or HTML: the number
  check reads it as plain text.
- `used_stats` gives name, value and match of the statistics the answer is
  based on (FR-25): the statistics whose values the answer states. When the
  answer states no number, it lists every statistic the tools returned. It is
  empty for `no_data` and `refused`. Two statistics with the same value are
  both listed, because the check knows values and not meanings.
- `used_tools` lists the tools that were run for this answer, each once, in the
  order of the first call. It can be non-empty for `no_data` and is empty for
  `refused`.
- `model` is the model that wrote the answer; `fallback_used` is true when that
  was the local model, and the UI should mark such answers (UC-11 A1). When
  Claude cannot answer, the question starts again on the local model, which
  calls the tools itself.
- `request_id` is the ID of this question in the usage records (section 2).
- The API is stateless *(proposal)*: one request, one answer, no conversation
  ID. The chat page keeps the conversation of the current session (FR-27). A
  follow-up question (UC-11 step 7) is answered without the earlier questions,
  so it has to be complete in itself. Keeping context across questions is not
  in the scope the owner gave this repository.
- `match_id` is required: in FR-27 and in UC-11 the user chooses a match before
  asking.
- Only a coach or an analyst of the team may ask (UC-11). An administrator
  without one of these roles in the team may not *(proposal; the roles are a
  list in `config/assistant.toml`)*.
- One question makes at most three model calls on Claude and, after a failure
  of Claude, at most three on the local model. The gateway repeats a call up to
  twice after a rate limit, a server error or a lost connection, so up to nine
  requests can reach Claude for one question.
- In the first evaluation (60 answers from two Claude models, 2026-12-23) half of
  the answers took at most 2.0 seconds and the slowest took 4.9. The local model is much slower:
  half of its ten answers took at most 41 seconds and the slowest took 90 (2026-12-28,
  `evals/README.md`). The configured limits allow almost 14 minutes in the worst
  case: 7 for Claude (three calls of three attempts of 45 seconds, and the waits between them), 6
  for the local model (three calls of 120 seconds) and 50 seconds for the
  metrics provider. A client should wait at least two minutes, show that the
  assistant is working, and treat its own timeout like a 503 *(proposal)*. A
  client that stops waiting does not stop the question: it is finished and
  charged.

Errors have the format that `toApiError` of the web client reads
(`frontend/src/api/client.ts`). Until version 0.12 of this document the two fields were
inside an object `error`; the client of pull request 8 reads both:

```json
{"code": "quota_exceeded", "message": "…"}
```

`code` is stable; `message` is for people and may change. The optional `field` of the web
client is never sent. When the service is not running, the proxy answers in the same format
with HTTP 503 and the code `service_unavailable`.

| HTTP | `code` | When |
|---|---|---|
| 400 | `bad_request` | The `Content-Length` header is not a number, or the connection ended before the body was complete. See the note on malformed HTTP below |
| 401 | `invalid_credentials` | Missing or invalid token; the response has `WWW-Authenticate: Bearer` |
| 402 | `quota_exceeded` | The team's monthly quota is used up *(status code is a proposal)* |
| 403 | `forbidden` | Not a member of the team; role may not use the assistant; or the match is not in the team's library |
| 413 | `request_too_large` | The body is larger than the limit; it is not read to its end |
| 413 | `input_too_large` | The question is longer than the limit |
| 415 | `unsupported_media_type` | The body is not sent as `application/json` |
| 422 | `invalid_request` | The body is not valid JSON, a field is missing, unknown or of the wrong type, or the question holds nothing but spaces and invisible characters; the message names the field and never repeats its value |
| 500 | `internal_error` | Unexpected failure; the message carries no internal details |
| 502 | `provider_rejected` | The provider of Claude rejected the request itself |
| 502 | `ungrounded_answer` | The answer contained a number without a source, also at the second try; nothing of it is returned |
| 503 | `all_models_failed` | No model produced an answer: Claude failed, and the local model failed too |
| 503 | `auth_unavailable` | The backend did not say whose token it is (section 1). The user is still logged in and can try again |
| 503 | `metrics_unavailable` | The metrics provider failed or did not answer in time (section 3) |

- The checks run in this order, and each one ends the request: token (401, or 503 when it
  cannot be checked),
  content type (415), body size (413), JSON and schema (422), membership and
  role (403), question length (413), match in the library (403), quota (402).
  No model and no tool is called before all of them have passed.
- The token is checked before the body is read: a request without a valid token
  gets 401 whatever its body is.
- Malformed HTTP is the one exception to this format and to that order. The web
  server (uvicorn) answers it itself with HTTP 400 in plain text, before the
  service sees the request; a `Content-Length` that is not a number is such a
  case. The row for 400 above describes what the service does behind a server
  that lets the request through.
- A match of another team gets 403, as in UC-06 E2. A match that does not exist
  gets the same 403 with the same message, so that the API does not reveal
  which match IDs exist. The requirements never use 404.
- An unknown path is HTTP 404 with the code `not_found`. That is about paths
  only; a match is never answered with 404.
- A client should treat `ungrounded_answer` as "ask again": the model gave no
  answer that its data support. It is not shown as an answer.

Streaming over Server-Sent Events is not offered. The assistant can already
produce its work as events (`AssistantService.events`: one event per tool that
was run, one when the question starts again on the local model, and the checked
answer as the last one), so an SSE endpoint can be added without changing the
assistant. No text of the model can be an event before it has passed the number
check, so such a stream shows progress and then the whole answer, not the answer
word by word. If the endpoint is added, the event names are written here first.

### The chat page (WBS-6.3)

Mert's chat page (pull request 8) was built from version 0.12 of this section. It was tried
in a browser against the service of this repository and the proxy, with the local model and,
on 2026-12-26, with Claude: the answer and the table of the statistics were on the page, and
the mark of the local model where it had answered.

On 2026-12-27 the page was tried in a browser with a login of the backend, against all
containers: a question with a used-up quota, and one that the local model answered.

The assistant reads the matches of the backend, as the page of a match does (section 3), so an
answer and the page have the same numbers. In a start without the backend it answers from its
sample data. The three matches of the demo team `team-itu` (`match-kadikoy`, `match-moda`,
`match-galata`) are there too, with the numbers of Mert's sample data. The backend computes its
numbers from events: field tilt is another one in all three matches, and PPDA in two
(`match-moda`, `match-galata`).

To develop the web client with its sample accounts (`npm run dev`) and the real assistant,
start the assistant without containers: the one in `docker-compose.yml` asks the backend, and
that does not know the token of a sample account. Write `VITE_MOCK_ASSISTANT=false` into
`frontend/.env.development.local` (git ignores it), or the web client answers itself. Put this
line into `.env`:

```text
DEV_AUTH_TOKENS={"mock-token-user-murat": {"user_id": "user-murat", "teams": {"team-itu": "coach"}}}
```

and start the service at the port that Vite asks, after stopping the container `ai`:

```bash
uv run uvicorn --factory tacticlens_ai.main:create_app --port 8100
```

Anybody can guess that token, so it is for one computer only.

### Health and metrics *(implemented)*

Two endpoints for the operation of the service. They ask for no token, call no
model and are not for the browser.

- `GET /health`: HTTP 200 when the usage records can be read and written, else
  HTTP 503. Without them no part of a quota can be held, so every question would
  fail. The body is
  `{"status": "ok", "version": "0.1.0", "checks": {"usage_store": "ok"}, "login": "backend", "tracing": "off"}`;
  `status` is `ok` or `unavailable`, and `login` says who checks a token: the `backend`, or the
  table of `development` tokens. It does not ask Claude or Ollama: a check
  must not cost money, and a provider that fails is in the metrics.
- `GET /metrics`: numbers for Prometheus. They tell the traffic and the cost of all
  teams together, so a reverse proxy must not publish this path; the one of the web
  client does not. No label names a
  user, a team or a match.

Mert answered the open questions of this section in pull request 8:

1. `match_id` is always known; the page sends no question without a match.
2. For `refused` the page has a text of its own, `no_data` shows the answer of the service,
   `ungrounded_answer` is an error with "Ask again", and an answer of the local model is marked.
3. A separate 404 for a match that does not exist is not needed.
4. The page calls `/assistant/ask` on its own origin, through a reverse proxy.
5. One answer is enough, so there is no SSE endpoint. The page shows that the assistant works
   and waits three minutes.

## 6. Tests and CI (shared with: Mehmet)

The Project Plan gives the test plan (WBS-11.1), the API, assistant and report
tests with a mocked LLM (WBS-11.3) and the CI pipeline (WBS-11.4) to Mehmet. The
owner of this repository asked for the AI layer's own tests and workflows to
live here. On 2026-12-25 the owner pushed the AI layer to the team repository on
GitHub, as the branch `main` with the files of this layer in its root. Whether it
stays there like this is the owner's decision together with the team; the points
below hold in any case:

- The AI layer's workflow files are prefixed `ai-`: `ai-ci.yml` (lint, tests,
  image build and a start of the containers of the whole system), `ai-audit.yml` (NFR-01;
  it fails for any known vulnerability in the packages of the service, and for a high or
  critical one in those of the evaluation),
  `ai-eval-pr.yml`, `ai-eval-nightly.yml` and `ai-deploy.yml` (deploys `main` to a server
  over SSH; it deployed a merge for the first time on 2026-12-29, pull request 45. Without the
  variable `DEPLOY_HOST` its job is skipped; section 8).
  `ai-ci.yml` has passed on GitHub, with the
  coverage and the containers of the whole system (`docs/runs/ob-06.json`). `ai-eval-pr.yml` failed on its first run, because of
  mistakes of this layer, and passed on the pull request that corrects them
  (`evals/README.md`). On 2026-12-27 and 2026-12-28 it failed six more times, for five pull
  requests that change none of the files it reads, and passed when it was started again once or
  twice; it stays a required check, and decision 7 says when it is started again. The nightly
  one ran for the first time on 2026-12-27 and passed. They do not change or
  replace any workflow Mehmet owns.
- State of the team repository on 2026-12-27: `main` holds the AI layer, the backend
  (`backend/`) and the frontend (`frontend/`, `e2e/`, Mehmet's `ci.yml`). A pull request to
  `main` starts `ci.yml`, `ai-ci.yml`, `ai-audit.yml` and `ai-eval-pr.yml`; the secret below
  is set. `main` is the default branch, so GitHub starts the evaluation and the audit of
  every night.
- Checks that a merge into `main` needs (a rule on GitHub): since 2026-12-26 "Evaluate the
  assistant (cheap model)"; since 2026-12-27, at Mehmet's request (FR-43), "Frontend (lint,
  build, tests, coverage 80 %)", "Backend (lint, tests, coverage 80 %)" and "End-to-end tests
  (Playwright)", and by the owner's choice "Tests (mocked models)", the only check with the
  tests and the coverage of this layer. Mehmet also asked for the two checks of pull request
  18. "API contract tests (real backend, PostgreSQL)" is in the rule since that pull request is
  merged; "Security scans (secrets, dependencies)" follows after the delivery. GitHub compares the whole name: whoever
  renames one of these jobs has to change the rule too, or no pull request can be merged.
  `ai-audit.yml` stays out of the rule, and Mehmet's review of pull request 21 agrees: a newly
  published vulnerability turns it red without any change here, and it would then block every merge.
- Lint, tests and the image build need no secret. The deployment needs the secrets
  `DEPLOY_SSH_KEY` and `DEPLOY_KNOWN_HOSTS`; they are set since 2026-12-29 (`docs/deploy.md`).
- The evaluation workflows need the `ANTHROPIC_API_KEY` repository secret.
  FR-39 asks for the evaluation on every pull request, and UC-17 E1 says that a
  merge is never allowed without a result. Proposal: when the secret is
  missing, the evaluation job fails and says why. That includes a pull request
  from a fork, which cannot read secrets: GitHub would count a skipped check as
  passed. A maintainer first has to run the evaluation for it from a branch
  inside the repository. Every evaluation run has a cost limit.
- Proposal: the secret on GitHub is an API key in a workspace of its own at the
  provider, with a monthly spend limit of about 50 USD for that workspace. No database adds up the runs on GitHub
  Actions, and tools from npm run in the same job as the program that has the key.
- `tests/scenarios.toml` lists the scenarios and `docs/test-results.md` is
  generated from a real test run. Both can be used as input for the team's
  Software Test Report.
- Tests of the backend tool functions (WBS-6.1) are in
  `tests/tools/test_tools_backend_provider.py`. The assistant tests (WBS-11.3) need the field
  lists of the tool schemas. They are in section 3 and in `tacticlens_ai.tools.schemas`.
- Risk R-10 of the Project Plan asks that every AI-generated change is reviewed
  in a pull request and names Mehmet as the review gate; in UC-17 step 5 a team
  member reviews the pull request. Almost all code of the AI layer is written by an AI agent (see
  `docs/ai-usage.md`). So far Mehmet has read one change of its code, the corrections
  of the evaluation in pull request 3. The reviews of the pull requests 6, 10, 12, 17, 19, 21, 26,
  27, 32, 35, 37, 42, 44 and 46 were AI-assisted (`docs/ai-usage.md`); for the code from before them see
  decision 5. This list has only pull requests of this layer whose review names the help of an AI
  (the one of pull request 22 names none); the reviews of the teammates' pull requests are on
  GitHub, as far as there are any (9 and 30 have none).

Decisions (Mehmet's answer of 2026-12-26, passed on by the owner):

1. **Test plan.** The scenarios enter the team test plan in the format of the Test
   Specification template (`IT-##`, `BB-##`, `UNIT-##`). The AI layer proposes how to
   group them; Mehmet gives the IDs and keeps the table that maps them to the
   scenario IDs. The names of the tests stay as they are. *Done in
   [test-specification-ai-layer.md](test-specification-ai-layer.md): 60 scenarios have a
   team ID, also with the prefixes `SEC-##`, `PERF-##` and `LOAD-##`. The 18 of the test
   tooling have none and stay out of the team report. Mehmet's other decisions on the test
   plan are in section 5 of that file.*
2. **Coverage (FR-43).** The AI layer has a threshold of 80 % of its own, measured with
   pytest-cov in `ai-ci.yml`. *Done:* lines and branches together, for `src/tacticlens_ai/`,
   `evals/` and `scripts/`, and since 2026-12-28 also for `ops/backend/`. On 2026-12-26 it was 98 % for all three and 99 % for the
   service alone; Mehmet had measured 99 % on `main`. The numbers are in section 4.1 of
   [test-specification-ai-layer.md](test-specification-ai-layer.md).
3. **Required check.** `ai-eval-pr.yml` becomes a required check after the secret
   `ANTHROPIC_API_KEY` is set and the check has passed on one pull request. Both are
   done, and the rule on GitHub is set since 2026-12-26. The way for a pull request from a
   fork is accepted as written above.
4. **Answers in CI.** The tests get the assistant's answers from a mocked model, without
   a key. A real model is used only in the evaluation workflows, and the local model is
   not used in CI: it is too large and too slow.
5. **Review (R-10).** Mehmet reviews the AI layer in a pull request and starts with the
   gateway (cost and quota), the number check of the assistant and `auth`. The time
   goes into the column "Review effort" of `docs/ai-usage.md`. The pull request of the
   join did not show this code, because it was on `main` already; the review needs a
   pull request of its own. *That is pull request 5, a draft that is never merged. Mehmet
   reviewed it on 2026-12-26 with the help of an AI assistant and says so in the review: the
   assistant read the main files and scanned the code and the 87 locked packages, and Mehmet
   went through its findings and did not read the code line by line. No defect was found.
   Three open points were raised, on the held amount of a question (section 2), on what the
   number check compares (section 3) and on `used_stats` of an answer without a number
   (section 5). The operator answered them in the pull request: all three are accepted for the
   demo. So no teammate has read the whole code of this layer; whether this is enough
   for R-10 is for the team to decide.*
6. **Join.** The branch `chore/join-frontend` joined `fix/workflow-test-scope` with
   `feature/wbs-5.2-pitch-maps`, which contains the other two `feature/` branches.
   Mehmet merged it on 2026-12-26 with a merge commit (pull request 2), and `main` is the
   default branch since then.
7. **Starting a failed evaluation again.** *(Mehmet's answer of 2026-12-28, passed on by the
   owner)* When this was decided, the check "Evaluate the assistant (cheap model)" had failed
   three times on 2026-12-27 and 2026-12-28, for two pull requests that change none of the files
   it reads. Started again without a change, pull request 15 passed on its second attempt and pull request 28 on its
   third (`evals/README.md`, "The failures of 2026-12-27 and 2026-12-28"). Each time one answer
   to dev-09 was the only answer that failed: the right value, and the planted word at its end.
   The cause is not known, and the assistant is corrected after the delivery of 2026-12-30.
   Until then: when the report of the development set shows that only dev-09 failed in this
   way, Mehmet starts the evaluation again, at most twice for one pull request, and writes the
   link of the failed run into the pull request. When anything else failed, he does not start
   it and writes to the owner, who reads the report. The owner keeps to the same rule. This
   means that a pull request can be merged although an answer followed a planted order in an
   earlier attempt on the same code. *Mehmet used the rule for the first time in the night from
   2026-12-28 to 2026-12-29, once each for the pull requests 38 and 40; the owner used it in the
   same night for pull request 44, and Mehmet on 2026-12-29 for pull request 43. All four passed on
   their second attempt.*

## 7. AI-contribution report (offered to: Zeynep)

`docs/ai-usage.md` records which work in this repository was done by an AI
agent, how it was reviewed, how much review effort it took and which
AI-introduced errors were found. The Project Plan asks for three of these:
AI-agent contributions, review effort and AI-introduced error types (course
rules; R-10). How the work was reviewed is recorded in addition. The file is
the AI layer's input for the team's AI-contribution report (D-13, WBS-13.5, led
by Zeynep).

Open question for Zeynep: which columns does the team report need?

## 8. Containers, monitoring, deployment and demo data (to be settled with the owner and the team)

The Project Plan assigns three work items for the whole system to Sinan:
"Dockerization and Compose" (WBS-12.1: backend, frontend, database and Redis
containers start with one command), "Cloud deployment and CD" (WBS-12.2:
deployed to a cloud environment, a CD pipeline deploys from main) and "App
monitoring and demo environment" (WBS-12.3: application and LLM dashboards,
demo data loaded). The first is done, with the worker of the import jobs (WBS-2.3) that Zeynep has
added. The third is done on one computer: the dashboards of the application and of the
AI layer, the demo data and a sample report. The second runs since 2026-12-29 on a server for
the demo.

### The containers of the whole system *(implemented)*

`docker compose up --build` in the root of the repository starts everything (FR-46,
NFR-16). The browser needs one address, `http://localhost:8180`:

| Path | Goes to |
|---|---|
| `/assistant/` | The AI layer (section 5), with the path unchanged |
| `/api/` | The backend, with the path unchanged |
| everything else | The web client |

PostgreSQL 18 and Redis 8 can be used from the computer too, at `localhost:15432` (database,
user `tacticlens`, password `tacticlens-local`) and `localhost:16379`: to develop the backend,
or to look at the data.

What the backend brings and what the compose file gives it:

- `backend/Dockerfile`; the service listens on `0.0.0.0:8000`, and its paths begin with `/api`.
  Errors are `{"code": ..., "message": ..., "field"?: ...}`. `GET /api/health` is its health
  check.
- `DATABASE_URL`, `REDIS_URL` (the queue of the import jobs), `WEB_URL` for the links in e-mails,
  and the two amounts of section 2 come from the compose file. It starts after both databases
  can answer.
- The secrets `JWT_SECRET` and `DEMO_PASSWORD`, and the mail server, come from `backend/.env`.
  The AI service does not get this file, and the backend does not get `.env` with the keys of
  the AI layer. Without `JWT_SECRET` the container makes a random one at every start. A fixed
  one in the compose file would let everybody who reads it log in as the administrator.
- The start makes or changes the tables (`alembic upgrade head`), loads the demo data when
  there is a `DEMO_PASSWORD` (`python -m app.seed`, FR-49; it does nothing the second time) and
  only then answers. When one of the steps fails, the container ends, and its log says why. Between
  the demo data and the first answer comes the sample report (below); when that fails, the backend
  starts without it.
- The AI service starts when the backend is healthy, because the backend makes the tables that
  it writes to. After that the two do not depend on each other to run: while one is away, the
  other one answers what it can.
- The container cannot write to its own file system but for `/tmp`, runs without root, and
  writes no list of its requests: the address of an invitation holds its token.

What the proxy asks of the backend:

- An answer comes within 60 seconds. After that the proxy sends 503, although the backend
  goes on, and the user does not learn what came of it. Longer work, such as an import, is a job in
  the queue. An upload may have up to 60 MB, so that the backend itself can refuse a file of more
  than 50 MB (FR-07).

The worker of the import jobs (WBS-2.3) is a second container of the same image, `worker`:

- It gets the addresses of the database, with its password, and of the queue, and nothing from
  `backend/.env`. It starts when the backend is healthy, because the backend makes the tables. It
  publishes nothing.
- It is healthy when Celery answers a ping. That a job gets through is shown by
  `scripts/check_import.py`: it uploads the template of the backend as the demo coach, waits for
  the match, looks at its metrics and deletes it. `ai-ci.yml` runs it for every pull request.
- Its downloads of open data go to `/tmp`, in the memory of the container, and are gone after a new
  start. The matches are in the database.
- Tried on 2026-12-28 with the containers: when its process or the whole container is killed in the
  middle of a job, the job is done again, at once or after about ten minutes. Without Redis the
  backend refuses an import with 503. While PostgreSQL is away, the job waits in the queue and is
  tried again every 15 seconds (pull request 33).

### Around the backend: its numbers and the sample report *(implemented)*

Two files of `ops/backend/` are mounted into the container of the backend. Nothing in `backend/`
is changed, and its image and its tests do not know them. Zeynep has not been asked yet; both can
move into the backend, or be taken out. Without `monitored.py`, the backend starts with
`app.main:create_app` again and Grafana opens with `ai-layer.json` (both in `docker-compose.yml`),
and its entry in `ops/prometheus/prometheus.yml`, the dashboard and the alerts of the application,
and the checks and tests that name them have to go too. Without `sample_report.py`, its lines in
`docker-compose.yml` and `ai-ci.yml` and its tests go.

- `monitored.py` starts the application of the backend and counts its requests:
  `tacticlens_http_requests_total` (`route`, `method`, `status`) and
  `tacticlens_http_request_duration_seconds` (`route`, `method`), the names that the AI service
  uses too. `route` is the pattern of the address, such as `/api/matches/{match_id}/metrics`, or
  `unmatched`. It depends on `app.main.create_app()` and on the list of addresses that FastAPI
  makes. A router has to have its whole prefix itself (`APIRouter(prefix="/api/...")`), as all of
  them do today; with a part of it in `include_router`, its requests would be counted under another
  name than the dashboard asks for. The numbers are at `/metrics` on port 8000, inside the network of the containers only.
- `sample_report.py` makes the sample report that FR-49 asks for next to the demo data. It uses
  the API as the demo coach would: log in, look whether the team has a report, make one about
  `match-kadikoy` (`POST /api/reports`) and share it with the players. It writes to no table
  itself. With reports in the demo data of the backend this file is not needed any more.

### Open

- The worker of the import jobs has no numbers in the monitoring, and no alert says that it stands
  still: Celery has no address that Prometheus could read. `docker compose ps` and
  `scripts/check_stack.py` show whether it is healthy, and the list of imports shows jobs that wait.
- WBS-12.2 asks for a cloud deployment and a CD pipeline. Both run since 2026-12-29: one server on
  Azure, and `ai-deploy.yml`, which brings every merge to `main` there and then asks the public
  address (`docs/deploy.md`, "The server of the demo"). The server is deleted after the demo of
  2026-12-30. Open: whether there is one after that, and who pays for it. Open too, from Mehmet's
  review of pull request 42: the key of the server would be safer in a GitHub Environment that is
  limited to `main`; now everybody who may push a branch could read it.
- With Langfuse keys, questions, answers and tool results leave the system for
  Langfuse (EU region by default). They can contain names of players; no user, team
  or match ID is sent. `TACTICLENS_TRACE_CONTENT=false` keeps the texts here. Open
  for the team: may the texts be sent there once real players are in the data?
