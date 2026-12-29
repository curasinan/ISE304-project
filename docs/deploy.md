# Running and deploying TacticLens

The first part is about one computer: everything starts with one command. The second part
lists the steps for a server in a cloud. Since 2026-12-29 one server runs with them, for the demo,
and the workflow `ai-deploy.yml` deploys `main` to it ("The server of the demo", at the end).

## On one computer

You need Docker Engine 25 and Compose 2.24 or newer, about 20 GB of free disk space, and 8 GB of
free memory for the local model.

```bash
(umask 077; set -C; python3 -c "import secrets as s; print('JWT_SECRET=' + s.token_urlsafe(48)); print('DEMO_PASSWORD=' + s.token_urlsafe(12) + '-1a')" > backend/.env)
```

```bash
docker compose up --build --detach
```

The first line makes the file with the two secrets of the backend, and refuses to replace one
that is there. `DEMO_PASSWORD` in it is the password of the demo accounts; for the coach the
e-mail address is `murat.kaya@itu.edu.tr`, and `backend/app/seed.py` has the others. Everything
starts without that file too: then there are no demo accounts, and a new start of the backend
ends every login.

The first start downloads the images (about 4 GB, most of it Ollama), the packages of the web
client and of the backend, and the local model (about 4.9 GB). The service does not wait for the
model; until it is there, only the fallback to the local model fails. A later `docker compose up`
without `--build` needs no internet, and starts the images that were built before: after a change
of the code it needs `--build`.

| Container | Address | What it is |
|---|---|---|
| `frontend` | <http://localhost:8180> | The web client; behind `/assistant/` the AI service, and behind `/api/` the backend |
| `backend` | not published | Accounts, teams, matches, metrics, reports. Before it answers, it makes its tables, loads the demo data once, and makes a sample report while the demo team has none |
| `db` | `localhost:15432` | PostgreSQL, with the usage records of the AI service too; database, user: `tacticlens`, password: `tacticlens-local` |
| `worker` | not published | Does the import jobs, two at a time: matches from open data, which it downloads, and uploaded files. The lists of these matches are downloaded by `backend` |
| `redis` | `localhost:16379` | The queue of the import jobs |
| `ai` | <http://localhost:8100/docs> | The AI service: `POST /assistant/ask`, `GET /health`, `GET /metrics` |
| `grafana` | <http://localhost:3100> | The dashboards "TacticLens application" (opens first) and "TacticLens AI layer"; no login, nothing can be changed |
| `prometheus` | <http://localhost:9190/alerts> | The numbers of the last 30 days, and the alerts |
| `ollama` | not published | The local model, `llama3.1:8b` |
| `ollama-pull` | – | Downloads the model once and ends |

All ports are open on this computer only (`127.0.0.1`). When one of them is taken, set
`TACTICLENS_WEB_PORT`, `TACTICLENS_DB_PORT`, `TACTICLENS_REDIS_PORT`, `TACTICLENS_AI_PORT`,
`TACTICLENS_GRAFANA_PORT` or `TACTICLENS_PROMETHEUS_PORT` in the shell or in `.env`.

`TACTICLENS_SAMPLE_API=true` in the shell or in `.env`, and a new `docker compose up --build`,
make an image of the web client that asks no service at all: it has sample accounts, matches
and prepared answers inside (`frontend/README.md`).

The page "Monitoring" of the admin panel (pull request 11) links to Grafana at
`http://localhost:3100`, or at the port of `TACTICLENS_GRAFANA_PORT`, and to Langfuse when its
keys are in `.env`. These addresses, too, are built into the image. On a server the link to
Grafana works only for somebody who has opened the tunnel of the section below.

What to put into `.env` (every name is explained in `.env.example`; the file is optional):

| Variable | Without it |
|---|---|
| `ANTHROPIC_API_KEY` | The local model answers every question, marked with `fallback_used`. With it, a question costs about two cents |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | No traces |

What to put into `backend/.env` (`backend/.env.example` has all names):

| Variable | Without it |
|---|---|
| `JWT_SECRET`, at least 32 characters | A new one at every start of the backend, so everybody has to log in again |
| `DEMO_PASSWORD`, at least 8 characters with a letter and a number | No demo data and no sample report. To load them later, add it and run `docker compose up --detach` again. It counts when they are loaded for the first time; a later change does nothing |
| `SMTP_HOST` and the other `SMTP_` names | No e-mail is sent, so nobody gets an invitation or a link for a new password |

