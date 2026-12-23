# Running and deploying the AI layer

The first part is about one computer: everything starts with one command. The second part
lists the steps for a server in a cloud. **Nothing has been deployed to a cloud**, and no
workflow of this repository deploys anything.

This is the AI layer only. The backend, the frontend and the database of TacticLens are not
in this repository ([contracts.md](contracts.md), section 8).

## On one computer

You need Docker Engine 25 and Compose 2.24 or newer, about 15 GB of free disk space, and 8 GB of
free memory for the local model.

```bash
cp .env.example .env
```

```bash
docker compose up --build --detach
```

The first line is optional: without `.env` everything starts, but no token is accepted, so
nobody can ask a question. The first start downloads the images and the local model (about
4.9 GB). The service does not wait for the model; until it is there, only the fallback to
the local model fails.

| Container | Address | What it is |
|---|---|---|
| `ai` | <http://localhost:8100/docs> | The service: `POST /assistant/ask`, `GET /health`, `GET /metrics` |
| `grafana` | <http://localhost:3100> | The dashboard "TacticLens AI layer"; no login, nothing can be changed |
| `prometheus` | <http://localhost:9190/alerts> | The numbers of the last 30 days, and the alerts |
| `ollama` | not published | The local model, `llama3.1:8b` |
| `ollama-pull` | – | Downloads the model once and ends |

All ports are open on this computer only (`127.0.0.1`). When one of them is taken, set
`TACTICLENS_AI_PORT`, `TACTICLENS_GRAFANA_PORT` or `TACTICLENS_PROMETHEUS_PORT` in the shell
or in `.env`.

What to put into `.env` (every name is explained in `.env.example`):

| Variable | Without it |
|---|---|
| `DEV_AUTH_TOKENS` | Every question gets HTTP 401 |
| `ANTHROPIC_API_KEY` | The local model answers every question, marked with `fallback_used` |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | No traces |

Check that everything works, without a model call:

```bash
uv run python scripts/check_stack.py
```

Stop it. The usage records, the model and the numbers of Prometheus stay in volumes:

```bash
docker compose down
```

`docker compose down --volumes` deletes them as well, the usage records of the month
included: the quotas then start at zero.

**The local model on a GPU.** Without a GPU, the local model runs on the processor. How long
it needs there has not been measured, and one call may take 120 seconds at most
(`config/models.toml`). With an NVIDIA GPU and the NVIDIA Container Toolkit:

```bash
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up --build --detach
```

**Keys.** `docker compose config` and `docker inspect` print the values of `.env`. Do not
paste their output anywhere. The image itself holds no `.env`: `.dockerignore` lets only
named files into the build.

## Monitoring

**Dashboard and alerts.** Grafana shows requests, errors, times, model calls, tokens and cost
(FR-48, NFR-18). The alerts are in `ops/prometheus/alerts.yml`; Prometheus evaluates them and
the dashboard lists those that fire. Nothing sends a message: for that, add an Alertmanager
to `docker-compose.yml` and name it in `ops/prometheus/prometheus.yml`.

The counters start at zero when the service starts. The cost of the month does not: it is
read from the usage records.

**Traces.** With the two Langfuse keys, every model call is traced with its prompt version,
input, output, tokens, cost and time (FR-38). To find the reason for a wrong answer (US-28),
take the `request_id` of the answer and filter the traces by the metadata `request_id`.

- What is sent: questions, answers, the system prompt and the tool results. They can contain
  names of players. User, team and match IDs are not sent. `TACTICLENS_TRACE_CONTENT=false`
  keeps all texts out of the traces.
- Create the project in the EU region (`https://cloud.langfuse.com`, the default) unless the
  team decides otherwise. Keys belong to one region: with another one, set
  `LANGFUSE_BASE_URL`.
- The free plan has 50,000 units a month and shows the last 30 days (December 2026). One
  question takes about four to five units.
- A Langfuse that cannot be reached costs the traces and no answer.

**Prompt versions.** The prompt in `config/prompts/` is the one that is used; its version is
computed from its text. After a change of the prompt has been merged, copy it to Langfuse, so
that traces are linked to its text there:

```bash
uv run python scripts/push_prompt.py
```

Editing a prompt in Langfuse changes nothing in the service. That is on purpose: a change
goes through review and evaluation (FR-39).

