# Contracts between the AI platform layer and the rest of TacticLens

**Status: proposal v0.1 (2026-12-22). Nothing in this document is agreed yet.**
Each section names the teammate who owns the other side; a contract counts as
agreed only after that person confirms it.

This repository contains only the AI platform layer (LLM gateway, analyst
assistant, evaluation, observability). Authentication, the database schema, the
metrics engine and the frontend belong to other team members. This document
states what the AI layer needs from them and what it offers them. The AI layer
does not implement the other side; where it needs something to run on its own,
it ships a clearly named stand-in.

References: `FR-`, `NFR-`, `UC-` and `SC-` numbers come from *Requirements
Specification v1.0 (2026-11-24)*; `WBS-` numbers come from *Project Plan v1.0
(2026-11-03)*. *Requirements Analysis v2.0* and the *Software Design Report*
were not available when this was written, so the numbers must be re-checked
against them.

| # | Contract | Other side | Stand-in shipped here |
|---|---|---|---|
| 1 | Authentication | Zeynep (backend, auth) | Static development tokens |
| 2 | Usage records and quotas | Zeynep (database schema, admin API) | SQLite store |
| 3 | Metrics provider (assistant tools) | Zeynep (backend tool functions, WBS-6.1) | Fake provider with fixed sample data |
| 4 | Gateway for other LLM features | Zeynep (report generation, WBS-7.1) | None needed |
| 5 | Assistant HTTP API | Mert (chat UI, WBS-6.3) | None needed |
| 6 | Tests and CI | Mehmet (test plan, CI pipeline, WBS-11) | None needed |
| 7 | AI-usage reporting | Zeynep (AI-usage reporting) | None needed |
| 8 | Demo data and containers | Whole team | Sample fixture file |

Code in this document is a sketch of the intended interface. The authoritative
definitions will live in `src/tacticlens_ai/` and this file is updated in the
same change whenever they move.

## 1. Authentication (needed from: Zeynep)

The AI layer never checks passwords or issues tokens. For every request it needs
to turn a bearer token into an identity.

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

- No token or `InvalidCredentials`: the request ends with HTTP 401 and no model is called.
- The request names the team it acts for. If the user is not a member of that
  team, the request ends with HTTP 403 (team isolation, NFR-02).
- An administrator without a team membership cannot use the analyst assistant,
  because the requirements describe the administrator as platform-wide and not
  working with match analysis.
- `user_id` and `team_id` are written to every usage record (FR-36).

Stand-in: `StaticTokenAuthProvider` reads development tokens from `.env`.

Open questions for Zeynep:

1. Token format and how to verify it (shared secret, public key, or an
   introspection endpoint of the backend).
2. Names of the claims that carry the user ID, the team memberships and the
   administrator flag.
3. Type of the IDs (UUID, integer, string).

## 2. Usage records and quotas (needed from: Zeynep)

The project plan puts an "AI usage" table in the database schema (WBS-1.1) and
the admin API (WBS-10.1) on the backend side. The AI layer writes usage and
enforces the monthly quota (FR-36, FR-37, NFR-14), so both sides touch the same
data. The AI layer accesses it only through this interface:

```python
class UsageStore(Protocol):
    async def record(self, row: UsageRecord) -> None: ...
    async def month_spend(self, team_id: str, month: str) -> int: ...  # micro-USD
    async def get_quota(self, team_id: str) -> int | None: ...  # micro-USD per month
    async def set_quota(self, team_id: str, limit_micro_usd: int) -> None: ...
```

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

What the backend gets:

- The administrator's "set quota" action (FR-41) calls `set_quota`.
- Usage per team and month comes from the usage table or from `month_spend`.
- When the quota is used up, the AI layer does not call a model and returns an
  error whose message says that the monthly quota is used up and who can change
  it (FR-37, UC-11).

Stand-in: `SqliteUsageStore`, used until the team's PostgreSQL schema exists.

Open questions for Zeynep:

1. Does the backend want these exact columns in its schema, or its own table
   that the AI layer adapts to?
2. Who writes the PostgreSQL implementation of `UsageStore`?
3. Should the AI layer expose quota and usage over HTTP, or will the backend
   import the store directly?

## 3. Metrics provider for the assistant tools (needed from: Zeynep, on top of Asaf's metrics)

The assistant answers only from tool results (FR-23, FR-24). According to the
project plan, the backend tool functions (WBS-6.1) implement the Pydantic tool
schemas agreed in the assistant work item (WBS-6.2). The AI layer therefore owns
the schemas, and the backend owns the functions behind them.

```python
class MetricsProvider(Protocol):
    async def check_access(self, match_id: str, ctx: AuthContext) -> bool: ...
    async def team_metrics(self, args: TeamMetricsInput) -> TeamMetricsOutput: ...
    async def shots(self, args: ShotsInput) -> ShotsOutput: ...
    async def player_summary(self, args: PlayerSummaryInput) -> PlayerSummaryOutput: ...
    async def compare_teams(self, args: CompareTeamsInput) -> CompareTeamsOutput: ...
```

