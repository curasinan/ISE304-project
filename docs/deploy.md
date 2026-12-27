# Running and deploying TacticLens

The first part is about one computer: everything starts with one command. The second part
lists the steps for a server in a cloud. **Nothing has been deployed to a cloud**, and no
workflow of this repository deploys anything.

The backend is not in the repository yet. Until it is, the web client shows sample data, and
PostgreSQL and Redis run without a user ([contracts.md](contracts.md), section 8, says what
the backend has to bring).

## On one computer

You need Docker Engine 25 and Compose 2.24 or newer, about 20 GB of free disk space, and 8 GB of
free memory for the local model.

```bash
cp .env.example .env
```

```bash
docker compose up --build --detach
```

The first line is optional: without `.env` everything starts, but no token is accepted, so
nobody can ask a question. The first start downloads the images (about 4 GB, most of it
Ollama), the packages of the web client and the local model (about 4.9 GB). The service does not wait for the model; until it
is there, only the fallback to the local model fails. A later `docker compose up` without
`--build` needs no internet.

| Container | Address | What it is |
|---|---|---|
| `frontend` | <http://localhost:8180> | The web client; behind `/assistant/` the AI service, and behind `/api/` the backend. The sample accounts are in `frontend/src/mocks/db.ts` |
| `db` | `localhost:15432` | PostgreSQL; database, user: `tacticlens`, password: `tacticlens-local` |
| `redis` | `localhost:16379` | The queue of the background jobs |
| `ai` | <http://localhost:8100/docs> | The AI service: `POST /assistant/ask`, `GET /health`, `GET /metrics` |
| `grafana` | <http://localhost:3100> | The dashboard "TacticLens AI layer"; no login, nothing can be changed |
| `prometheus` | <http://localhost:9190/alerts> | The numbers of the last 30 days, and the alerts |
| `ollama` | not published | The local model, `llama3.1:8b` |
| `ollama-pull` | – | Downloads the model once and ends |

All ports are open on this computer only (`127.0.0.1`). When one of them is taken, set
`TACTICLENS_WEB_PORT`, `TACTICLENS_DB_PORT`, `TACTICLENS_REDIS_PORT`, `TACTICLENS_AI_PORT`,
`TACTICLENS_GRAFANA_PORT` or `TACTICLENS_PROMETHEUS_PORT` in the shell or in `.env`.

The sample data of the web client are built into its image. `TACTICLENS_SAMPLE_API=false` in
the shell or in `.env`, and a new `docker compose up --build`, make an image that asks the
backend instead; without a backend, every login then ends with "This service is not available
at the moment."

The page "AI analyst" of the web client (pull request 8) gives prepared answers. To let it ask
the AI service while everything else stays sample data, put these two lines into `.env` and
start again with `docker compose up --build`:

```text
TACTICLENS_SAMPLE_ANSWERS=false
DEV_AUTH_TOKENS={"mock-token-user-murat": {"user_id": "user-murat", "teams": {"team-itu": "coach"}}}
```

Then log in as Murat Kaya, the sample coach. The service knows no other sample account: a
question of one ends with HTTP 401, and the web client then logs that user out. With a key for
Claude, every question costs about two cents. Anybody can guess this token: never use it on a
server.

The page "Monitoring" of the admin panel (pull request 11) links to Grafana at
`http://localhost:3100`, or at the port of `TACTICLENS_GRAFANA_PORT`, and to Langfuse when its
keys are in `.env`. These addresses, too, are built into the image. On a server the link to
Grafana works only for somebody who has opened the tunnel of the section below.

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

After the first start it says FAILED for `ollama-pull` until the model has been downloaded.
(Do not add `--wait` to `docker compose up`: it takes a container that has done its work and
ended, as `ollama-pull` does, for an error.)

Stop it. The database, the queue, the usage records, the model and the numbers of Prometheus
stay in volumes:

```bash
docker compose down
```

`docker compose down --volumes` deletes them as well, the whole database and the usage
records of the month included: the quotas then start at zero.

**The speed of the local model.** Without a GPU, the local model runs on the processor, and
one call may take 120 seconds at most (`config/models.toml`). It uses 4 threads. More are
faster as long as the computer has that many cores free; set `TACTICLENS_OLLAMA_THREADS` in
the shell or in `.env`, and stay well below the number of cores. Measured on a computer with
20 cores that was busy with other work:

| Threads | 4 | 8 | 14 | 20 |
|---|---|---|---|---|
| Tokens written per second | 10 to 14 | 20 to 22 | 14 | 0.3 |

A whole question took 15 to 159 seconds there with 4 threads; the first one is the slowest,
because the model has to be loaded. With an NVIDIA GPU and the NVIDIA Container Toolkit (not
tried yet):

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
to `docker-compose.yml` and name it in `ops/prometheus/prometheus.yml`. Prometheus and
Grafana read their files only when they start: after a change, run
`docker compose restart prometheus grafana`.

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
computed from its text. After a change of the prompt has been merged, or taken back, copy it
to Langfuse, so that traces are linked to its text there:

