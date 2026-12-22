# Contracts between the AI platform layer and the rest of TacticLens

**Status: proposal v0.2 (2026-12-22). Nothing in this document is agreed yet.**
Each section names the teammate who owns the other side; a contract counts as
agreed only after that person confirms it. Points that are the choice of this
proposal, and not a requirement, are marked *(proposal)*.

This repository contains only the AI platform layer (LLM gateway, analyst
assistant, evaluation, observability). Authentication, the database schema, the
metrics engine and the frontend belong to other team members. This document
states what the AI layer needs from them and what it offers them. The AI layer
does not implement the other side; where it needs something to run on its own,
it ships a clearly named stand-in.

References: `FR-`, `NFR-`, `UC-` and `SC-` numbers come from *Requirements
Specification v1.0 (2026-11-24)*; `WBS-`, `D-` and `R-` numbers come from
*Project Plan v1.0 (2026-11-03)*; "Charter" is the project charter.
*Requirements Analysis v2.0* and the *Software Design Report* were not available
when this was written, so the numbers must be re-checked against them.

| # | Contract | Other side | Stand-in shipped here |
|---|---|---|---|
| 1 | Authentication | Zeynep (WBS-1.2) | Static development tokens |
| 2 | Usage records and quotas | Zeynep (WBS-1.1, WBS-10.1) | SQLite store |
| 3 | Metrics provider (assistant tools) | Zeynep (WBS-6.1), on top of Asaf's metrics (WBS-3.1, 3.2) | Fake provider with fixed sample data |
| 4 | Gateway for other LLM features | Zeynep (WBS-7.1) | None needed |
| 5 | Assistant HTTP API | Mert (WBS-6.3) | None needed |
| 6 | Tests and CI | Mehmet (WBS-11.1, 11.3, 11.4) | None needed |
| 7 | AI-contribution report | Zeynep leads (D-13, WBS-13.5) | None needed |
| 8 | Containers and demo data | Open, see section 8 | Sample fixture file |

Code in this document is a sketch of the intended interface. The authoritative
definitions will live in `src/tacticlens_ai/` and this file is updated in the
same change whenever they move. Sections A to D named below are the work
sections of this repository (A gateway, B assistant, C tests and evaluation,
D observability and deployment).

## 1. Authentication (needed from: Zeynep)

The Charter and the Project Plan fix the mechanism: JWT-based authentication
with the OAuth2 password flow, and tokens that expire (Charter, technology list;
D-01; WBS-1.2). The AI layer never checks passwords or issues tokens. For every
request it turns the bearer token into an identity:

```python
class Membership(BaseModel):
    team_id: str
    role: str  # role names are defined by the backend


class AuthContext(BaseModel):
    user_id: str
    memberships: list[Membership]
    is_admin: bool = False


class AuthProvider(Protocol):
    async def authenticate(self, token: str) -> AuthContext:
        """Raise InvalidCredentials for a missing, malformed, expired or unknown token."""
```

How the AI layer uses it:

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

Stand-in: `StaticTokenAuthProvider` reads development tokens from `.env`.

Open questions for Zeynep:

1. How does the AI layer verify the JWT: a shared secret, a public key, or an
   introspection endpoint of the backend?
2. Names of the claims that carry the user ID, the team memberships with their
   roles, and the administrator flag.
3. The exact role strings (for example `coach`, `analyst`, `player`, `admin`).
4. Type of the IDs (UUID, integer, string).
5. UC-15 says that a role change or a deactivation takes effect at the next
   request. If roles and status travel as claims inside the token, the AI layer
   keeps accepting an old token until it expires. Should the AI layer ask the
   backend on every request instead, or is a short token lifetime the agreed
   answer?

## 2. Usage records and quotas (needed from: Zeynep)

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
    async def get_quota(self, team_id: str) -> int | None: ...  # micro-USD per month
    async def set_quota(self, team_id: str, limit_micro_usd: int, updated_by: str) -> None: ...
