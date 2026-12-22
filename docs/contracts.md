# Contracts between the AI platform layer and the rest of TacticLens

**Status: proposal v0.5 (2026-12-23). Nothing in this document is agreed yet.**
Each section names the teammate who owns the other side; a contract counts as
agreed only after that person confirms it. Points that are the choice of this
proposal, and not a requirement, are marked *(proposal)*.

**Implementation status (section A, gateway):** the interfaces of sections 1, 2
and 4 exist in `src/tacticlens_ai/` (`auth`, `usage`, `gateway`), with the
stand-ins named there, and are covered by unit tests that run without a network
and without an API key. No call to a real model has been made yet. Sections 3
and 5 (assistant) and everything about evaluation, monitoring and deployment are
still plans; see the status table in `README.md`. Version 0.5 records what an
independent review of section A changed; the rows it changed are marked.

This repository contains only the AI platform layer (LLM gateway, analyst
assistant, evaluation, observability). Authentication, the database schema, the
metrics engine and the frontend belong to other team members. This document
states what the AI layer needs from them and what it offers them. The AI layer
does not implement the other side; where it needs something to run on its own,
it will ship a clearly named stand-in.

References: `FR-`, `NFR-`, `UC-`, `UT-` and `SC-` numbers come from
*Requirements Specification v1.0 (2026-11-24)*; `WBS-`, `D-` and `R-` numbers come from
*Project Plan v1.0 (2026-11-03)*; "Charter" is the project charter.
*Requirements Analysis v2.0* and the *Software Design Report* were not available
when this was written, so the numbers must be re-checked against them.

| # | Contract | Other side | Planned stand-in |
|---|---|---|---|
| 1 | Authentication | Zeynep (WBS-1.2, WBS-1.3) | Static development tokens |
| 2 | Usage records and quotas | Zeynep (WBS-1.1, WBS-10.1) | SQLite store |
| 3 | Metrics provider (assistant tools) | Zeynep (WBS-6.1), on top of Asaf's metrics and xG (WBS-3.1, 3.2, 4.2), served through the metrics API (WBS-3.3, Zeynep) | Fake provider with fixed sample data |
| 4 | Gateway for other LLM features | Zeynep (WBS-7.1) | None needed |
| 5 | Assistant HTTP API | Mert (WBS-6.3) | None needed |
| 6 | Tests and CI | Mehmet (WBS-11.1, 11.3, 11.4) | None needed |
| 7 | AI-contribution report | Zeynep leads (D-13, WBS-13.5) | None needed |
| 8 | Containers, monitoring, deployment and demo data | Open, see section 8 | Sample fixture file |

Code in this document is a sketch of the intended interface. The authoritative
definitions will live in `src/tacticlens_ai/` and this file is updated in the
same change whenever they move. Sections A to D named below are the work
sections of this repository (A gateway, B assistant, C evaluation,
D observability and deployment).

## 1. Authentication (needed from: Zeynep)

The Charter and the Project Plan fix the mechanism: JWT-based authentication
with the OAuth2 password flow, and tokens that expire (Charter, technology list;
D-01; WBS-1.2). The AI layer never checks passwords or issues tokens. For every
request it turns the bearer token into an identity:

```python
class Membership(BaseModel):  # frozen
    team_id: str  # not empty
    role: str  # not empty; role names are defined by the backend


class AuthContext(BaseModel):  # frozen
    user_id: str  # not empty
    memberships: tuple[Membership, ...] = ()
    is_admin: bool = False


class AuthProvider(Protocol):
    async def authenticate(self, token: str) -> AuthContext:
        """Raise InvalidCredentials for a missing, malformed, expired or unknown token."""
```

An identity cannot be changed after it was built (the memberships are a tuple),
so that code handling one request cannot alter what a later request sees.

How the AI layer uses it:

- No token or `InvalidCredentials`: the request ends with HTTP 401 and no model
  is called. One known exception concerns the status code only, see "Known
  limit" in section 5.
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