Put a value with a `$` in single quotes, or Docker Compose takes what follows for the name of a
variable. `backend/.env.example` is for a start without containers: its `LOG_EMAIL_LINKS=true`
writes the links of invitations and new passwords, with their tokens, into the log. Leave it out on
a server.

The AI service does not get the second file, and the backend does not get the first one. The
addresses of the database and of the web client come from `docker-compose.yml`, also when
`backend/.env` names others for a start without containers.

Check that everything works, without a model call:

```bash
uv run python scripts/check_stack.py
```

After the first start it says FAILED for `ollama-pull` until the model has been downloaded.
(Do not add `--wait` to `docker compose up`: it takes a container that has done its work and
ended, as `ollama-pull` does, for an error.)

Stop it. The database with the usage records, the queue, the model and the numbers of
Prometheus stay in volumes:

```bash
docker compose down
```

`docker compose down --volumes` deletes them as well, the whole database and the usage
records of the month included: the quotas then start at zero.

Until 2026-12-27 the AI service kept the usage records in a file of its own, in the volume
`tacticlens-ai_usage`. Nothing reads or deletes that volume now, and its records were not
copied: the spend of December starts at zero in the new place.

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

**Keys.** `docker compose config` and `docker inspect` print the values of `.env` and
`backend/.env`. Do not paste their output anywhere. The images hold neither file:
`.dockerignore` lets only named files into the build of the AI service, and
`backend/.dockerignore` leaves `.env` out.

## Monitoring

**Dashboards and alerts** (FR-48, NFR-18). Grafana has two dashboards, with a link from each to
the other:

- **TacticLens application**: whether the backend and the AI service are up, and the requests,
  the errors and the times of the backend, for each address of its API. One panel is the time in
  which 95 % of the requests for the metrics of a match are answered; NFR-04 allows one second.
- **TacticLens AI layer**: questions, answer times, model calls, tokens and cost.

The alerts are in `ops/prometheus/alerts.yml`; Prometheus evaluates them and the dashboards list
those that fire. Three are about the backend: `BackendDown`, `BackendRequestsFail` (more than 5 %
of the requests of 15 minutes, and at least three, end with a server error) and `MatchMetricsSlow` (NFR-04). Nothing
sends a message: for that, add an Alertmanager to `docker-compose.yml` and name it in
`ops/prometheus/prometheus.yml`.

The numbers of the backend are counted by `ops/backend/monitored.py`, which stands around the
application in the container and changes nothing in `backend/`. They are at `/metrics` of the
container, which the web client does not pass on. A request is counted under the pattern of its
address (`/api/matches/{match_id}`), so no ID and no token of an invitation gets there.

The counters start at zero when a service starts. The cost of the month does not: it is
read from the usage records.

**After a change of a file in `ops/`:** Prometheus reads its files again by itself, and Grafana
the dashboards, both within a minute. A change of the data source needs
`docker compose restart grafana`, and one in `ops/backend/` needs `docker compose restart backend`.

**Sample report** (FR-49). `ops/backend/sample_report.py` asks the backend for a report about the
match ITU Football against Kadıköy United, as the demo coach, and shares it with the players. It
does so only while the team has no report. When it fails, the backend starts without the report,
and the log of `backend` says why.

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

A single virtual machine is enough. The AI service keeps in memory what the questions in flight
hold of a quota, and its counters. So **one process** of it is the limit: with a second one, the
two would not see each other's questions ([contracts.md](contracts.md), section 2).

### Before the first deployment

The system must not be reachable from the internet before the first point is settled:

1. **Accounts.** Everybody can read the e-mail addresses of the demo accounts in this
   repository, and one of them is the administrator. Leave `DEMO_PASSWORD` out, or give it a
   value as strong as a key. With the demo accounts, leave the `SMTP_` names out too: a link for a
   new password would go to their addresses, and three of them are at a real mail domain.
2. **Budget.** Create an API key for this deployment alone and give it a monthly spend limit
   in the Claude Console. The limit in `config/models.toml` is 45 US dollars a month for all
   teams together and can be passed when many requests arrive in the same moment.
   Registration is open: everybody who finds the address can make an account and teams, and
   each team may spend 5 US dollars a month, up to the 45 for all teams together. When they are
   used up, no team gets an answer, the demo team too, and a server without the local model has
   no fallback. For a demo, give the address to nobody but the audience, and look at the panel
   of the cost before it.
