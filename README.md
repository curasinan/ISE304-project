# TacticLens AI platform layer

TacticLens is a match-analysis web platform for amateur football teams. This
repository holds one part of it: the AI platform layer.

| Part | What it does | Status |
|---|---|---|
| S0 Scaffold | Tooling, scenario catalog, generated test report, contracts proposal | Implemented, awaiting the owner's approval |
| A Gateway | Single entry point to the models: routing, timeout, bounded retry, fallback to a local model, usage records, monthly quota per team | Not started |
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
- stops LiteLLM from loading a `.env` file when it is imported, makes
  python-dotenv's `load_dotenv()` do nothing, and sets LiteLLM to its bundled
  price table and to offline mode.

It does not cover code that reads `.env` another way, for example
`dotenv_values()` or the `env_file` setting of pydantic-settings. When the
application settings arrive in section A, their tests will build them without an
env file.

## Secrets

Secrets live only in `.env`, which is git-ignored. Copy `.env.example` to `.env`
and fill in the values. Never put a real value into `.env.example` or any other
tracked file.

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
src/tacticlens_ai/   the package (gateway, assistant, tools, observability arrive section by section)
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