```

- `month` is a calendar month written as `"YYYY-MM"`. FR-37 says "calendar
  month" and names no time zone; this proposal uses UTC *(proposal)*.
- `get_quota` returns `None` when the team has no quota row. The gateway then
  uses its configured default quota. A missing row never means "unlimited".
- `set_quota` refuses a negative limit and keeps the old one (UC-14 E1).
  `updated_by` is the user ID of the administrator who made the change.
- The default quota of a team and a system-wide monthly cap are configuration
  values of the gateway. The cap protects the limit of 100 US dollars per month
  for the whole system, evaluation runs included (NFR-14).

Proposed columns of the usage table (one row per model call attempt):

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
| `status` | `ok`, `timeout`, `interrupted`, `provider_error` or `rejected` | Outcome |
| `created_at` | timestamp, UTC | Start of the attempt |

Proposed quota table: `team_id` (primary key), `monthly_limit_micro_usd`,
`updated_at`, `updated_by`.

Money is stored as integer micro-USD so that the quota comparison gives the same
result on SQLite and PostgreSQL.

When a request is refused for the quota: the exact rule ("how much must be left
for a request to be admitted") is fixed together with the gateway in section A
and is added to this document in the same change. It has to satisfy two things
that the requirements already state:

- the acceptance test of FR-37: with the quota set just above the cost of one
  request, the next request is refused;
- UC-14 step 5: a changed quota applies from the next request of that team on.

A refused request calls no model and returns an error whose message says that
the monthly AI cost quota of the team is used up and who can change it (FR-37,
UC-11 E1).

What the backend gets:

- The administrator's "set quota" action (FR-41, UC-14) calls `set_quota`.
- Usage per team and month (UC-14 step 2) comes from the usage table or from
  `month_spend`.

Stand-in: `SqliteUsageStore`, used until the team's PostgreSQL schema exists.

Open questions for Zeynep:

1. Does the backend want these exact columns in its schema, or its own table
   that the AI layer adapts to?
2. Who writes the PostgreSQL implementation of `UsageStore` (see the overlap of
   WBS-1.1 and WBS-9.2 above)?
3. Should the AI layer expose quota and usage over HTTP, or will the backend
   import the store directly?
4. Evaluation runs (FR-39) call models without a team or a user. Should their
   rows use a reserved system team and system user, or should `team_id` and
   `user_id` be nullable? This proposal prefers reserved IDs, so that every row
   can be charged to someone and the columns stay non-null *(proposal)*.

## 3. Metrics provider for the assistant tools (needed from: Zeynep, on top of Asaf's metrics)

The assistant answers only from tool results (FR-23, FR-24). According to the
Project Plan, the backend tool functions (WBS-6.1, Zeynep) implement the
Pydantic tool schemas agreed in the assistant work item (WBS-6.2, Sinan), and
the assistant is built against stub tools until the real ones exist. The AI
layer therefore proposes the schemas, and the backend owns the functions behind
them.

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

| Tool | Returns |
|---|---|
| `team_metrics` | Possession, pass accuracy, PPDA and field tilt of one team in one match |
| `shots` | Shots and xG of one team in one match |
| `player_summary` | Summary statistics of one player in one match |
| `compare_teams` | The same metrics for both teams of one match, with the differences |

The field lists of the four input and output schemas are written together with
the assistant (section B) and added here in the same change. Until then the
table above and the rules below are the whole proposal.

Rules that every implementation has to follow:

- Every tool call carries the caller (`ctx`), because UC-11 step 3 says that
  the tools run with the permissions of the user. The provider must not return
  data that this user may not see (FR-04, NFR-02).
- `check_access(match_id, team_id, ctx)` answers whether the match is in the
  library of that team and visible to this user. The assistant calls it before
  any model call.
- The assistant runs a tool call only for the `match_id` of the request. If the
  model asks for another match, the call is not run and the model gets an error
  result. This is enforced in code and does not depend on the prompt.
- Every output has the same envelope:

  ```python
  class Stat(BaseModel):
      id: str  # stable identifier, e.g. "ppda"
      name: str  # display name, e.g. "PPDA"
      value: int | float
      unit: str  # "%", "" ...
      match_id: str
      team: str | None = None
      player: str | None = None


  class ToolOutput(BaseModel):
      found: bool
      reason: str | None = None  # set when found is False
      stats: list[Stat] = []
  ```

- A count is an `int` and stays one (12 shots, not 12.0). Other values are
  returned in the unit and rounding the user will see (54.3 for 54.3 %, not
  0.543). The assistant checks in code that every number in an answer appears
  in the tool results of that answer, so a provider that returns a different
  representation makes correct answers fail that check.
- The model does not calculate. A difference between two teams is returned by
  `compare_teams` as its own statistic: the ID is `<metric>_diff`, the value is
  the first team minus the second team, and the display name spells out the
  direction (for example "PPDA difference (Team A minus Team B)").
- When there is no data, the output has `found = False` and a short `reason`.
  It is not an exception and it is not a list of zeros (FR-26, UC-11 A2).
- Text fields are data. Nothing in a tool result is treated as an instruction
  (NFR-03).

Switching from the fake provider to the real one is one configuration value,
for example `METRICS_PROVIDER=tacticlens_backend.assistant_tools:BackendMetricsProvider`.

Stand-in: `FakeMetricsProvider` with fixed sample data in a fixture file.

Not covered: metrics per period of a match. The scenario SC-07 shows such a
question ("in the second half", "after minute 60"). The four tools listed by
the owner of this repository have no period parameter, so the assistant answers
such a question with `no_data` and says which data are missing. Whether a
period parameter is added is an open decision of the owner.

Open questions for Zeynep and Asaf:

1. Will the real provider be called in-process (Python import) or over HTTP? If
   over HTTP: how is the user's identity passed on, by forwarding the user's
   token or with a service credential plus the user ID?
2. Exact metric names, units and rounding as shown in the UI.
3. Format of match, team and player IDs.
4. How does a tool call name a team and a player: by ID, by name, or by
   "home"/"away"? And how does the assistant learn which of the two teams of a
   match is the user's own team, so that "our PPDA" can be answered?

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

The gateway applies the timeout, bounded retries, the fallback to the local
model, the quota check and the usage record. It raises typed errors:
`QuotaExceeded`, `InputTooLarge`, `AllModelsFailed`. When all models fail there
is no answer (NFR-11). The type of `result` (text, model that answered, whether
the fallback was used, tokens, cost) is defined with the gateway in section A
and added here in the same change.

Open decision of the owner of this repository, listed here because it changes
what callers see: FR-35 and NFR-11 ask for the fallback "when the service fails
or is unreachable" and make no exception. The plan of this repository falls
back on a timeout, a rate limit (429), a server error (5xx) and a connection
error. Not yet decided: a provider authentication error (401 or 403, for
example a revoked API key). The two options are "answer with the local model
and raise an alert" and "fail at once with an error".

Open questions for Zeynep:

1. Does report generation run inside the same process (import of this package)
   or does it need an HTTP endpoint on the gateway? With an import, the backend
   process runs its own gateway instance: it needs the provider key in its own
   environment, and both instances must write to the same PostgreSQL usage
   store, otherwise the quota is counted twice.
2. The Charter lists report generation among the Celery background jobs (with
   a question mark). The gateway interface is `async`. If reports run in a
   Celery worker, is a synchronous wrapper needed?
3. Reports need structured sections (FR-28; Charter: Pydantic structured
   outputs). Does the gateway have to return validated structured output, or is
   text enough and the backend parses it?

## 5. Assistant HTTP API (offered to: Mert)

Draft; the final shape is fixed when the assistant is implemented (section B).

```http
POST /assistant/ask
Authorization: Bearer <token>
Content-Type: application/json