3. **Personal data.** Decide with the team whether questions and answers may be sent to
   Langfuse, or set `TACTICLENS_TRACE_CONTENT=false`.

### Steps

1. Create a virtual machine with Docker. With the local model it needs at least 4 processor
   cores, 16 GB of memory and 40 GB of disk; a machine with a GPU answers much faster in the
   fallback. Without the local model, 2 cores and 4 GB are enough; there is no fallback then.
   (These sizes are estimates, not measurements.)
2. Open only the ports 22 (SSH), 80 and 443 in the firewall of the provider. Without the
   pipeline below, open 22 for your own address only. The pipeline needs it open for every
   address, because the runners of GitHub have no fixed one: then the server has to allow keys
   only and no passwords (`PasswordAuthentication no`).
3. Copy the repository to the machine at a commit whose workflows have passed.
4. Create `.env` and `backend/.env` on the machine and make them readable for their owner only
   (`chmod 600 .env backend/.env`). Never copy the files of a developer.
   - `.env`: `LANGFUSE_TRACING_ENVIRONMENT=production`, `TACTICLENS_WEB_URL` with the public
     address, which the links in the e-mails need: `https://` and a name, with no path and no
     `/` at the end (an IP address gets no certificate), and a
     `TACTICLENS_DB_PASSWORD` of its own, long and of letters and digits only, because it is a
     part of the address of the database. PostgreSQL reads it only when it makes a new
     database: set it before the first start.
   - `backend/.env`: a `JWT_SECRET` of its own and the mail server.
5. Start with `sh scripts/deploy.sh <commit>`; the commit is the one of step 3 and has to be on
   `main`. It starts everything but the local model, with Caddy in front
   (`docker-compose.cloud.yml`), and runs `python3 scripts/check_stack.py --without-ollama`,
   which waits up to 90 seconds for the containers. The script does not ask the public
   address. Do that from your own computer: `python3 scripts/check_public.py https://<name>`.
   On a machine for the local model, run
   `docker compose -f docker-compose.yml -f docker-compose.cloud.yml up --build --detach` and
   `python3 scripts/check_stack.py` in its place.
6. The reverse proxy with TLS is the container `caddy`. It gets the certificate when it
   starts, so the name in `TACTICLENS_WEB_URL` has to lead to the server by then.
   `ops/caddy/Caddyfile` passes everything on to the container `frontend` and **nothing to any
   other port**. Another proxy in its place has to keep to the same points:
   - `/metrics` of the AI service tells everybody the cost and the traffic; `frontend` does
     not pass it on;
   - let the proxy take uploads of at least 60 MB;
   - `/metrics` of the backend is not passed on either: it tells everybody the traffic;
   - Grafana and Prometheus have no login. Look at them through an SSH tunnel:
     `ssh -L 3100:127.0.0.1:3100 -L 9190:127.0.0.1:9190 <machine>`;
   - set the time limit of the proxy to 15 minutes. One question makes several model calls, and
     with Claude away and a slow local model it can take almost 14 minutes
     ([contracts.md](contracts.md), section 5). A shorter limit cuts off answers that the
     service is still going to give.
7. Back up the database every day. The copy is made while everything runs, and holds the usage
   records too:

   ```bash
   docker compose exec -T db pg_dump -U tacticlens -Fc tacticlens > tacticlens-backup.dump
   ```

### A new version, and the way back

On a server that was started with `scripts/deploy.sh`:

1. Note the commit that runs now (`git rev-parse HEAD`; the script also prints it as "before").
2. Run `sh scripts/deploy.sh <new commit>`. It builds and starts the containers, starts
   `backend`, `grafana` and `caddy` again, because Docker does not notice that the files in
   `ops/` have changed, and runs the checks. The service is away for a few seconds; answers
   that are being written have 20 seconds to finish. The backend changes its tables when it
   starts.
3. Look at the dashboards.
4. To go back, remove the variable `DEPLOY_HOST` first, or the next merge deploys the newest
   commit again. Then run `sh scripts/deploy.sh <noted commit>`. The usage records stay. When
   the newer version has changed the tables, take the backup from before it as well. The script
   refuses a commit from before these files existed: it has no `docker-compose.cloud.yml`. For
   an older state of the application, revert on `main` and deploy that.

