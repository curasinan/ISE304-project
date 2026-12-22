# TacticLens AI platform layer

TacticLens is a match-analysis web platform for amateur football teams. This
repository holds one part of it: the AI platform layer.

| Part | What it does | Status |
|---|---|---|
| S0 Scaffold | Tooling, scenario catalog, generated test report, contracts proposal | Done |
| A Gateway | Single entry point to the models: routing, timeout, bounded retry, fallback to a local model, usage records, monthly quota per team | Implemented and unit-tested with a mocked provider, then reviewed once by independent AI reviewers. Not yet run against a real model, and not yet reviewed by a teammate |
| B Analyst assistant | Answers questions only from tool results and checks every number against them | Not started |
| C Evaluation | promptfoo question sets with a pass threshold and a cost cap per run | Not started |
| D Observability and deployment | Langfuse tracing, `/health`, `/metrics`, Docker Compose, GitHub Actions | Not started |

Authentication, the database schema, the metrics engine and the frontend belong
to other team members. What this layer needs from them is written down as
interfaces in [docs/contracts.md](docs/contracts.md). That document is a
proposal; no teammate has agreed to it yet.

## Requirements

- Python 3.12
- [uv](https://docs.astral.sh/uv/) 0.12 or newer

## Getting started

```bash
uv sync --locked
uv run pytest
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
that setting, so every test builds them with `_env_file=None`. The gateway unit
tests also block network connections: a test that tries to open one fails.

## Secrets

Secrets live only in `.env`, which is git-ignored. Copy `.env.example` to `.env`
and fill in the values you need; a line left empty means "not set" and the
default applies. Only the names listed in `.env.example` are read. Never put a
real value into `.env.example` or any other tracked file.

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
- LiteLLM is used as a library for one call at a time. The usage store is SQLite
  behind an interface (`UsageStore`), to be replaced by the team's PostgreSQL.

The local model needs [Ollama](https://ollama.com/) with `llama3.1:8b`. Without
it the fallback fails and the caller gets an error and no answer; the log then
carries an error record with `alert = "provider_model_missing"`. There is no
HTTP endpoint yet; `POST /assistant/ask` arrives with section B.

## Test report

`docs/test-results.md` is generated, not written by hand. One command runs
pytest in the project directory and then writes the report:

```bash
uv run python scripts/gen_test_results.py
```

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
- Scenarios that pytest cannot check (real API calls, promptfoo runs, Docker
  Compose, GitHub Actions) stay NOT RUN.

## Layout

```text
conftest.py          test setup for the whole repository (environment guard)
config/models.toml   models, prices, time limits, retries, quotas
src/tacticlens_ai/   the package
  gateway/           the single entry point to the models; client.py is the only LiteLLM import
  usage/             usage records and quotas: interface and SQLite implementation
  auth/              authentication interface and a development stand-in
  api/               bearer token check and the HTTP error envelope
  settings.py        settings from the environment or .env
tests/               unit tests, scenario catalog, test helpers
scripts/             gen_test_results.py
docs/                contracts.md, test-results.md, ai-usage.md
```

## Documents

- [docs/contracts.md](docs/contracts.md): interfaces to the other parts of TacticLens (proposal, not agreed yet)
- [docs/test-results.md](docs/test-results.md): scenario ID, expected, actual, status
- [docs/ai-usage.md](docs/ai-usage.md): which work an AI agent did, how it was reviewed and which errors it introduced

## Working rules

- No direct commits to `main`. Every section has its own branch and small commits.
- Tests are written before the code they test, and committed before it.
- Paid API calls, pushes, merges and external service setup need the owner's approval.
