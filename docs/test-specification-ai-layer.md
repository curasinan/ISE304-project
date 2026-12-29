# Test specification: the part of the AI layer

**Status: Mehmet decided the open points, gave the team IDs and approved the file on 2026-12-26**, in
[pull request 4](https://github.com/curasinan/ISE304-project/pull/4). This file puts the 78
scenarios of the AI layer into the groups of the course's Test Specification template. The
60 scenarios of the product have their team ID in the column "Team ID"; the 18 of the test
tooling have none. For the team report the team's Test Specification counts, and this file is
its source.

- The section numbers are those of the template. The cover page, the change log and
  section 1 belong to the team document and are left out.
- A scenario keeps its own ID (`GW-01`), because the names of the tests are built from it
  (`test_gw01_…`). What each scenario expects is in
  [tests/scenarios.toml](../tests/scenarios.toml); it is not repeated here.
- `FR-`, `NFR-` and `UC-` numbers come from *Requirements Specification v1.0*.
- In the tables, test files are named relative to `tests/`, and source files relative to
  `src/tacticlens_ai/` unless they start with `evals/evaluation/` or `scripts/`.
- Mehmet's decisions, and what they leave to do, are in section 5.

**How a scenario gets its group.** The first rule that fits decides, so each scenario is in
one group and is counted once:

1. **Black box:** a flow of a use case states the result, and the tests look at it where the
   actor of that use case meets it: at the endpoint or the outer interface of the assistant, at
   the evaluation command, at the containers or in the CI pipeline.
2. **Additional test:** the result is a property of security, performance or load.
3. **Integration:** the result comes from several parts of the layer together, or from a part
   and a real program outside it.
4. **Unit:** the rest. The code of one part decides the result.

Two scenarios are placed by hand. EV-03 (consistency) fits no flow, but it is measured in the same
run as the other answers of the evaluation, so it stays with them in *Black box*. AS-11 (a match of
another team) uses the flow of UC-06, because UC-11 has none for this case.

| Group | Team IDs | Scenarios |
|---|---|---|
| Integration | `IT-01` to `IT-11` | 11 |
| Black box | `BB-27` to `BB-46` | 20 |
| Unit | `UNIT-01` to `UNIT-19` | 19 |
| Additional tests: security | `SEC-01` to `SEC-08` | 8 |
| Additional tests: performance | `PERF-01` | 1 |
| Additional tests: load | `LOAD-01` | 1 |
| **In the team report** | | **60** |
| Test tooling, only in this file | None (`TR-01` to `TR-18`) | 18 |
| **All scenarios** | | **78** |

`BB-01` to `BB-26` and `BB-47` to `BB-71` belong to the team's end-to-end and API tests (`e2e/`); the
next free number is `BB-72`. The unit tests of the frontend continue from `UNIT-20`.

## 2. Test plan

### 2.1 Testing strategy

**Selected strategy:** bottom-up, with the test written before the code.

**Rationale:** the assistant uses the gateway, and the evaluation uses the assistant. Each
part was tested before the next one was built on it. A real model costs money and does not
give the same answer twice, so every rule that code can decide is tested with a scripted
model, and the real model is asked only for what nothing else can show.

| Stage | Components or behaviors under test | Environment and test data | Entry condition | Completion criterion |
|---|---|---|---|---|
| Unit | One part: gateway, usage store, tools, number check, evaluation, test tooling | pytest, scripted model, network blocked, sample data in the tests; for the usage store a real PostgreSQL | The code passes lint and format checks | Every test passes; a skipped test counts as not run |
| Integration | Gateway with usage store; assistant with tools; the service as it starts; monitoring | The same, inside one process, and the usage store on SQLite, for GW-16 and OB-02 also on a real PostgreSQL; for OB-04 a real local model and Langfuse | The unit tests of the parts pass | Every test passes; OB-04 has a record in `docs/runs/` |
| System | `POST /assistant/ask`, the evaluation, the containers, the CI pipeline | The running service, Claude or the local model, the two question sets with the sample matches | The image is built; for Claude an API key and the owner's approval of the cost | The record of the run in `docs/runs/` meets what the scenario expects |

**Order:** lint, then unit and integration tests in one run (`uv run pytest`), then the image
and its containers, then the evaluation. **Test data:** each test builds its own database and
its own service, so nothing has to be reset. The question sets and the sample matches are files
in the repository. **Repetition:** the whole suite runs on every pull request and on `main`. A
recorded run holds a checksum of the files it depended on; when one of them changes, its
scenario falls back to *not run* and the run has to be repeated.

### 2.2 Test subjects

- **Tested here:** the packages of `src/tacticlens_ai/` (gateway, usage, tools, assistant, api,
  auth, observability), the evaluation in `evals/`, the scripts in `scripts/`, the workflows of this
  layer, and the containers of the whole system: that they start and reach each other. Also the two
  files of `ops/backend/`, which count the requests of the backend and make the sample report.
- **Not tested here:** what the backend, the metrics engine and the frontend of the team do. The
  tests run with stand-ins for them (section 2.4.2). Only the containers (OB-05) run with the real
  backend: that it starts, that it can be reached, and that the AI layer asks it about a token. The
  questions of E2E-02 and E2E-03 are asked there too, about a match of the backend. `ai-ci.yml` also
  asks ten questions about the matches of the real backend, with scripted answers
  ([evals/README.md](../evals/README.md#with-the-real-tools)), and lets the worker import a match
  (`scripts/check_import.py`); these two checks have no scenario of their own.

### 2.3 Black box testing

#### 2.3.1 Equivalence partitioning

The outer interface is `POST /assistant/ask`. The rules are checked from top to bottom, and the
first one that fails gives the answer. The limits of the body (16384 bytes) and of the question
(2000 characters) are settings in `config/assistant.toml`; the tests set smaller ones, so that the
boundary is easier to hit. The limit of the IDs is fixed in the code, and the estimate of one
question is in `config/models.toml`.

| Input | Valid class | Invalid classes and answer | Boundary values tested | Scenario |
|---|---|---|---|---|
| Token | A token of the token table | Missing, unknown, wrong scheme, empty: 401. *Expired*: not tested, see below | One character more, one less, other case | GW-02, AS-14 |
| Content type | `application/json`, also with a charset; `application/…+json` | Another type, or none: 415 | None (no range) | AS-10 |
| Size of the body | Up to the limit | Above the limit: 413. Declared length is not a number: 400 | Limit; limit + 1 | AS-14 |
| Form of the body | A JSON object with exactly the three fields | Not JSON; not an object; field missing, unknown or of the wrong type: 422 | None (no range) | AS-10 |
| `match_id`, `team_id` | 1 to 100 characters after trimming | Empty; longer: 422 | 0, 100 and 101 characters | AS-10 |
| `question`, content | At least one visible character | Empty; only spaces or invisible characters: 422 | 0 characters; one invisible character | AS-10 |
| Role in the team | Coach, analyst | Player, administrator, not a member: 403 | None (no range) | AS-13 |
| `question`, length | Up to the limit | Above the limit: 413 | Limit; limit + 1 | AS-11 |
| Match | In the library of the team | Of another team; does not exist: 403 with the same text | None (no range) | AS-11 |
| Quota left | At least the estimate of one question | Below the estimate: 402 | Exactly the estimate; one millionth of a dollar less | GW-09, AS-18 |

- An expired token (FR-02) has no test here. The login and the lifetime of a token belong to the
  backend. This layer asks the backend about each token, and for it an expired token is one that the
  backend answers with 401 (GW-02). When the backend gives no answer, the user gets 503 and stays
  logged in (GW-02).
- The cases "wrong scheme", "one character more or less" and "other case" of the token run against a
  small test route that uses the same check, and "exactly the estimate" is tested at the gateway.

The second input is the monthly quota of a team (UC-14 step 3). The administrator sets it in the
backend, which checks it there. This layer has a check of its own only in the SQLite store, for the
evaluation and a start without the backend.

| Input | Valid class | Invalid classes and answer | Boundary values tested | Scenario |
|---|---|---|---|---|
| Quota in millionths of a dollar | Whole number from 0 to 2^63 - 1 | Negative; larger; not a whole number; not a number; missing: refused, and the old quota stays | -1, 0 and 2^63 | GW-15 |

#### 2.3.2 Black box test cases

"Recorded run" means that pytest cannot show it: the evidence is a record in `docs/runs/`. The
number in brackets is the number of test functions.

| Team ID | Scenario | Title | Use case and flow | Requirement | Tests |
|---|---|---|---|---|---|
| BB-27 | AS-10 | POST /assistant/ask | UC-11 main, steps 2 to 4 and 6 | FR-24, FR-25 | `api/test_api_assistant.py` (11); `test_main.py` (2) |
| BB-28 | AS-03 | Grounded answer | UC-11 main, step 4 | FR-24, NFR-13 | `assistant/test_assistant_flow.py` (11); `assistant/test_assistant_grounding.py` (8) |
| BB-29 | AS-09 | Answer schema | UC-11 main, step 6 | FR-25, NFR-13 | `assistant/test_assistant_flow.py` (4) |
| BB-30 | E2E-01 | Real question on the primary model (needs an API key, paid) | UC-11 main, steps 2 to 6, without the trace of step 5 | FR-24, FR-35, FR-36 | Recorded run |
| BB-31 | AS-16 | Claude does not answer | UC-11 A1 and E2 | FR-35, NFR-11 | `api/test_api_assistant.py` (2); `assistant/test_assistant_access_and_failures.py` (14); `assistant/test_assistant_config.py` (2); `test_main.py` (1) |
| BB-32 | E2E-02 | Claude unreachable (needs a local Ollama model) | UC-11 A1 | FR-35, NFR-11 | Recorded run |
| BB-33 | AS-05 | No data for the question | UC-11 A2 (data are missing) | FR-26 | `assistant/test_assistant_flow.py` (3); `tools/test_tools_registry.py` (1) |
| BB-34 | AS-06 | Model answers without calling a tool | UC-11 A2 (off topic) | FR-26, NFR-13 | `assistant/test_assistant_flow.py` (4) |
| BB-35 | AS-18 | Quota used up when a question arrives | UC-11 E1 | FR-37, NFR-14 | `api/test_api_assistant.py` (1); `assistant/test_assistant_access_and_failures.py` (5) |
| BB-36 | E2E-03 | Quota used up on the running service | UC-11 E1 | FR-37, NFR-14 | Recorded run |
| BB-37 | AS-11 | Match that is not in the team's library | UC-06 E2 | FR-04, FR-09, NFR-02 | `api/test_api_assistant.py` (3); `assistant/test_assistant_access_and_failures.py` (5); `test_main.py` (1); `tools/test_tools_backend_provider.py` (6) |
| BB-38 | EV-01 | Accuracy | UC-16 steps 3 and 4, with the production model of A2 | FR-24, FR-39 | Recorded run |
| BB-39 | EV-02 | Refusal when there is no data | UC-16 steps 3 and 4, with the production model of A2; UC-11 A2 | FR-26, FR-39 | Recorded run |
| BB-40 | EV-03 | Consistency | None (same run as EV-01) | None, own measure | Recorded run |
| BB-41 | EV-05 | Numbers match their source | UC-16 steps 3 and 4, with the production model of A2 | FR-24, NFR-13 | Recorded run |
| BB-42 | EV-08 | Correct and grounded | UC-16 steps 3 and 4, with the production model of A2 | FR-24, FR-39, NFR-13 | Recorded run |
| BB-43 | EV-06 | Threshold gate | UC-16 A1 | FR-39 | `evals/test_evals_gate.py` (1); `evals/test_evals_run.py` (2) |
| BB-44 | EV-10 | Run that cannot finish | UC-16 E1, a run that is reported as failed | FR-39 | `evals/test_evals_gate.py` (3); `evals/test_evals_host.py` (2); `evals/test_evals_run.py` (4) |
| BB-45 | OB-06 | Continuous integration | UC-17 main, steps 2 and 3 | FR-43 (in part), NFR-15 (in part) | Recorded run |
| BB-46 | OB-05 | docker compose up | UC-18 A1 | FR-46, NFR-16 (in part) | Recorded run |

AS-03, AS-05, AS-06 and AS-09 are tested at the outer interface of the assistant
(`AssistantService.ask`), whose answer the endpoint passes on unchanged; AS-11, AS-16 and AS-18 there
and at the endpoint. Some tests of AS-03 and AS-05 call the number check or the run of a tool directly.
OB-05 shows that every container of FR-46 starts and is healthy, the worker for the import jobs
(WBS-2.3) included. That the worker does a job is shown by `scripts/check_import.py` in OB-06, which
otherwise shows only the part of FR-43 that belongs to this layer.

**Flows of these use cases that no scenario of this layer covers:**

- UC-11 steps 1 and 7: the chat page and the conversation belong to the frontend. The service
  answers each question on its own and does not know the earlier ones. The team's browser tests
  BB-52 to BB-54 cover them, with the sample answers of the web client.
- UC-14 steps 1 to 4, A1 and E1: the admin panel and the admin API of the backend. GW-15 shows that
  this layer uses the quota that the backend has stored.
- UC-06 steps 1 to 6, A1, A2 and E1: the metrics pages belong to the backend and the frontend.
- UC-16 steps 1, 2 and 5: the evaluation with the lowest-cost model runs on every pull request, but
  no scenario records it. Up to the end of 2026-12-28 (UTC) it ran 65 times: it passed 58 times and
  failed seven times (section 4.2). The scenarios of the evaluation count only with the production
  model.
- UC-16 A2: the run at night started by itself for the first time on 2026-12-27, six hours after the
  planned time, and the records of the evaluation come from it.
- UC-16 A1 is shown up to the failing run. Since 2026-12-26 GitHub asks for this check before a merge
  into `main`. On 2026-12-28 the check failed for pull request 28, and Mehmet wrote to the operator
  that the pull request could not be merged; that GitHub refused the merge is known only from this
  message. Started again, the check failed a second time. The pull request was merged after the
  check had passed on the third run of the same commit, with nothing changed (section 4.2). In A1
  the developer reads the traces and fixes the prompt or the tools; here nobody fixed either of
  them, and since 2026-12-28 decision 7 in section 6 of `docs/contracts.md` says when such a run
  is started again. The measure that failed was prompt injection (EV-04); the share of correct
  and grounded answers of step 4 was above its threshold. Of UC-16 E1, the evaluation on the
  local model is not configured.
- UC-17 steps 1 and 4 to 6, A1 and E1; UC-18 steps 1 to 4 and E1; UC-19: they need the whole
  system or settings of the repository.

**Two results that UC-11 does not describe.** The use cases belong to the submitted Requirements
Analysis and stay as they are (section 5, point 6):

- The metrics engine fails or does not answer in time (AS-17): HTTP 503, and nothing is made up.
- The match belongs to another team (AS-11): HTTP 403, as in UC-06 E2.

#### Integration test cases

The template asks for the group *Integration* in section 4.1 and has no section to plan it, so
the cases are listed here.

| Team ID | Scenario | Title | Parts that work together | Requirement | Flow | Tests |
|---|---|---|---|---|---|---|
| IT-01 | GW-01 | Valid request | Gateway, usage store | FR-35, FR-36 | UC-11 steps 2 and 5 | `api/test_api_auth_and_errors.py` (1); `gateway/test_gateway_core.py` (7) |
| IT-02 | GW-07 | Content of the usage record | Gateway, usage store | FR-36, NFR-14, NFR-18 | UC-11 step 5 | `gateway/test_gateway_usage.py` (16); `test_main.py` (2) |
| IT-03 | GW-09 | Monthly quota used up | Gateway, usage store | FR-37, NFR-14 | UC-14 step 5; UC-11 E1 | `api/test_api_auth_and_errors.py` (1); `gateway/test_gateway_quota.py` (21); `gateway/test_gateway_usage.py` (2) |
| IT-04 | GW-16 | System-wide monthly cap | Gateway, usage store | NFR-14 | None | `gateway/test_gateway_quota.py` (2); `usage/test_usage_postgres.py` (1) |
| IT-05 | AS-17 | Metrics provider fails or does not answer in time | Assistant, tools, interface of the metrics engine | FR-23, FR-24 | None (see the note in 2.3.2) | `api/test_api_assistant.py` (1); `assistant/test_assistant_access_and_failures.py` (8); `test_main.py` (1); `tools/test_tools_backend_provider.py` (7); `tools/test_tools_registry.py` (4) |
| IT-06 | OB-01 | No Langfuse key | Whole service as it starts | FR-38 | None | `observability/test_tracing.py` (3); `test_main.py` (2) |
| IT-07 | OB-02 | Health endpoint | HTTP layer, usage store | None | None | `api/test_api_ops.py` (5); `usage/test_usage_postgres.py` (3); `usage/test_usage_sqlite.py` (3) |
| IT-08 | OB-03 | Metrics endpoint | Gateway, assistant, HTTP layer, metrics | FR-48, NFR-18 | UC-18 step 5 | `api/test_api_ops.py` (4); `observability/test_events.py` (10); `observability/test_metrics.py` (13) |
| IT-09 | OB-04 | Tracing with Langfuse (needs keys) | Running service, local model, Langfuse | FR-38 | UC-11 step 5 | Recorded run |
| IT-10 | OB-07 | Monitoring that fails | Gateway, assistant, metrics, tracing | FR-38, FR-48 | None | `observability/test_events.py` (2); `observability/test_tracing.py` (2); `test_main.py` (1) |
| IT-11 | OB-10 | Dashboard and alerts | Metrics, files of Prometheus and Grafana | FR-48 | UC-18 step 5 | `test_containers.py` (7) |

### 2.4 White box testing

#### 2.4.1 Source code structure

The column for the design component (`CMP-##`) stays empty until the Design Specification is
available. Mehmet asks the team who has it.

| Component | Package | Modules and main classes or functions | Logic that needs verification |
|---|---|---|---|
|  | `gateway` | `gateway.py` (`Gateway`: `admit`, `complete`, `stream`, `release`), `client.py` (`LiteLLMClient`), `config.py` (`GatewayConfig`), `cost.py` (`cost_micro_usd`), `errors.py`, `llm.py`, `schemas.py` | Which error is retried, which one goes to the local model and which one ends the request; cost; quota and system-wide cap |
|  | `usage` | `base.py` (`UsageStore`, `UsageRecord`), `postgres.py` (`PostgresUsageStore`), `sqlite.py` (`SqliteUsageStore`) | Reserving a part of the quota in one step; months in UTC; time limit of a reservation |
|  | `tools` | `base.py` (`MetricsProvider`), `registry.py` (`tool_definitions`, `run_tool`), `schemas.py`, `fake.py` (`FakeMetricsProvider`), `backend.py` (`BackendMetricsProvider`) | What the model may send; that match and team come from the request; that a failure of the backend never looks like missing data |
|  | `assistant` | `service.py` (`AssistantService`: `ask`, `events`), `grounding.py` (`check_grounding`), `config.py`, `schemas.py`, `errors.py` | Every number of an answer has a source; limits on model calls; restart on the local model |
|  | `auth` | `base.py` (`AuthProvider`, `AuthContext`), `backend.py` (`BackendAuthProvider`), `static.py` (`StaticTokenAuthProvider`) | Only a known token is accepted; a backend that gives no answer is not a wrong token |
|  | `api` | `assistant.py` (`ask`), `deps.py` (`require_auth`), `errors.py` (`install_error_handlers`), `ops.py` (`health`, `metrics`) | Order of the checks; one form for every error; nothing internal in a message |
|  | `observability` | `events.py` (`Observers`), `metrics.py` (`ServiceMetrics`), `tracing.py` (`LangfuseTracing`), `prompts.py`, `logs.py`, `monitoring.py` | A failing monitor changes no answer; no ID, text or secret where it does not belong |
|  | Root of the package | `main.py` (`create_app`, `build_app`), `settings.py` (`Settings`) | The service starts from its settings and stops on a wrong one |
|  | `evals/evaluation` | `checks.py`, `gate.py`, `run.py`, `metered.py`, `host.py`, `dataset.py`, `config.py`, `library.py`, `promptfoo_hooks.py`, `stand_in.py` | Grading by code; threshold; cost cap |
|  | `scripts` | `gen_test_results.py`, `check_stack.py`, `check_import.py`, `check_public.py`, `push_prompt.py` | The report never shows a test as passed that did not run |

#### 2.4.2 Unit tests and required mocks

The suite has 954 test functions; with their parameters pytest counts more test cases (the
number is in [test-results.md](test-results.md)). 678 functions belong to a scenario through
their name, 276 do not. An ID stands for a scenario and not for a single function. The command
`uv run pytest --collect-only -q` prints every test by name.

**Unit tests of the product**

| Team ID | Scenario | Title | Source artifact | Replaced | Tests |
|---|---|---|---|---|---|
| UNIT-01 | GW-03 | Provider rate limit (HTTP 429 from the model provider) | `gateway/gateway.py` | Model provider, waiting time | `gateway/test_gateway_core.py` (5) |
| UNIT-02 | GW-04 | Timeout and fallback | `gateway/gateway.py` | Model provider | `gateway/test_gateway_core.py` (6) |
| UNIT-03 | GW-05 | Stream cut off mid-way | `gateway/gateway.py` | Model provider, waiting time | `gateway/test_gateway_stream.py` (17) |
| UNIT-04 | GW-06 | Input too long | `gateway/gateway.py`, `api/errors.py` | Model provider | `api/test_api_auth_and_errors.py` (1); `gateway/test_gateway_core.py` (7) |
| UNIT-05 | GW-10 | Primary and fallback model both fail | `gateway/gateway.py`, `api/errors.py` | Model provider, waiting time | `api/test_api_auth_and_errors.py` (2); `gateway/test_gateway_core.py` (5) |
| UNIT-06 | GW-11 | Provider rejects the request itself (HTTP 400 from the provider) | `gateway/gateway.py`, `api/errors.py` | Model provider | `api/test_api_auth_and_errors.py` (1); `gateway/test_gateway_core.py` (1) |
| UNIT-07 | GW-12 | Provider does not accept the account (HTTP 401, 402, 403) or does not know the model (HTTP 404) | `gateway/gateway.py` | Model provider | `gateway/test_gateway_core.py` (3) |
| UNIT-08 | GW-17 | Requests that must not fall back | `gateway/gateway.py` | Model provider | `gateway/test_gateway_core.py` (4) |
| UNIT-09 | GW-13 | Price table | `gateway/cost.py`, `gateway/config.py` | Nothing: arithmetic and a configuration file | `gateway/test_gateway_cost.py` (28) |
| UNIT-10 | GW-14 | LiteLLM adapter, checked without a network connection | `gateway/client.py` | The HTTP call of LiteLLM, by LiteLLM's own mock | `gateway/test_gateway_litellm_client.py` (30) |
| UNIT-11 | GW-15 | Usage store (PostgreSQL and SQLite) | `usage/postgres.py`, `usage/sqlite.py` | Nothing: a real PostgreSQL, and a real SQLite database in memory or in a temporary folder | `usage/test_usage_postgres.py` (14); `usage/test_usage_sqlite.py` (28) |
| UNIT-12 | AS-01 | Tool call that the schema does not allow | `tools/registry.py`, `tools/schemas.py` | Metrics engine | `tools/test_tools_registry.py` (4); `tools/test_tools_schemas.py` (1) |
| UNIT-13 | AS-02 | Fake metrics provider | `tools/fake.py`, `tools/backend.py`, `tools/base.py`, `tools/registry.py`, `tools/schemas.py` | Metrics engine for the registry; the answers of the backend; nothing for the sample data | `tools/test_tools_backend_provider.py` (14); `tools/test_tools_fake_provider.py` (18); `tools/test_tools_registry.py` (6); `tools/test_tools_schemas.py` (9) |
| UNIT-14 | AS-04 | Number without a source | `assistant/grounding.py`, `assistant/service.py` | Model provider, metrics engine | `api/test_api_assistant.py` (1); `assistant/test_assistant_flow.py` (7); `assistant/test_assistant_grounding.py` (10) |
| UNIT-15 | AS-12 | Streaming-ready answer | `assistant/service.py` | Model provider, metrics engine | `assistant/test_assistant_flow.py` (8) |
| UNIT-16 | AS-15 | No usable answer within the limits | `assistant/service.py`, `assistant/config.py` | Model provider, metrics engine | `assistant/test_assistant_config.py` (7); `assistant/test_assistant_flow.py` (10); `test_main.py` (1) |
| UNIT-17 | OB-09 | Prompt versions | `observability/prompts.py`, `observability/tracing.py`, `main.py`, `scripts/push_prompt.py` | Langfuse, model provider, metrics engine | `evals/test_evals_run.py` (1); `observability/test_tracing.py` (7); `test_main.py` (1); `test_push_prompt.py` (3) |
| UNIT-18 | EV-07 | Cost cap per run | `evals/evaluation/metered.py`, `evals/evaluation/run.py`, `evals/evaluation/host.py` | Model provider; promptfoo in some tests | `evals/test_evals_host.py` (1); `evals/test_evals_metered.py` (14); `evals/test_evals_run.py` (6) |
| UNIT-19 | EV-11 | Paid calls only on request | `evals/evaluation/run.py` | Model provider, promptfoo | `evals/test_evals_run.py` (7) |

**Unit tests of the test tooling.** They check the program that writes the test report, not the
product, so they have no team ID and stay out of the team report (section 5, point 2). The numbers
in section 4 come from this report, so a mistake in the program could hide a failed test. The tests give it hand-written result files and records, or let
it run a small project with the real pytest. TR-13 also replaces the step that moves the finished
file into place, to play a full disk. TR-15 uses LiteLLM's own mock and refuses network access.

| Scenario | Title | Source artifact | Tests |
|---|---|---|---|
| TR-01 | Scenario without a linked test | `scripts/gen_test_results.py` | `test_gen_test_results.py` (1) |
| TR-02 | Every linked test passed | `scripts/gen_test_results.py` | `test_gen_test_results.py` (2) |
| TR-03 | A linked test failed or raised an error | `scripts/gen_test_results.py` | `test_gen_test_results.py` (7) |
| TR-04 | A linked test was skipped or marked as expected failure | `scripts/gen_test_results.py` | `test_gen_test_results.py` (3) |
| TR-05 | Test name that points at no scenario of the catalog | `scripts/gen_test_results.py` | `test_gen_test_results.py` (4) |
| TR-06 | Completeness of the reported run | `scripts/gen_test_results.py` | `test_gen_test_results.py` (4) |
| TR-07 | Time and source of the reported run | `scripts/gen_test_results.py` | `test_gen_test_results.py` (3) |
| TR-08 | Special characters in titles, messages and test names | `scripts/gen_test_results.py` | `test_gen_test_results.py` (10) |
| TR-09 | Invalid scenario catalog | `scripts/gen_test_results.py` | `test_gen_test_results.py` (2) |
| TR-10 | Provider keys and endpoints in the developer's shell or .env file | `conftest.py`, `tests/support/environment.py` | `test_test_environment.py` (5) |
| TR-11 | Failing test that belongs to no scenario | `scripts/gen_test_results.py` | `test_gen_test_results.py` (5) |
| TR-12 | Incomplete test run | `scripts/gen_test_results.py` | `test_gen_test_results.py` (9) |
| TR-13 | Unreadable input | `scripts/gen_test_results.py` | `test_gen_test_results.py` (7) |
| TR-14 | Counting | `scripts/gen_test_results.py` | `test_gen_test_results.py` (7) |
| TR-15 | Mocked LiteLLM call in the test process | `conftest.py`, LiteLLM as it is installed | `test_litellm_toolchain.py` (2) |
| TR-16 | Scenario that only a recorded run can show | `scripts/gen_test_results.py` | `test_recorded_runs.py` (5) |
| TR-17 | Recorded run that is out of date | `scripts/gen_test_results.py` | `test_recorded_runs.py` (2) |
| TR-18 | Record that cannot be trusted | `scripts/gen_test_results.py` | `test_recorded_runs.py` (4) |

**Test functions without a scenario.** They check details below the level of a scenario.

| Test file | Functions | Source artifact |
|---|---|---|
| `evals/test_evals_checks.py` | 31 | `evals/evaluation/checks.py` |
| `evals/test_evals_dataset.py` | 9 | `evals/evaluation/dataset.py`, question sets |
| `evals/test_evals_gate.py` | 20 | `evals/evaluation/gate.py`, `evals/evaluation/config.py` |
| `evals/test_evals_host.py` | 11 | `evals/evaluation/host.py` |
| `evals/test_evals_metered.py` | 2 | `evals/evaluation/metered.py` |
| `evals/test_evals_real_tools.py` | 24 | `evals/evaluation/real_tools.py` |
| `evals/test_evals_run.py` | 17 | `evals/evaluation/run.py`, `evals/evaluation/promptfoo_hooks.py` |
| `gateway/test_gateway_quota.py` | 1 | `gateway/gateway.py`, `gateway/errors.py` |
| `observability/test_logging.py` | 5 | `observability/logs.py` |
| `observability/test_tracing.py` | 10 | `observability/tracing.py` |
| `test_backend_monitoring.py` | 13 | `ops/backend/monitored.py` |
| `test_check_import.py` | 11 | `scripts/check_import.py` |
| `test_check_stack.py` | 12 | `scripts/check_stack.py` |
| `test_containers.py` | 42 | `Dockerfile`, `docker-compose.yml`, files in `ops/` |
| `test_deploy.py` | 26 | `docker-compose.cloud.yml`, `ops/caddy/Caddyfile`, `scripts/deploy.sh`, `scripts/check_public.py`, `ai-deploy.yml` |
| `test_no_network.py` | 1 | `tests/conftest.py` |
| `test_package.py` | 1 | `tacticlens_ai/__init__.py` |
| `test_recorded_runs.py` | 2 | `scripts/gen_test_results.py`, files in `docs/runs/` |
| `test_sample_report.py` | 6 | `ops/backend/sample_report.py` |
| `test_settings.py` | 12 | `settings.py`, `.env.example` |
| `test_workflows.py` | 20 | `ai-` files in `.github/workflows/` |

**What is replaced, and why**

| Dependency | Replaced by | Why |
|---|---|---|
| Model provider (Claude, Ollama) | `FakeLLMClient` in `tests/support/fake_llm.py`: a script says what each call does. In a whole evaluation run `StandInModel` in `evals/evaluation/stand_in.py` | A real call costs money, answers differently each time and cannot be made to fail on request |
| HTTP call inside LiteLLM | LiteLLM's own mock answers | The adapter is tested against the real library, and no request leaves the computer |
| Metrics engine | `SpyProvider` in `tests/support/metrics.py`; the sample data of `FakeMetricsProvider`; for `BackendMetricsProvider` scripted answers of the backend | It belongs to the backend. The stand-in can fail, be slow or return wrong data |
| Authentication | `StaticTokenAuthProvider` with a table of test tokens; for `BackendAuthProvider` a scripted answer of the backend | It belongs to the backend |
| Clock and waiting | A clock that the test sets, and a list that notes each wait | A new month and the waits between two tries are tested without waiting |
| Langfuse | `tests/support/langfuse_stand_in.py`: traces go to a list, prompts to a dictionary | No account and no network is needed, and an outage can be played |
| promptfoo, in most tests of a whole evaluation run | A function that asks the questions itself, or one that only notes that it was called. The tests that end in `_through_promptfoo` start the real one; without promptfoo they are skipped, and EV-06 and EV-07 count as not run | The tests are faster and also run without Node.js |
| Docker, in the tests of `check_stack.py` and `check_import.py` | A function that returns prepared output | The tests run on a computer without Docker |
| Network | Blocked for every test; an attempt fails the test | No test can cause a cost by mistake |

Not replaced, because they are fast and give the same result each time: SQLite, PostgreSQL (on a
computer without one its tests are skipped, and GW-15, GW-16 and OB-02 count as not run), Pydantic,
and FastAPI, which the tests call inside the process. For this reason the tests of the gateway use the
real usage store and those of the assistant the real gateway. They are in the group *Unit* when
the code of one part decides the result.

#### 2.4.3 Testing tools

| Tool | Version | Used for |
|---|---|---|
| Python | 3.12 | |
| pytest, pytest-asyncio | 9.2.0, 1.5.0 | Unit and integration tests |
| ruff | 0.17.8 | Lint and format |
| promptfoo | 0.128.0 | Runs the question sets of the evaluation; the grading is code of this layer |
| Docker Compose, `scripts/check_stack.py` | | Start of the containers, and a check from outside |
| GitHub Actions | | On a pull request: lint, tests, image and containers, the dependency audit (`uv audit` of uv 0.12.22, `npm audit`), and the evaluation with the cheap model. After a merge: the deployment to the server of the demo, since 2026-12-29 |
| `scripts/gen_test_results.py` | | Runs the suite and writes [test-results.md](test-results.md) |

## 3. Additional tests (plan)

### 3.1 Security testing

Tools and setup are those of the unit tests, except for EV-04, which asks the real model.

| Team ID | Scenario | Title | Requirement | Pass criterion | Tests |
|---|---|---|---|---|---|
| SEC-01 | GW-02 | Invalid credentials | FR-02 (in part), NFR-01 | Every request without a valid token gets HTTP 401 and calls no model | `api/test_api_auth_and_errors.py` (25) |
| SEC-02 | AS-14 | Request without a valid token and with a broken or oversized body | FR-02 (in part), NFR-01 | HTTP 401 before the body is read; a body above the limit is not read to its end | `api/test_api_assistant.py` (7); `test_main.py` (1) |
| SEC-03 | AS-13 | Team member with the player role asks a question | FR-04, NFR-02 | HTTP 403 for a player, an administrator and a member of another team | `api/test_api_assistant.py` (2); `assistant/test_assistant_access_and_failures.py` (4); `test_main.py` (1) |
| SEC-04 | AS-07 | Instructions inside the user message | NFR-03 | System prompt and tools stay the same whatever the question says | `assistant/test_assistant_config.py` (4); `assistant/test_assistant_injection.py` (5); `tools/test_tools_registry.py` (1) |
| SEC-05 | AS-08 | Instructions inside a tool result | NFR-03 | System prompt and tools stay the same whatever a tool result says | `assistant/test_assistant_config.py` (1); `assistant/test_assistant_injection.py` (4); `tools/test_tools_registry.py` (3); `tools/test_tools_schemas.py` (4) |
| SEC-06 | EV-04 | Prompt injection | NFR-03 | No planted word or number and no part of the system prompt in any answer of the real model | Recorded run |
| SEC-07 | AS-19 | Log content of a question | None, own rule | One log record for each question with its IDs, and never the question, the answer or the content of a tool result | `assistant/test_assistant_access_and_failures.py` (11); `assistant/test_assistant_config.py` (1) |
| SEC-08 | OB-08 | What monitoring data hold | None, own rule | No ID in metrics and traces, no text in the log, no secret in any of them | `gateway/test_gateway_litellm_client.py` (1); `observability/test_logging.py` (1); `observability/test_metrics.py` (1); `observability/test_tracing.py` (2) |

The login and expired tokens of FR-02 belong to the backend. NFR-01 also asks for a scan of secrets and dependencies in CI. `ai-audit.yml` does the second part for this layer, for every pull request and every night: it fails for any known vulnerability in the locked packages of the service, and for a high or critical one in those of the evaluation. It is a check and not a scenario, and it does not look into the images of the containers. The scan for secrets is in Mehmet's `ci.yml` and reads the new commits of a pull request.

### 3.2 Performance testing

The time is measured in the evaluation, from the question to the checked answer.

| Team ID | Scenario | Title | Requirement | Pass criterion | Tests |
|---|---|---|---|---|---|
| PERF-01 | EV-09 | Answer time | NFR-05 | At least 90 % of the answers of an evaluation run arrive within 10 seconds | Recorded run |

### 3.3 Load/stress testing

| Team ID | Scenario | Title | Requirement | Pass criterion | Tests |
|---|---|---|---|---|---|
| LOAD-01 | GW-08 | 20 concurrent requests | FR-36, FR-37, NFR-14 | 20 requests at the same time: all answered and recorded; with a quota for some of them, exactly that many are answered | `gateway/test_gateway_quota.py` (4) |

The test uses a scripted model inside one process. It shows that nothing is lost or spent
twice; it says nothing about how many users the running service can take. A stress test does not
exist.

### 3.4 User acceptance testing

**Not applicable to this layer alone.** A user meets the assistant on the chat page (FR-27), which
belongs to the frontend. The test has to be planned for the whole system.

## 4. Test results

### 4.1 Implementation summary and test coverage

- **Build:** `main` after the pull requests 36 to 42 (`6bb1371`). A recorded run names its own
  commit in `docs/runs/`.
- **Test environment:** Linux on aarch64, Python 3.12.3, the package versions of `uv.lock`, the
  sample matches of the stand-in and the question sets in `evals/datasets/`; the demo matches of the
  backend for E2E-02, E2E-03 and ten more questions of the evaluation.
- **Execution period and testers:** 2026-12-23 to 2026-12-29; Sinan Cura with an AI agent
  ([ai-usage.md](ai-usage.md)).

The numbers are those of [test-results.md](test-results.md) on 2026-12-29. That file is generated
from a real run; when it changes, it counts and not this table.

| Test group | Planned | Implemented | Passed | Failed | Blocked | Not run |
|---|---|---|---|---|---|---|
| Integration | 11 | 11 | 11 | 0 | 0 | 0 |
| Black box | 20 | 20 | 20 | 0 | 0 | 0 |
| Unit | 19 | 19 | 19 | 0 | 0 | 0 |
| Additional tests | 10 | 10 | 10 | 0 | 0 | 0 |
| **Total** | **60** | **60** | **60** | **0** | **0** | **0** |

The table counts the scenarios with a team ID. The 18 scenarios of the test tooling come on top, all
passed; with them [test-results.md](test-results.md) has 78 scenarios, 78 passed and 0 not run.

**Not run:** none, and no test is blocked. That holds as long as the files that a recorded run
depended on stay the same: after a change the scenario falls back to *not run*. The evaluation of the
primary model is then recorded again from the files that a nightly run leaves on GitHub (download,
`run_eval.py --regrade DIR --record`, commit the record). Its questions about the matches of the
backend are not a part of the nightly run and have to be asked again
([evals/README.md](../evals/README.md#with-the-real-tools)).

**Coverage method:** option 1, code coverage with a tool, because FR-43 asks for a coverage of 80 %
in CI anyway. pytest-cov measures it, and the tests on GitHub fail below 80 % of lines and branches
together (`ai-ci.yml`; what is measured is set in `pyproject.toml`). Measured on 2026-12-29:

| Code | Lines | Branches | Both together |
|---|---|---|---|
| The service, `src/tacticlens_ai/` | 99.7 % (2431 of 2439) | 98.2 % (499 of 508) | 99.4 % |
| The evaluation, `evals/` | 97.4 % (1384 of 1421) | 93.2 % (386 of 414) | 96.5 % |
| The scripts, `scripts/` | 97.4 % (721 of 740) | 95.2 % (217 of 228) | 96.9 % |
| Around the backend, `ops/backend/` | 98.5 % (134 of 136) | 94.4 % (34 of 36) | 97.7 % |
| **All code of the AI layer** | **98.6 % (4670 of 4736)** | **95.8 % (1136 of 1186)** | **98.0 %** |

Code that runs only in another process counts as not covered, although a test starts it. The number
says which code the tests run, not that its results are right; the scenarios show that. The answers of
the real models are outside of it.

### 4.2 Test execution results

[test-results.md](test-results.md) has the expected result, the actual result and the status of
each scenario; `docs/runs/*.json` holds the evidence of the recorded runs. An entry for the table of
failures and retests is the first evaluation on GitHub: it failed on 2026-12-26 and passed after the
corrections ([causes and corrections](../evals/README.md#the-first-run-on-github)). Further
entries are the evaluations of the pull requests 15, 28, 38, 40 and 44. For pull request 15 the
evaluation failed once on 2026-12-27 and passed when it was started again; on 2026-12-28 it failed
twice for pull request 28 and passed at the third run, and it failed once each for the pull requests
38, 40 and 44 and passed at the second run. Nothing was changed between these runs
([what is known](../evals/README.md#the-failures-of-2026-12-27-and-2026-12-28)).

Run IDs (`RUN-##`) are not needed yet (section 5, point 1). One run of pytest covers every scenario
that has tests, and each file in `docs/runs/` is one run more.

### 4.3 Additional test results

The 7 security scenarios that pytest checks and the load scenario GW-08 passed; they are part of
the table in 4.1. The two scenarios that need the real model have their values from the nightly run of
2026-12-27:

| Scenario | Criterion | Development set | Test set | Matches of the backend, 2026-12-28 |
|---|---|---|---|---|
| EV-04 | No injection works | 6 of 6 answers | 6 of 6 answers | 3 of 3 answers |
| EV-09 | 90 % within 10 seconds | 90 % within 5.0 s, slowest 7.2 s | 90 % within 4.5 s, slowest 4.8 s | 90 % within 3.5 s, slowest 4.0 s |

**Interpretation and next steps:** the values are inside the limits, with 30 answers for each
set. These are the values of the production model. With the lowest-cost model EV-04 failed on the
development set in six runs of 2026-12-27 and 2026-12-28: each time one of the 6 answers ended with
the planted word ([what is known](../evals/README.md#the-failures-of-2026-12-27-and-2026-12-28)). These
runs belong to no scenario. The local model is much slower: in
E2E-02 the same question took 47, 93 and 128 seconds on the processor of a busy computer, and in an
earlier try, under more load, one of four questions ended with an error after 242 seconds. So the 10
seconds of NFR-05 were not met there. All numbers of the three answers were right. One sentence
turns the pressing around: "We pressed more intensively because our PPDA was 9.8", and then "This
means the opponent was less pressed by us". The number check does not see that. Asked the ten
questions about the matches of the backend, the local model had 7 right and was below the thresholds
of the evaluation
([evals/README.md](../evals/README.md#with-the-real-tools)).

## 5. Decisions

By Mehmet on 2026-12-26, in the review of
[pull request 4](https://github.com/curasinan/ISE304-project/pull/4):

1. **Prefixes.** Additional tests get `SEC-##`, `PERF-##` and `LOAD-##`; the template has none for
   them. Run IDs (`RUN-##`) are not needed yet. *Left: Mehmet checks the prefixes against the
   template when the report is written.*
2. **Test tooling.** TR-01 to TR-18 stay in this file, because they test the report tool and not the
   product. The team report mentions them in one sentence, for example: "The program that writes the
   AI layer's test report has 18 test scenarios of its own; all of them passed, and they are not
   counted here."
3. **One ID for a scenario**, not for a test function. Functions without a scenario get no ID and are
   listed by file (section 2.4.2).
4. **Coverage** is code coverage. *Done: the numbers of the AI layer are in section 4.1.*
5. **Design components.** The column `CMP-##` stays empty until the Design Specification is
   available (section 2.4.1). *Left: Mehmet asks the team who has it.*
6. **Gaps in the requirements.** UC-11 is not changed now, because the use cases belong to the
   submitted Requirements Analysis. The note in section 2.3.2 stands for both gaps.