On one computer, without Caddy, the same by hand: get the new commit, `docker compose up --build
--detach`, `docker compose restart backend grafana`, `python3 scripts/check_stack.py`.

### When something is wrong

On a server, write `-f docker-compose.yml -f docker-compose.cloud.yml` after `docker compose` in
every command that names `caddy`, and for `down`: without it Docker does not know that container.

| What you see | Where to look |
|---|---|
| The browser warns about the certificate, or `check_public.py` says FAILED for https | `docker compose -f docker-compose.yml -f docker-compose.cloud.yml logs caddy`: the name does not lead to this server yet, port 80 or 443 is closed, or the authority has refused (too many tries). Caddy tries again by itself |
| `Permission denied` or `not readable` in the logs of `frontend`, `ai`, `prometheus` or `grafana`, or `No 'script_location' key found` or `Could not import module "monitored"` in the log of `backend` | The repository was cloned with very strict file permissions (umask 077). `chmod -R a+rX backend config frontend ops`, then `chmod 600 backend/.env` if you have that file, then `docker compose up --build` |
| The web client says "This service is not available at the moment." | The container of that service is not running, or it did not answer in time: `docker compose ps`, then the logs of `frontend` and of the service |
| Every question ends with `auth_unavailable` | The AI service gets no answer from the backend: `docker compose ps`, then the logs of `backend` |
| The container `backend` starts again and again, and `ai` waits for it | Its log names the reason: a `JWT_SECRET` of less than 32 characters, a `DEMO_PASSWORD` that breaks the rule above, a `TACTICLENS_DB_PASSWORD` that was changed after the first start, or somebody has registered with the address of a demo account before the demo data were loaded (take `DEMO_PASSWORD` out again) |
| An import stays `queued`, or starts with `queue_unavailable` | `docker compose ps`: are `worker` and `redis` healthy? Then the logs of `worker`. A job that was running when its container was killed goes on after about ten minutes. While `db` is away, the jobs wait and are tried again every 15 seconds |
| `source_unavailable`, or an import fails with "The data source could not be reached." | This computer has no way to the internet, or the source is down. The first comes from `backend`, which reads the list of matches, the second from `worker`, which reads the match; the reason is in the log of that container. The import of a file needs no internet |
| `GET /health` says 503, alert `UsageStoreDown` | PostgreSQL cannot be read or written, or the backend has not made its tables: the logs of `db` and `backend`, and is the disk full? No question is answered in this state. It gets better by itself |
| Alert `ProviderAccountRejected` | The key of Claude is missing or wrong, or the local model was not downloaded (`docker compose logs ollama-pull`) |
| Every question ends with `provider_rejected`, and the panel "Failed calls to a model" shows `bad_request` | The credit or the spend limit of the key is probably used up. Anthropic reports that like a malformed request, so the local model does not take over ([contracts.md](contracts.md), section 4). Look at the Claude Console |
| Every answer has `fallback_used` | Claude cannot be reached or refuses the key; the panel "Failed calls to a model" has the reason |
| Alert `UsageRecordsLost` | The log lines with `"alert": "usage_record_failed"` hold the cost that is missing |
| `ai-deploy.yml` ends with `error in libcrypto` and `Permission denied (publickey)` | The secret `DEPLOY_SSH_KEY` is not the whole private key: enter the file again, with its first and last line and the line break at the end |
| No traces | `GET /health` says whether tracing is on; the log says when a key is missing or Langfuse does not answer |

### The pipeline (FR-47)

`.github/workflows/ai-deploy.yml` runs after every push to `main` (a merge is one) and when
somebody starts it by hand on `main`. It does not wait for the other workflows of that commit;
the rule of `main` lets in only pull requests whose required checks have passed. To keep a server as it
is, before a demo for example, remove `DEPLOY_HOST` and set it again afterwards.
Over SSH it calls `scripts/deploy.sh` on the server with the commit, and then it asks the public
address from outside (`scripts/check_public.py`: the certificate, the web client, both services,
no numbers of the services, and http leads to https; it logs in nowhere). It is no required
check, and a pull request never runs it.

The job is skipped until the owner has set `DEPLOY_HOST` in the settings of the repository
("Secrets and variables", "Actions"), and it stops deploying when that variable is removed. Set
the other values first, or the run fails:

| Kind | Name | Value |
|---|---|---|
| Variable | `DEPLOY_HOST` | The name or the address of the server; SSH has to be on port 22 |
| Variable | `DEPLOY_USER` | A user of the server who may run Docker and owns the clone |
| Variable | `DEPLOY_PATH` | The folder of the clone as a full path, such as `/home/deploy/tacticlens`; not with `~` |
| Variable | `DEPLOY_URL` | The public address, the same as `TACTICLENS_WEB_URL` |
| Secret | `DEPLOY_SSH_KEY` | A private key that is made for this alone; the public half is in `~/.ssh/authorized_keys` of that user |
| Secret | `DEPLOY_KNOWN_HOSTS` | All lines that `ssh-keyscan <value of DEPLOY_HOST>` prints, compared with the key that the provider shows |

What to know about it:

- Whoever has the key can run commands on the server as that user, and a user who may run Docker
  is as much as root there. A pull request from a fork never gets the key. Everybody who may
  push a branch to this repository could read it with a workflow of their own, and everybody
  who may merge to `main` runs code on the server.
- The log of a run is public, like the repository: it shows the server, the user and the folder,
  and what Docker prints during the build.
- The script refuses a commit that is not on `main`. When a step or a check fails, the run is
  red and the server stays at the commit it has reached, usually the new one: nothing goes back
  by itself, because the backend may have changed its tables. The way back is above.
- A change of `scripts/deploy.sh` itself works from the next deployment on. Starting an old run
  again in GitHub deploys that old commit.

### The server of the demo

The owner of this repository set it up in the night to 2026-12-29 (local time, UTC+3) with the steps
above: one virtual machine on Azure (Poland Central, 4 cores, 16 GB of memory, 64 GB of disk, Ubuntu
24.04), without the local model, so without a fallback, and without Langfuse and a mail server. Its
address is not written here ("Budget", above). It is there for the demo of 2026-12-30 and is deleted
after it.

| What | When (UTC) | Result |
|---|---|---|
| First deployment, by hand (`6bb1371`) | 2026-12-28, evening | All 22 checks of `check_stack.py --without-ollama` passed on the server, and `check_public.py` passed from outside, with a certificate of Let's Encrypt |
| Trial by the owner | the same evening | Login, the import of one match from StatsBomb and of one from IDSSE, and one question, answered by the primary model without a fallback |
| First run of `ai-deploy.yml`, by hand (`6bb1371`) | 2026-12-28, 22:53 | [Run 52403142366](https://github.com/curasinan/ISE304-project/actions/runs/52403142366): the first attempt failed, because the secret with the key was not entered correctly; the second passed |
| Merge of pull request 45 (`c675b8e`) | 2026-12-29, 08:34:11 to 08:35:07 | [Run 52482714987](https://github.com/curasinan/ISE304-project/actions/runs/52482714987) started by itself and passed. The public address then served the new season view of the player summary, which `6bb1371` does not have |
| Merge of pull request 44 (`92105f5`) | 2026-12-29, 09:03:02 to 09:04:33 | [Run 52487170140](https://github.com/curasinan/ISE304-project/actions/runs/52487170140) started by itself and passed; the clone on the server was at this commit, and `check_public.py` passed again from another computer |
| Merges of the pull requests 46 (`030bb29`) and 43 (`cb40c08`) | 2026-12-29, 09:53 and 10:50 | [Run 52495336619](https://github.com/curasinan/ISE304-project/actions/runs/52495336619) and [run 52504647804](https://github.com/curasinan/ISE304-project/actions/runs/52504647804) started by themselves and passed; after the second, all 22 checks passed on the server |
| Trial by the team | 2026-12-29 | Mehmet: the manual test RUN-12 of `qa/test-register.md`. Asaf, with a new account and the help of Claude: registration, the import of two matches from IDSSE, the season summary and the scouting page work, and the metrics are the same as on Asaf's own computer; the assistant has no team metrics for a match without the user's team (the known limit "Imported matches", `docs/contracts.md`, section 3) |
| The question for the demo | 2026-12-29 | In a team with the name of one of the two sides, "Fortuna Düsseldorf", the assistant answered a question about the pressing in an imported match; its five numbers agree with the match page |

So a merge to `main` updates the public address, and a smoke test follows (FR-47). Not tried on this
server: the way back to an older commit, the backup of the database, and many users at the same time.