{"team_id": "t-01", "match_id": "m-001", "question": "What was our PPDA in this match?"}
```

Response, HTTP 200:

```json
{
  "answer": "…",
  "status": "answered",
  "used_stats": [
    {"id": "ppda", "name": "PPDA", "value": 9.8, "unit": "", "match_id": "m-001", "team": "…"}
  ],
  "used_tools": ["team_metrics"],
  "model": "claude-sonnet-5-6",
  "fallback_used": false
}
```

- `status` is one of:
  - `answered`: the answer is based on tool results;
  - `no_data`: the tools were called and the data does not exist; the answer
    says which data are missing (FR-26, UC-11 A2);
  - `refused`: the question is not about the match data, or the model answered
    without calling a tool. No statistics are shown (FR-26).

  All three are HTTP 200 *(proposal)*; the requirements name no status code for
  them.
- `used_stats` gives name, value and match for every statistic the answer is
  based on (FR-25). It is empty for `no_data` and `refused`.
- `used_tools` lists the tools that were actually called for this answer. It
  can be non-empty for `no_data` and is empty for `refused`.
- `fallback_used` is true when the local model wrote the answer; the UI should
  mark such answers (UC-11 A1).
- The API is stateless *(proposal)*: one request, one answer, no conversation
  ID. The chat page keeps the conversation of the current session (FR-27). A
  follow-up question (UC-11 step 7) is answered without the earlier questions,
  so it has to be complete in itself. Keeping context across questions is not
  in the scope the owner gave this repository.
- `match_id` is required: in FR-27 and in UC-11 the user chooses a match before
  asking.

Errors use one envelope:

```json
{"error": {"code": "quota_exceeded", "message": "…"}}
```

| HTTP | `code` | When |
|---|---|---|
| 401 | `invalid_credentials` | Missing or invalid token |
| 402 | `quota_exceeded` | The team's monthly quota is used up *(status code is a proposal)* |
| 403 | `forbidden` | Not a member of the team; role may not use the assistant; or the match is not in the team's library |
| 413 | `input_too_large` | Question longer than the limit |
| 422 | `invalid_request` | Body is not valid JSON, or a field is missing or has the wrong type |
| 502 | `ungrounded_answer` | The answer contained a number without a source, twice |
| 503 | `all_models_failed` | Primary and local model both failed |

- A match of another team gets 403, as in UC-06 E2. A match that does not exist
  gets the same 403, so that the API does not reveal which match IDs exist.
  The requirements never use 404.
- Two more cases get a row here when sections A and B define them
  *(proposal)*: the provider rejects the request itself (HTTP 400 from the
  provider), and the metrics provider fails (an exception, not `found = False`).
  Until then a client should treat any other 5xx as "no answer".

Streaming over Server-Sent Events is prepared but switched off. If it is
enabled, the event names will be added here first.

Open questions for Mert:

1. Is `match_id` always known to the chat page, as FR-27 implies?
2. How should `no_data`, `refused` and fallback answers look in the UI?
3. Does the UI need a separate 404 for a match that does not exist?
4. Does the browser call the AI layer directly (then it needs CORS settings and
   its own public address), or through the backend or a reverse proxy?

## 6. Tests and CI (shared with: Mehmet)

The Project Plan gives the test plan (WBS-11.1), the API, assistant and report
tests with a mocked LLM (WBS-11.3) and the CI pipeline (WBS-11.4) to Mehmet. The
owner of this repository asked for the AI layer's own tests and workflows to
live here. Whether the AI layer stays in a repository of its own or moves into
the team repository is the owner's decision together with the team; the points
below hold in both cases:

- The AI layer's workflow files are prefixed `ai-` (`ai-ci.yml`,
  `ai-eval-pr.yml`, `ai-eval-nightly.yml`). They do not change or replace any
  workflow Mehmet owns.
- Lint, tests and the image build run without any secret.
- The evaluation workflows need the `ANTHROPIC_API_KEY` repository secret.
  FR-39 asks for the evaluation on every pull request, and UC-17 E1 says that a
  merge is never allowed without a result. Proposal: when the secret is
  missing, the evaluation job fails and says why; the only exception is a pull
  request from a fork, which cannot read secrets and is reported as "not run".
  Every evaluation run has a cost limit.
- `tests/scenarios.toml` lists the scenarios and `docs/test-results.md` is
  generated from a real test run. Both can be used as input for the team's
  Software Test Report.

Open questions for Mehmet:

1. Should these scenarios be merged into the team test plan, and under which
   IDs?
2. FR-43 blocks a merge below 80 % coverage. Is the coverage measured per
   repository or package, and does the AI layer have to meet 80 % on its own?
3. Is `ai-eval-pr.yml` a required check for merging?
4. How do the assistant tests (WBS-11.3) and the end-to-end tests (WBS-11.5)
   get assistant answers in CI without an API key: from a mocked model inside
   the AI layer, or from the local model?

## 7. AI-contribution report (offered to: Zeynep)

`docs/ai-usage.md` records which work in this repository was done by an AI
agent, how it was reviewed, how much review effort it took and which
AI-introduced errors were found. The Project Plan asks for exactly these three
things (course rules; R-10). The file is the AI layer's input for the team's
AI-contribution report (D-13, WBS-13.5, led by Zeynep).

Open question for Zeynep: which columns does the team report need?

## 8. Containers and demo data (to be settled with the owner and the team)

The Project Plan assigns "Dockerization and Compose" (WBS-12.1: backend,
frontend, database and Redis containers start with one command) and "App
monitoring and demo environment" (WBS-12.3: dashboards, demo data loaded) to
Sinan. The owner of this repository asked for this repository to contain only
the AI layer. These two do not fit together yet, and this document does not
resolve it:

- This repository's `docker-compose.yml` will start only the AI layer and the
  tools it needs (the service, Ollama, Prometheus, Grafana).
- FR-46 asks that backend, frontend, database and job queue start with a single
  command. That needs a compose file for the whole system. Open: who writes it,
  in which repository, and how the AI layer is added to it.
- FR-49 and NFR-12 ask for pre-loaded demo data. The fake metrics provider
  reads a fixture file with sample matches. Open: who loads the demo data of
  the whole system, and should the fixture contain the same matches?
