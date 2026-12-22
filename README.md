# TacticLens AI platform layer

TacticLens is a match-analysis web platform for amateur football teams. This
repository holds one part of it: the AI platform layer.

| Part | What it does | Status |
|---|---|---|
| S0 Scaffold | Tooling, scenario catalog, generated test report, contracts | Done |
| A Gateway | Single entry point to the models: routing, timeout, bounded retry, fallback to a local model, usage records, monthly quota per team | Not started |
| B Analyst assistant | Answers questions only from tool results and checks every number against them | Not started |
| C Evaluation | promptfoo question sets with a pass threshold and a cost cap per run | Not started |
| D Observability and deployment | Langfuse tracing, `/health`, `/metrics`, Docker Compose, GitHub Actions | Not started |

Authentication, the database schema, the metrics engine and the frontend belong
to other team members. What this layer needs from them is written down as
interfaces in [docs/contracts.md](docs/contracts.md).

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

The unit tests need no API key and no network. The test setup removes provider
keys and endpoints (`ANTHROPIC_*`, `LANGFUSE_*`, `LITELLM_*`, `OLLAMA_*`,
`OPENAI_*`) from the test process, so a key in your shell cannot cause a paid
call from a unit test.

## Secrets

Secrets live only in `.env`, which is git-ignored. Copy `.env.example` to `.env`
and fill in the values. Never put a real value into `.env.example` or any other
tracked file.

## Test report

`docs/test-results.md` is generated, not written by hand:

```bash
uv run pytest --junitxml=.test-results/junit.xml
uv run python scripts/gen_test_results.py
```

Scenarios are listed in `tests/scenarios.toml`. A test is linked to a scenario
through its name (`test_gw01_...` belongs to `GW-01`). A scenario is shown as
PASS only if its tests really ran and passed; everything else is FAIL or NOT RUN.

## Layout

```text
src/tacticlens_ai/   the package (gateway, assistant, tools, observability arrive section by section)
tests/               unit tests, scenario catalog, test helpers
scripts/             gen_test_results.py
docs/                contracts.md, test-results.md, ai-usage.md
```

## Documents

- [docs/contracts.md](docs/contracts.md): interfaces to the other parts of TacticLens (proposal, not agreed yet)
- [docs/test-results.md](docs/test-results.md): scenario ID, expected, actual, status
- [docs/ai-usage.md](docs/ai-usage.md): which work an AI agent did and how it was reviewed

## Working rules

- No direct commits to `main`. Every section has its own branch and small commits.
- Tests are written before the code they test.
- Paid API calls, pushes, merges and external service setup need the owner's approval.
