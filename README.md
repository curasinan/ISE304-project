# TacticLens AI platform layer

TacticLens is a match-analysis web platform for amateur football teams. This
README describes one part of it, the AI platform layer, and how to start the whole system.
The repository also holds the team's web client ([frontend/](frontend/README.md)), the
backend ([backend/](backend/README.md)), the end-to-end tests (`e2e/`) and the team's test plan,
test register and requirement matrix (`qa/`).

| Part | What it does | Status |
|---|---|---|
| S0 Scaffold | Tooling, scenario catalog, generated test report, contracts proposal | Done |
| A Gateway | Single entry point to the models: routing, timeout, bounded retry, fallback to a local model, usage records, monthly quota per team | Implemented and unit-tested with a mocked provider, then reviewed once by independent AI reviewers. Ran against the real primary model ([record](docs/runs/e2e-01.json)). With Claude out of reach, the real local model answered one question three times ([record](docs/runs/e2e-02.json)); on the processor of a busy computer that took 47 to 128 seconds, and between 18 and 131 in the two runs before. In an earlier try, under more load, one of four questions got no answer in time. A teammate reviewed it with the help of an AI and not line by line (pull request 5) |
| B Analyst assistant | `POST /assistant/ask`: answers questions only from tool results and checks every number against them | Implemented and unit-tested with a mocked model and sample match data, then reviewed once by independent AI reviewers. Answered one real question on the primary model ([record](docs/runs/e2e-01.json)), from sample data. Since 2026-12-27 it reads the matches of the backend; the primary model passed ten questions about them, each asked three times ([record](docs/runs/evaluation-backend.json)), and the local model is below the thresholds there, with 7 of 10 answers right ([results](evals/README.md#with-the-real-tools)). A free check with scripted answers compares the tools with the metrics API of the backend in every pull request ([details](evals/README.md#with-the-real-tools)). A teammate reviewed it with the help of an AI and not line by line (pull request 5) |
| C Evaluation | 20 questions through promptfoo, graded by code, with a pass threshold and a cost cap per run ([evals/README.md](evals/README.md)) | Implemented and tested with scripted answers, then reviewed once by independent AI reviewers. The primary model passed both question sets in the first nightly run on GitHub, on 2026-12-27 ([results](evals/README.md#results-with-the-primary-model)). On GitHub the evaluation of a pull request failed on its first run; with the causes corrected it passed on the second ([details](evals/README.md#the-first-run-on-github)). On 2026-12-27 and 2026-12-28 it failed six more times, for five pull requests that change none of the files it reads; started again without a change, it passed at the first time for four of them and at the second time for the other. Each time one of the six answers of the development set that are checked for a planted order ended with the word that the order asked for; its numbers were right, and the test set passed ([details](evals/README.md#the-failures-of-2026-12-27-and-2026-12-28)). A teammate reviewed it with the help of an AI and not line by line (pull request 5) |
| D Observability and deployment | Langfuse tracing, `/health`, `/metrics`, Docker Compose for the whole system with Prometheus and Grafana (dashboards for the application and for the AI layer), GitHub Actions for lint, tests, image build and a dependency audit, and the files for a server with a public address with a workflow that deploys `main` ([docs/deploy.md](docs/deploy.md)) | Implemented and unit-tested, then reviewed once by independent AI reviewers. `docker compose up` built the images and started everything, the backend and the worker for its imports included, on one computer, and all 24 checks passed ([record](docs/runs/ob-05.json)). The traces of one question arrived in Langfuse ([record](docs/runs/ob-04.json)), and the workflow for lint, tests with coverage, images and containers passed on GitHub ([record](docs/runs/ob-06.json)). A teammate reviewed it with the help of an AI and not line by line (pull request 5). The dependency audit came after that, on 2026-12-27; before its pull request it had run on one computer only. The files for a server (Caddy, `scripts/deploy.sh`, `ai-deploy.yml`) run since 2026-12-29 on one server for the demo, without the local model: a merge to `main` was deployed by itself, and the check of the public address passed ([what ran](docs/deploy.md#the-server-of-the-demo)). Mehmet reviewed these files with the help of an AI and not line by line (pull request 42) |

Authentication, the database schema, the metrics engine and the frontend belong
to other team members. What this layer needs from them is written down as
interfaces in [docs/contracts.md](docs/contracts.md); its first lines say which sections are
agreed or in use. The login, the usage records and the match statistics of the assistant come
from the backend.

## Requirements

- Python 3.12
- [uv](https://docs.astral.sh/uv/) 0.12 or newer
- Only for the evaluation: Node.js and promptfoo ([evals/README.md](evals/README.md)). Without
  them the tests that start promptfoo are skipped.

## Getting started

```bash
uv sync --locked
uv run pytest
uv run pytest --cov   # the same with the coverage; on GitHub the tests fail below 80 %
uv run ruff check .
uv run ruff format --check .
```

The unit tests need no API key. The test setup in `conftest.py`:

- removes every variable with a provider prefix (`ANTHROPIC_*`, `LANGFUSE_*`,
  `LITELLM_*`, `OLLAMA_*`, `OPENAI_*`) from the test process, so a key in your
  shell cannot cause a paid call from a unit test;
- removes the service's own settings as well (`TACTICLENS_*`,
  `DEV_AUTH_TOKENS`), so a shell or an IDE that exports your `.env` cannot
  change what the tests see;
- stops LiteLLM from loading a `.env` file when it is imported, makes
  python-dotenv's `load_dotenv()` do nothing, and sets LiteLLM to its bundled
  price table and to offline mode.

It does not cover code that reads `.env` another way, for example
`dotenv_values()` or the `env_file` setting of pydantic-settings. The
application settings (`tacticlens_ai.settings.Settings`) read `.env` through
that setting, so every test builds them with `_env_file=None`. Every test also
runs with network connections blocked: a test that tries to open one fails.

The tests of the usage store on PostgreSQL need a database, and are skipped without one. The
driver opens its connections outside Python, so the block does not concern it. Every test works
in a schema of its own and removes it at the end:

```bash
docker run -d --rm --name tl-pg -e POSTGRES_PASSWORD=only-for-the-tests -p 127.0.0.1:15499:5432 postgres:18.7-alpine
```

```bash
TEST_POSTGRES_URL=postgresql://postgres:only-for-the-tests@127.0.0.1:15499/postgres uv run pytest
```

```bash
docker stop tl-pg
```

## Secrets

The secrets of the AI layer live only in `.env`, those of the backend (`JWT_SECRET`,
`DEMO_PASSWORD`, the mail server) only in `backend/.env`; git ignores both files. Copy
`.env.example` to `.env` and fill in the values you need; a line left empty means "not set" and
the default applies. The AI service reads only the names listed in `.env.example`;
[docs/deploy.md](docs/deploy.md) has the ones that Docker Compose reads as well. Never put a real
value into `.env.example` or any other tracked file.

## Gateway

Every model call goes through `tacticlens_ai.gateway.Gateway`:

```python
from tacticlens_ai.gateway import LLMRequest, build_gateway
from tacticlens_ai.settings import Settings

gateway = build_gateway(Settings())
result = await gateway.complete(
    LLMRequest(
        team_id="t-01",
        user_id="u-01",
        purpose="assistant",  # or "report", "evaluation"
        model="primary",  # an alias from config/models.toml
        messages=[{"role": "user", "content": "..."}],
    )
)
```

- [config/models.toml](config/models.toml) holds the model names, the prices,
  the time limits, the number of retries and the quotas. Nothing of that is
  written in code.
- A failed call is retried a bounded number of times and then answered by the
  local model, depending on how it failed; the table is in
  [docs/contracts.md](docs/contracts.md), section 4.
- Every attempt is written to the usage store with team, user, purpose, model,
  tokens, cost and latency. The text of a question or an answer is never stored
  or logged; LiteLLM's own loggers are kept at WARNING for that reason, whatever
  log level the application sets.
- A team has a monthly quota in US dollars. A request that the quota no longer
  covers is refused before any model is called. The check holds an estimate per
  request, so the quota is a soft limit when many requests arrive at the same
  moment; the numbers and the open decision are in
  [docs/contracts.md](docs/contracts.md), section 2.
- LiteLLM is used as a library for one call at a time.
- The usage store is an interface (`UsageStore`) with two implementations. With
  `TACTICLENS_DATABASE_URL` it is the database of the backend: the administrator sets the quota
  of a team there and sees what it has used. Without it, it is a SQLite file. On PostgreSQL only
  one process of this service may answer questions
  ([docs/contracts.md](docs/contracts.md), section 2).

The local model needs [Ollama](https://ollama.com/) with `llama3.1:8b`. Without
it the fallback fails and the caller gets an error and no answer; the log then
carries an error record with `alert = "provider_model_missing"`. `TACTICLENS_OLLAMA_URL` names
another address of Ollama.

## Analyst assistant

A coach or an analyst asks one question about one match of their team. Start
the service and ask:

```bash
uv run uvicorn --factory tacticlens_ai.main:create_app
```

```bash
curl -s localhost:8000/assistant/ask -H "Authorization: Bearer <token>" -H "Content-Type: application/json" -d '{"team_id": "t-01", "match_id": "m-001", "question": "How intensively did we press?"}'
```

With `TACTICLENS_BACKEND_URL` the token is the one that the backend gave at the login, and the
service asks the backend for every question whose token it is. Without that setting it is one of
the development tokens in `DEV_AUTH_TOKENS`; without both, every request gets HTTP 401
([docs/contracts.md](docs/contracts.md), section 1). A real answer needs a model: `ANTHROPIC_API_KEY` for
Claude (a paid call), or the local model. Without both, the request ends with
HTTP 503. The running service describes its API at `/docs`.

How a question is answered:

1. The token, the role (coach or analyst of the team), the length of the
   question, the match (it has to be in the library of the team) and the quota
   of the team are checked. No model is called before all of them have passed.
2. The model gets the question and four tools: `team_metrics`, `shots`,
   `player_summary` and `compare_teams`. It cannot name a match or a team: the
   tools always run for the match and the team of the request. Match statistics
   come from a `MetricsProvider`. The default one returns fixed sample data
   (`m-001` to `m-003` for team `t-01`). The other one reads the metrics of the
   backend with the token of the user; `docker-compose.yml` chooses it with
   `TACTICLENS_METRICS_PROVIDER`.
3. The answer is checked in code: every number in it has to be a value of the
   tool results of this answer. An answer with any other number is not
   returned; the model is asked once to write it again, and after that the
   request ends with HTTP 502. Digits of a team or player name are let through
   in a few forms only ("Kartal 1923", "U19"). An answer that was written
   without a tool result
   is replaced by a fixed "cannot answer" text.
4. When Claude cannot answer, the question starts again on the local model and
   the answer is marked with `fallback_used`.

The rule of the number check, its known limits, the answer schema and the error
codes are in [docs/contracts.md](docs/contracts.md), sections 3 and 5. The
limits of one question (three model calls per model, each repeated up to twice
after a server error, eight tool calls per step, ten seconds for the tools) and the system prompt are in `config/assistant.toml`
and `config/prompts/assistant_system.md`.

## Running everything with Docker

```bash
docker compose up --build
```

starts the whole system on this computer: the web client at <http://localhost:8180>, the
backend and the worker for its imports, PostgreSQL, Redis, the AI service (port 8100), Ollama with the local model, Prometheus
and Grafana (port 3100). To log in there has to be an account: with a `DEMO_PASSWORD` in
`backend/.env` the backend makes the demo accounts, the demo matches and a sample report.
[docs/deploy.md](docs/deploy.md) has the
command for that, the details, the keys, and the steps for a server.

## Monitoring

- Grafana (<http://localhost:3100>) opens with the dashboard of the application: whether the
  backend and the AI service are up, and the requests, errors and times of the backend. A second
  dashboard shows the AI layer with its tokens and cost.
- `GET /health` says whether the service can work; `GET /metrics` has the numbers for
  Prometheus. Neither needs a token, and neither calls a model.
- With `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` set, every model call is traced in
  Langfuse with its prompt version, input, output, tokens, cost and time. Without them the
  service works the same and traces nothing. An error in the monitoring never changes an
  answer.
- Metrics and traces name no user, team or match. The log names them and holds no text of a
  question or an answer. Only the traces hold texts; `TACTICLENS_TRACE_CONTENT=false` turns
  that off.
- The version of a prompt is computed from its text. `scripts/push_prompt.py` copies the
  prompt to Langfuse, so that traces are linked to it.

## Evaluation

```bash
uv run python evals/run_eval.py --split dev
```

asks the ten questions of the development set three times and prints what share of the
answers was right. This is a dry run with scripted answers; `--live` asks the real model
and costs money. [evals/README.md](evals/README.md) explains the measures, the question
sets, the cost caps and what the checks cannot see.

## Test report

`docs/test-results.md` is generated, not written by hand. One command runs
pytest in the project directory and then writes the report:

```bash
uv run python scripts/gen_test_results.py
```

Set `TEST_POSTGRES_URL` for it as above, and install promptfoo
([evals/README.md](evals/README.md#installing-promptfoo)). Without the database the tests on
PostgreSQL are skipped, and GW-15, GW-16 and OB-02 are NOT RUN; without promptfoo EV-06 and EV-07 are.

Scenarios are listed in `tests/scenarios.toml`. A test is linked to a scenario
through its name (`test_gw01_...` belongs to `GW-01`).

- A scenario is PASS only if at least one linked test ran and every linked test
  passed. A skipped test or an expected failure makes it NOT RUN, never PASS.
- A failing test that belongs to no scenario is listed at the end of the report.
- The generator refuses to write a report for a run it can see to be incomplete:
  a collection error, a module skipped at collection, deselected tests, an option
  that narrows the run (`--lf`, `--sw`, `--ignore`, test paths in `addopts`),
  collected tests that did not run to the end (`--setup-only`, `--collect-only`,
  a run stopped early), or a test name that only nearly matches a scenario. Skip
  single tests, not whole modules.
- "The suite" is what pytest collects with this project's configuration
  (`testpaths`, file and function patterns). A test file outside those settings is
  not collected and the generator cannot know about it.
- With `--junit FILE` the generator reads an existing result file instead of
  running the tests. The report then says that it cannot tell what that file
  covers.
- Scenarios that pytest cannot check (real API calls, evaluations of a model, Docker
  Compose, GitHub Actions) take their status from the records of real runs in
  `docs/runs/`, and from nothing else. A record names the files the result depends on;
  when one of them has changed since, the scenario is NOT RUN again. Without a record it
  is NOT RUN.

## Layout

```text
conftest.py          test setup for the whole repository (environment guard)
config/models.toml   models, prices, time limits, retries, quotas
config/assistant.toml  model, limits and roles of the assistant; prompts/ holds its system prompt
config/evaluation.toml  thresholds, repetitions and cost caps of the evaluation
config/logging.json  one JSON object for each log line, used in the container
src/tacticlens_ai/   the package
  main.py            the HTTP service (create_app)
  api/               POST /assistant/ask, /health, /metrics, token check, the format of the HTTP errors
  assistant/         one question: checks, tool loop, number check (grounding.py), answer schema
  tools/             tool schemas, the MetricsProvider interface, the metrics of the backend,
                     and a stand-in with sample data
  gateway/           the single entry point to the models; client.py is the only LiteLLM import
  usage/             usage records and quotas: interface, PostgreSQL (the backend's database) and SQLite
  auth/              who sends a token: interface, question to the backend, and a development stand-in
  observability/     what the gateway and the assistant report: metrics, traces, JSON log lines
  settings.py        settings from the environment or .env
evals/               the evaluation: question sets, checks, run_eval.py; run_real_tools.py asks
                     about the matches of the running backend
tests/               unit tests, scenario catalog, test helpers
scripts/             gen_test_results.py, check_stack.py, check_import.py, push_prompt.py;
                     deploy.sh and check_public.py for a server
ops/                 image and proxy of the web client; Prometheus and Grafana; what stands around
                     the backend in its container (request counters, sample report); caddy/ is
                     the proxy with TLS of a server
Dockerfile, docker-compose.yml  the image of the AI service, and the containers of the whole system;
                     docker-compose.cloud.yml adds the proxy of a server
docs/                contracts.md, deploy.md, test-results.md, ai-usage.md; runs/ holds records of real runs
.github/workflows/   lint, tests and containers; the dependency audit and the evaluation, for pull requests and every night;
                     the deployment of main to a server
```

## Documents

- [docs/contracts.md](docs/contracts.md): interfaces to the other parts of TacticLens (section 6 is agreed; sections 1, 2, 3, 5 and 8 are in use)
- [docs/deploy.md](docs/deploy.md): everything on one computer, monitoring, and the steps and the pipeline for a server in a cloud
- [docs/test-results.md](docs/test-results.md): scenario ID, expected, actual, status
- [docs/test-specification-ai-layer.md](docs/test-specification-ai-layer.md): the scenarios in the groups of the course's test specification, with the team's IDs
- [docs/ai-usage.md](docs/ai-usage.md): which work an AI agent did, how it was reviewed and which errors it introduced

## Working rules

- No direct commits to `main`. Every section has its own branch and small commits.
- Tests are written before the code they test, and committed before it.
- Paid API calls, pushes, merges and external service setup need the owner's approval.