```bash
uv run python scripts/push_prompt.py
```

A running service looks for the copy once a minute until it has found it.

Editing a prompt in Langfuse changes nothing in the service. That is on purpose: a change
goes through review and evaluation (FR-39).

**Logs.** `docker compose logs --no-log-prefix ai` has one JSON object for each line. A
question leaves one line with the request, user, team and match ID, the outcome and the model,
and never its text.

## In a cloud: the steps

A single virtual machine is enough. The AI service keeps its usage records in a SQLite file and
its counters in memory, so **one process and one machine** is the limit until the team's
PostgreSQL holds the usage records ([contracts.md](contracts.md), section 2).

### Before the first deployment

These points are open. The system must not be reachable from the internet before the first
two are settled:

1. **Login.** `DEV_AUTH_TOKENS` is a stand-in for development. A public service needs the
   check of the backend's JWT ([contracts.md](contracts.md), section 1), and the web client
   has to be built with `TACTICLENS_SAMPLE_API=false`.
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
   (`chmod 600 .env`). Set `LANGFUSE_TRACING_ENVIRONMENT=production`,
   `TACTICLENS_SAMPLE_API=false` and a `TACTICLENS_DB_PASSWORD` of its own, long and of letters
   and digits only, because it is a part of `DATABASE_URL`. PostgreSQL reads it only when it
   makes a new database: set it before the first start. Never copy the `.env` of a developer.
5. Start with `docker compose up --build --detach` and run `python3 scripts/check_stack.py`,
   which waits up to 90 seconds for the containers.
6. Put a reverse proxy with TLS in front (Caddy, nginx, or the load balancer of the
   provider). Pass everything on to `127.0.0.1:8180`, the container `frontend`, and
   **nothing to any other port**:
   - `/metrics` of the AI service tells everybody the cost and the traffic; `frontend` does
     not pass it on;
   - let the proxy take uploads of at least 60 MB;
   - Grafana and Prometheus have no login. Look at them through an SSH tunnel:
     `ssh -L 3100:127.0.0.1:3100 -L 9190:127.0.0.1:9190 <machine>`;
   - set the time limit of the proxy to 15 minutes. One question makes several model calls, and
     with Claude away and a slow local model it can take almost 14 minutes
     ([contracts.md](contracts.md), section 5). A shorter limit cuts off answers that the
     service is still going to give.
7. Back up the database and the usage records every day. The copies are made while everything
   runs:

   ```bash
   docker compose exec -T db pg_dump -U tacticlens -Fc tacticlens > tacticlens-backup.dump
   ```

   ```bash
   docker compose exec ai python -c "import sqlite3; s = sqlite3.connect('/app/data/usage.sqlite3'); t = sqlite3.connect('/app/data/backup.sqlite3'); s.backup(t)"
   ```

   ```bash
   docker compose cp ai:/app/data/backup.sqlite3 ./usage-backup.sqlite3
   ```

### A new version, and the way back

1. Note the commit that runs now, get the new one, and run
   `docker compose up --build --detach`. The service is away for a few seconds; answers
   that are being written have 20 seconds to finish.
2. Run `docker compose restart prometheus grafana`. Docker does not notice that their files
   have changed, and they would go on with the old alerts and the old dashboard source.
3. Run `python3 scripts/check_stack.py` and look at the dashboard.
4. To go back, check out the noted commit and do the same again. The usage records stay.

### When something is wrong

| What you see | Where to look |
|---|---|
| `Permission denied` or `not readable` in the logs of `frontend`, `ai`, `prometheus` or `grafana` | The repository was cloned with very strict file permissions (umask 077). `chmod -R a+rX config frontend ops`, then `docker compose up --build` |
| The web client says "This service is not available at the moment." | The container of that service is not running, or it did not answer in time: `docker compose ps`, then the logs of `frontend` and of the service |
| `GET /health` says 503, alert `UsageStoreDown` | The usage database cannot be read or written: is the disk full, or the volume read-only? No question is answered in this state. It gets better by itself when there is room again |
| Alert `ProviderAccountRejected` | The key of Claude is missing or wrong, or the local model was not downloaded (`docker compose logs ollama-pull`) |
| Every question ends with `provider_rejected`, and the panel "Failed calls to a model" shows `bad_request` | The credit or the spend limit of the key is probably used up. Anthropic reports that like a malformed request, so the local model does not take over ([contracts.md](contracts.md), section 4). Look at the Claude Console |
| Every answer has `fallback_used` | Claude cannot be reached or refuses the key; the panel "Failed calls to a model" has the reason |
| Alert `UsageRecordsLost` | The log lines with `"alert": "usage_record_failed"` hold the cost that is missing |
| No traces | `GET /health` says whether tracing is on; the log says when a key is missing or Langfuse does not answer |

FR-47 asks for a pipeline that deploys every merge to `main`. It does not exist here, on the
decision of the owner of this repository; when and where the system is deployed is open
([contracts.md](contracts.md), section 8).