| Tool | Returns |
|---|---|
| `team_metrics` | Possession, pass accuracy, PPDA and field tilt of one team in one match |
| `shots` | Shots and xG of one team in one match |
| `player_summary` | Summary statistics of one player in one match |
| `compare_teams` | The same metrics for both teams of one match, with the differences |

Rules that every implementation has to follow:

- Every output carries `found` and a flat list of statistics:

  ```python
  class Stat(BaseModel):
      id: str  # stable identifier, e.g. "ppda"
      name: str  # display name, e.g. "PPDA"
      value: float
      unit: str  # "%", "" ...
      match_id: str
      team: str | None = None
      player: str | None = None
  ```

- Values are returned in the unit and rounding the user will see (54.3 for
  54.3 %, not 0.543). The assistant checks in code that every number in an
  answer appears in the tool results of that answer, so a provider that returns
  a different representation makes correct answers fail that check.
- When there is no data, the output has `found = False` and a short reason. It
  is not an exception and it is not a list of zeros (FR-26, UC-11).
- Text fields are data. Nothing in a tool result is treated as an instruction
  (NFR-03).
- A user only gets data of matches their team may see (NFR-02). `check_access`
  is called before any model call.

Switching from the fake provider to the real one is one configuration value,
for example `METRICS_PROVIDER=tacticlens_backend.assistant_tools:BackendMetricsProvider`.

Stand-in: `FakeMetricsProvider` with fixed sample data in a fixture file.

Not covered in v0.1: metrics per period of a match (the requirements show an
example of this in SC-07) and conversation history (FR-27).

Open questions for Zeynep and Asaf:

1. Will the real provider be called in-process (Python import) or over HTTP?
2. Exact metric names, units and rounding as shown in the UI.
3. Format of match, team and player IDs.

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
is no answer (NFR-11).

Open question for Zeynep: does report generation run inside the same process
(import of this package) or does it need an HTTP endpoint on the gateway?

## 5. Assistant HTTP API (offered to: Mert)

Draft; the final shape is fixed when the assistant is implemented (section B).

```http
POST /assistant/ask
Authorization: Bearer <token>
Content-Type: application/json

{"team_id": "t-01", "match_id": "m-001", "question": "How did our pressing change?"}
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

- `status` is `answered`, `no_data` (the data does not exist) or `refused`
  (the question is outside match analysis). All three are HTTP 200 (FR-26).
- `used_stats` gives name, value and match for every statistic in the answer
  (FR-25).
- `fallback_used` is true when the local model wrote the answer; the UI should
  mark such answers (UC-11).

Errors use one envelope:

```json
{"error": {"code": "quota_exceeded", "message": "…"}}
```

| HTTP | `code` | When |
|---|---|---|
| 401 | `invalid_credentials` | Missing or invalid token |
| 402 | `quota_exceeded` | The team's monthly quota is used up |
| 403 | `forbidden` | Not a member of the team, or administrator without a team |
| 404 | `not_found` | The match does not exist or belongs to another team |
| 413 | `input_too_large` | Question longer than the limit |
| 502 | `ungrounded_answer` | The answer contained a number without a source, twice |
| 503 | `all_models_failed` | Primary and local model both failed |

Streaming over Server-Sent Events is prepared but switched off. If it is
enabled, the event names will be added here first.

Open questions for Mert:

1. Does the chat page know the `match_id`, or should a question be possible
   without one?
2. How should `no_data`, `refused` and fallback answers look in the UI?

## 6. Tests and CI (shared with: Mehmet)

The project plan gives the test plan, the API and assistant tests with a mocked
LLM, and the CI pipeline to Mehmet (WBS-11). The owner of this repository asked
for the AI layer's own tests and workflows to live here, so the overlap is
handled like this:

- The AI layer's workflow files are prefixed `ai-` (`ai-ci.yml`,
  `ai-eval-pr.yml`, `ai-eval-nightly.yml`). They do not change or replace any
  workflow Mehmet owns.
- Lint, tests and the image build run without any secret. Only the evaluation
  workflows need the `ANTHROPIC_API_KEY` repository secret, and they skip
  themselves when it is absent.
- `tests/scenarios.toml` lists the scenarios and `docs/test-results.md` is
  generated from real test runs. Both can be used as input for the team's
  Software Test Report.

Open question for Mehmet: should these scenarios be merged into the team test
plan, and under which IDs?

## 7. AI-usage reporting (offered to: Zeynep)

`docs/ai-usage.md` records which work in this repository was done by an AI
agent, how it was reviewed and which AI-introduced errors were found. It is the
AI layer's input for the team's AI-usage report.

Open question for Zeynep: which columns does the team report need?

## 8. Demo data and containers (shared with: the whole team)

- The fake metrics provider reads a fixture file with sample matches. The
  project plan lists loading demo data under WBS-12.3 (FR-49). Open question:
  should the fixture contain the same matches as the team's demo data?
- This repository's `docker-compose.yml` will start only the AI layer and the
  tools it needs (the service, Ollama, Prometheus, Grafana). The requirement to
  start backend, frontend, database and job queue with one command (FR-46,
  WBS-12.1) needs the other services. Open question: where does the team's
  compose file live, and how is the AI layer added to it?