Stand-in (implemented): `StaticTokenAuthProvider`, built by
`build_auth_provider(settings)`. It reads a table of development tokens from
the `DEV_AUTH_TOKENS` setting in `.env`, one JSON object of the form
`{"<token>": {"user_id": "...", "teams": {"<team id>": "<role>"},
"is_admin": false}}`. Without that setting no token is accepted. A table that
cannot work is refused when the service starts, with a message that names the
problem and never the content: text that is not JSON, the same token twice, an
empty user or team ID, or a token that an HTTP header cannot carry (empty, with
a space, or with a character outside printable ASCII). The HTTP dependency
`require_auth` answers a missing, malformed or unknown token with HTTP 401
before the route runs. The team and role checks (HTTP 403) come with the
assistant endpoint in section B, which is also where the provider is attached
to the application.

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
    async def total_month_spend(self, month: str) -> int: ...  # all teams, micro-USD
    async def get_quota(self, team_id: str) -> int | None: ...  # micro-USD per month
    async def set_quota(self, team_id: str, limit_micro_usd: int, updated_by: str) -> None: ...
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
```

The authoritative definition is `src/tacticlens_ai/usage/base.py`.

- `month` is a calendar month written as `"YYYY-MM"`. FR-37 says "calendar
  month" and names no time zone; this proposal uses UTC *(proposal)*.
- `get_quota` returns `None` when the team has no quota row. The gateway then
  uses its configured default quota. A missing row never means "unlimited".
- `set_quota` accepts a whole number of micro-USD from 0 to 2^63 - 1. It
  refuses everything else with `ValueError` (a negative amount, a fraction,
  infinity, `True`) and keeps the old limit (UC-14 E1). `updated_by` is the user
  ID of the administrator who made the change.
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
In both cases at most the one request overshoots. The SQLite stand-in does this in
one `BEGIN IMMEDIATE` transaction with a third table, `reservation`
(`reservation_id`, `team_id`, `month`, `amount_micro_usd`, `expires_at`); a
PostgreSQL implementation needs the same guarantee, for example with a row lock
on the team's quota row.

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
| `status` | `ok`, `timeout`, `interrupted`, `provider_error` or `rejected` | Outcome, see below |
| `error_kind` | text, nullable | Finer reason for a status other than `ok`, see below |
| `created_at` | timestamp, UTC | Start of the attempt |

Proposed quota table: `team_id` (primary key), `monthly_limit_micro_usd`,
`updated_at`, `updated_by`.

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
way. A store whose calls can be interrupted (a database on the network) must
make `record` and `release` safe to finish after the caller has gone away; the
gateway shields both calls from a cancellation.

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
- **Known limit, open decision of the owner.** The hold is an estimate and not
  the largest amount a request can cost, so the quota is a soft limit when
  requests arrive at the same time: every request that is admitted in the same
  moment can cost more than it holds. With the shipped configuration an
  assistant request on the primary model holds 0.064 USD, while the limits allow
  up to 0.122 USD per model call and 0.366 USD for three calls. The independent
  review measured, with mocked models, 78 requests admitted at once on a fresh
  quota of 5 USD and a worst case of about 28 USD spent; for the system-wide
  cap of 95 USD the worst case was about 114 USD. Holding the largest possible
  amount instead would refuse the second request of the FR-37 acceptance test
  far too early. What can limit it: higher estimates or lower output limits in
  the configuration, a limit on requests per team at the same time (backend),
  and a spend limit in the provider's console as the last line.
- What bounds the damage of a wrong estimate: the output limit of a call
  (`max_output_tokens`), the input limit (`max_input_chars`) and the limit of
  three model calls per question in the assistant. The gateway does not limit
  the number of model calls under one admission; the assistant has to
  (section B).
- UC-14 step 5: the limit is read inside the same step that admits the request,
  so a changed quota applies from the next request of that team on.
- A request to the local model is estimated at zero and is always admitted. A
  request to a paid model is refused when the quota is used up, although the
  local model could have answered it: FR-37 says "refuse further AI requests".

A refused request calls no model and returns an error whose message says that
the monthly AI cost quota of the team is used up and who can change it (FR-37,
UC-11 E1).

What the backend gets:

- The administrator's "set quota" action (FR-41, UC-14) calls `set_quota`.
- UC-14 step 2 shows tokens, requests and cost per team and per period.
  `month_spend` returns only the cost of one month; tokens, request counts and
  other periods are read from the usage table.

Stand-in (implemented): `SqliteUsageStore`, to be used until the team's
PostgreSQL schema exists. Its calls are short local transactions and run
directly on the event loop; that is acceptable for one development process and
is not how the PostgreSQL implementation should work.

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
5. Is UTC the right boundary for the "calendar month" of FR-37, or should the
   month follow the local time of the teams?
6. The default quota is a configuration value of the gateway. How does the
   admin view (UC-14) learn the limit of a team that has no quota row: from the
   AI layer, or is a quota row written for every team when it is created?
7. The quota check needs a third table for the amounts that requests in flight
   hold (`reservation`, see above). Is that acceptable in the team's schema, or
   does the backend prefer another mechanism with the same guarantee?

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
| `team_metrics` | Possession, passing accuracy, PPDA and field tilt of one team in one match |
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
  result. This will be enforced in code and will not depend on the prompt.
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
  0.543). The assistant will check in code that every number in an answer
  appears in the tool results of that answer, so a provider that returns a
  different representation makes correct answers fail that check. The exact
  comparison rule (for example whether 54.3 and 54.30 are the same number) is
  defined with the assistant in section B and added here in the same change.
- The model does not calculate. A difference between two teams is returned by
  `compare_teams` as its own statistic: the ID is `<metric>_diff`, the value is
  the first team minus the second team, and the display name spells out the
  direction (for example "PPDA difference (Team A minus Team B)"). "First" and
  "second" mean the order of the two teams in the tool input *(proposal; the
  field names are fixed in section B)*.
- When there is no data, the output has `found = False` and a short `reason`.
  It is not an exception and it is not a list of zeros (FR-26, UC-11 A2).
- Text fields are data. Nothing in a tool result is treated as an instruction
  (NFR-03).

Switching from the fake provider to the real one is one configuration value,
for example `METRICS_PROVIDER=tacticlens_backend.assistant_tools:BackendMetricsProvider`.

Planned stand-in: `FakeMetricsProvider` with fixed sample data in a fixture
file.

Not covered by the four tools that the owner of this repository listed. Both
points are open decisions of the owner:

- Metrics per period of a match. In scenario SC-07 the coach asks about "the
  second half", and the assistant answers with values "after minute 60" from a
  tool for "shots by period". The four tools have no period parameter. Intended
  behaviour: the assistant says that it has no data per period (`no_data`).
  How it recognises such a question is defined in section B; this contract
  does not solve it. The risk to test for: a whole-match number given as the
  answer to a question about one half would pass the number check.
- Progressive passes. FR-10 lists them among the metrics and UC-06 step 3 shows
  them, but the owner's tool list does not contain them.

Open questions for Zeynep and Asaf:

1. Will the real provider be called in-process (Python import) or over HTTP? If
   over HTTP: how is the user's identity passed on, by forwarding the user's
   token or with a service credential plus the user ID?
2. The notes below FR-10 to FR-13 define the metrics. Still open: the rounding
   and the unit as the UI shows them (54.3 % or 54 %), because the number check
   compares against exactly that representation.
3. Format of match, team and player IDs. Are `Stat.team` and `Stat.player` IDs
   or display names?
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
| Provider does not accept the account (401, 402, 403; or no API key configured) | No | Yes, and an error-level log record with `alert = "provider_auth_failed"`; the alert metric follows in section D |
| Provider does not know the model (404): a wrong or retired model ID, or a local model that was never pulled *(changed on 2026-12-23, see below)* | No | Yes, and an error-level log record with `alert = "provider_model_missing"` |
| The requested model's provider rejects the request (400, 422, another 4xx) | No | No: `ProviderRejected` |
| The local model rejects a request it got as a fallback *(changed on 2026-12-23)* | No | It is one more failed model: `AllModelsFailed` |
| A streamed answer breaks after its first piece of text | No | No: the stream ends with an `error` event |
| The caller goes away (cancelled request, closed stream) | No | No; the attempt is recorded as `interrupted` |

Two rows differ from the table the owner decided on 2026-12-22 and need the
owner's confirmation. That table listed HTTP 404 with 400 and 422. The review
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
4. FR-38 asks that every LLM call is traced with its prompt version. For the
   report prompts: can the caller pass a prompt name and version with the
   request, so that the gateway can put them on the trace?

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
- A question about a part of a match (for example "in the second half") is
  meant to get `no_data`, because the tools return whole-match data only. See
  "Not covered" in section 3; this is not solved yet.

Errors use one envelope:

```json
{"error": {"code": "quota_exceeded", "message": "…"}}
```

| HTTP | `code` | When |
|---|---|---|
| 401 | `invalid_credentials` | Missing or invalid token; the response has `WWW-Authenticate: Bearer` |
| 402 | `quota_exceeded` | The team's monthly quota is used up *(status code is a proposal)* |
| 403 | `forbidden` | Not a member of the team; role may not use the assistant; or the match is not in the team's library |
| 413 | `input_too_large` | Question longer than the limit |
| 422 | `invalid_request` | Body is not valid JSON, or a field is missing or has the wrong type |
| 500 | `internal_error` | Unexpected failure; the message carries no internal details |
| 502 | `provider_rejected` | The model provider rejected the request itself |
| 502 | `ungrounded_answer` | The answer contained a number without a source, twice |
| 503 | `all_models_failed` | No model produced an answer: the requested model failed, and the local model failed too or rejected the request |

- A match of another team gets 403, as in UC-06 E2. A match that does not exist
  gets the same 403, so that the API does not reveal which match IDs exist.
  The requirements never use 404.
- One more case gets a row here when section B defines it *(proposal)*: the
  metrics provider fails (an exception, not `found = False`). Until then a
  client should treat any other 5xx as "no answer".
- An unknown path is HTTP 404 with the code `not_found`. That is about paths
  only; a match is never answered with 404.
- Known limit, to be closed with the endpoint in section B: the web framework
  reads and parses the request body before the token is checked. A request
  without a valid token whose body is not valid JSON is therefore answered with
  422 `invalid_request` (or 400 `http_error` for a body the parser gives up on)
  and not with 401. The route does not run and no model is called. The body
  size is not limited yet either; section B adds a limit and a test for both.
- The rows for 401, 402, 413, 422, 500, 502 `provider_rejected` and 503 are
  implemented as error handlers and tested (section A). The endpoint itself
  and the rows for 403 and `ungrounded_answer` come with section B.

Streaming over Server-Sent Events is planned as an option that is switched off
by default. If it is enabled, the event names will be added here first.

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

- The AI layer's workflow files will be prefixed `ai-` (`ai-ci.yml`,
  `ai-eval-pr.yml`, `ai-eval-nightly.yml`). They will not change or replace any
  workflow Mehmet owns.
- Lint, tests and the image build will run without any secret.
- The evaluation workflows need the `ANTHROPIC_API_KEY` repository secret.
  FR-39 asks for the evaluation on every pull request, and UC-17 E1 says that a
  merge is never allowed without a result. Proposal: when the secret is
  missing, the evaluation job fails and says why; the only exception is a pull
  request from a fork, which cannot read secrets and is reported as "not run".
  Such a pull request cannot be merged on that result, because UC-17 E1 allows
  no merge without a result: a maintainer first has to run the evaluation for
  it from a branch inside the repository. Every evaluation run has a cost
  limit.
- `tests/scenarios.toml` lists the scenarios and `docs/test-results.md` is
  generated from a real test run. Both can be used as input for the team's
  Software Test Report.
- Tests of the backend tool functions (WBS-6.1) and the assistant tests
  (WBS-11.3) need the field lists of the tool schemas. Those arrive with
  section B (see section 3).
- Risk R-10 of the Project Plan asks that every AI-generated change is reviewed
  in a pull request and names Mehmet as the review gate; in UC-17 step 5 a team
  member reviews the pull request. Almost all code in this repository is written by an AI agent (see
  `docs/ai-usage.md`), and so far no teammate has reviewed any of it.

Open questions for Mehmet:

1. Should these scenarios be merged into the team test plan, and under which
   IDs?
2. FR-43 blocks a merge below 80 % coverage. Is the coverage measured per
   repository or package, and does the AI layer have to meet 80 % on its own?
3. Is `ai-eval-pr.yml` a required check for merging?
4. How do the assistant tests (WBS-11.3) and the end-to-end tests (WBS-11.5)
   get assistant answers in CI without an API key: from a mocked model inside
   the AI layer, or from the local model?
5. How do the changes of this repository reach the review that R-10 asks for:
   as pull requests in this repository that a teammate reviews, or only after
   the code has moved into the team repository?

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
demo data loaded). The owner of this repository asked for this repository to
contain only the AI layer and not to be deployed to a cloud. These do not fit
together yet, and this document does not resolve it:

- This repository's `docker-compose.yml` will start only the AI layer and the
  tools it needs (the service, Ollama, Prometheus, Grafana).
- FR-46 asks that backend, frontend, database and job queue start with a single
  command. That needs a compose file for the whole system. Open: who writes it,
  in which repository, and how the AI layer is added to it.
- FR-49 and NFR-12 ask for pre-loaded demo data. The fake metrics provider
  will read a fixture file with sample matches. Open: who loads the demo data
  of the whole system, and should the fixture contain the same matches?
- WBS-12.3 asks for application dashboards and LLM dashboards. This repository
  will ship metrics and a Grafana dashboard for the AI layer only (section D).
  Open: who builds the application dashboards.
- WBS-12.2 asks for a cloud deployment and a CD pipeline. This repository will
  describe the deployment steps in `docs/deploy.md` and deploy nothing (section
  D). Open: who deploys the whole system, and where.