**Logs.** `docker compose logs ai` has one JSON object for each line. A question leaves one
line with the request, user, team and match ID, the outcome and the model, and never its text.

## In a cloud: the steps

A single virtual machine is enough. The service keeps its usage records in a SQLite file and
its counters in memory, so **one process and one machine** is the limit until the team's
PostgreSQL holds the usage records ([contracts.md](contracts.md), section 2).

### Before the first deployment

These points are open. The system must not be reachable from the internet before the first
two are settled:

1. **Login.** `DEV_AUTH_TOKENS` is a stand-in for development. A public service needs the
   check of the backend's JWT ([contracts.md](contracts.md), section 1).
2. **Match data.** The default provider returns fixed sample data. Set
   `TACTICLENS_METRICS_PROVIDER` to the real one (section 3 there).
3. **Budget.** Create an API key for this deployment alone and give it a monthly spend limit
   in the Claude Console. The limit in `config/models.toml` is 45 US dollars a month for all
   teams together and can be passed when many requests arrive in the same moment.
4. **Personal data.** Decide with the team whether questions and answers may be sent to
   Langfuse, or set `TACTICLENS_TRACE_CONTENT=false`.

### Steps

1. Create a virtual machine with Docker. With the local model it needs at least 4 processor
   cores, 16 GB of memory and 40 GB of disk; a machine with a GPU answers much faster in the
   fallback. Without the local model, 2 cores and 4 GB are enough; there is no fallback then.
   (These sizes are estimates, not measurements.)
2. Open only the ports 22 (SSH, for your own address), 80 and 443 in the firewall of the
   provider.
3. Copy the repository to the machine at a commit whose workflows have passed.
4. Create `.env` on the machine and make it readable for its owner only
   (`chmod 600 .env`). Set `LANGFUSE_TRACING_ENVIRONMENT=production`. Never copy the `.env` of
   a developer.
5. Start with `docker compose up --build --detach --wait` and run
   `python3 scripts/check_stack.py`.
6. Put a reverse proxy with TLS in front (Caddy, nginx, or the load balancer of the
   provider). Pass on **only `/assistant/`** to `127.0.0.1:8100`:
   - `/metrics` tells everybody the cost and the traffic, so it must stay inside;
   - `/health` can be passed on when the load balancer needs it; it holds no secret;
   - Grafana and Prometheus have no login. Look at them through an SSH tunnel:
     `ssh -L 3100:127.0.0.1:3100 -L 9190:127.0.0.1:9190 <machine>`;
   - set the time limit of the proxy to at least 120 seconds: the fallback to the local model
     can take that long.
7. Back up the usage records every day. The copy is made while the service runs:

   ```bash
   docker compose exec ai python -c "import sqlite3; s = sqlite3.connect('/app/data/usage.sqlite3'); t = sqlite3.connect('/app/data/backup.sqlite3'); s.backup(t)"
   ```

   ```bash
   docker compose cp ai:/app/data/backup.sqlite3 ./usage-backup.sqlite3
   ```

### A new version, and the way back

1. Note the commit that runs now, get the new one, and run
   `docker compose up --build --detach --wait`. The service is away for a few seconds; answers
   that are being written have 20 seconds to finish.
2. Run `python3 scripts/check_stack.py` and look at the dashboard.
3. To go back, check out the noted commit and run the same command. The usage records stay.

### When something is wrong

| What you see | Where to look |
|---|---|
| `GET /health` says 503 | The usage database cannot be read: is the volume full or read-only? No question is answered in this state |
| Alert `ProviderAccountRejected` | The key of Claude is missing, wrong or over its limit, or the local model was not downloaded (`docker compose logs ollama-pull`) |
| Every answer has `fallback_used` | Claude cannot be reached or refuses the key; the panel "Failed calls to a model" has the reason |
| Alert `UsageRecordsLost` | The log lines with `"alert": "usage_record_failed"` hold the cost that is missing |
| No traces | `GET /health` says whether tracing is on; the log says when a key is missing or Langfuse does not answer |

FR-47 asks for a pipeline that deploys every merge to `main`. It does not exist here, on the
decision of the owner of this repository; who deploys the whole system, and where, is open
([contracts.md](contracts.md), section 8).
