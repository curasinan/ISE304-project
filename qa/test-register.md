# Test register

Last updated 2026-12-28. This register gives every automated test one ID and links it to its requirement, use case and flow (Requirements Specification, Section 3.4) and to the file that holds it. The IDs are the ones used in the Test Specification. A test keeps its ID from planning to execution, and a changed test name does not change the ID.

Status values: **Passed**, **Failed**, **Blocked**, **Not run**. A test that is written but has not been run is **Not run**. The runs are listed at the end of this file (RUN-##).

## Black box tests - end-to-end through the web client (mock API)

| Test ID | Requirement | Use case and flow | Checks | Location | Status |
|---|---|---|---|---|---|
| BB-01 | FR-02, FR-17, FR-44 | UC-01 main flow, steps 4-6 | A coach logs in and reaches the start page | `e2e/tests/sign-in.spec.ts` | Passed |
| BB-02 | FR-02, FR-44 | UC-01 E2 | Wrong credentials give one general message | `e2e/tests/sign-in.spec.ts` | Passed |
| BB-03 | FR-04 | UC-01 post-condition | A visitor without a session is sent to the login page | `e2e/tests/sign-in.spec.ts` | Passed |
| BB-04 | FR-01, FR-05 | UC-01 main flow, steps 1-4 and 6 | A new user registers, logs in and sees the option to create a team | `e2e/tests/register-and-team.spec.ts` | Passed |
| BB-05 | FR-01 | UC-01 E1 | A duplicate e-mail address is refused | `e2e/tests/register-and-team.spec.ts` | Passed |

## Black box tests - end-to-end through the web client: match metrics and AI analyst (mock API)

They run in a browser against the web client with its mock API (`e2e/tests/metrics-and-assistant.spec.ts`). The prepared answers of the mock assistant take the place of the language model; a word such as `#quota` in a question makes the mock answer with that error.

| Test ID | Requirement | Use case and flow | Checks | Status |
|---|---|---|---|---|
| BB-47 | FR-10, FR-17 | UC-06 main flow, step 1 | A coach opens a match from the match list and sees both teams, the score and the five tabs | Passed |
| BB-48 | FR-16, FR-18, FR-19 | UC-08 main flow, steps 1-3 | The Shots tab shows the shot map with one marker for every shot, and the team totals of xG, shots and goals; the goals equal the score | Passed |
| BB-49 | FR-18 | UC-08 main flow, steps 4-5 | Choosing a team updates the totals | Passed |
| BB-50 | FR-18 | UC-08 main flow, steps 6-7 | The Heatmaps tab draws the heatmap of a team and shows its caption with the number of events | Passed |
| BB-51 | FR-04 | UC-06 A2 is not built (the page says that the own statistics of a player are not available yet) | A player sees only the overview tab and has no link to the AI analyst; the test proves FR-04 only | Passed |
| BB-52 | FR-24, FR-25, FR-27 | UC-11 main flow, steps 1 and 6 (steps 2-5 run only in the real service) | A question about pressing gets an answer with the table of the statistics used (PPDA of both teams) | Passed |
| BB-53 | FR-27 | UC-11 main flow, step 1 | The link on a match opens the analyst with this match chosen | Passed |
| BB-54 | FR-27 | UC-11 main flow, step 7 | A second question in the same session gets its own answer (the test looks for words that only the answer has) | Passed |
| BB-55 | FR-26 | UC-11 A2 | A question without data is answered with the missing data; no table, no number | Passed |
| BB-56 | FR-37 | UC-11 E1 | A used-up quota is shown and blocks new questions | Passed |
| BB-57 | FR-35 | UC-11 E2 | When all models fail there is an error message and no answer | Passed |
| BB-58 | FR-04 | UC-11 pre-condition | The menu of a player holds only Team, Matches and Reports | Passed |

Not covered: UC-06 steps 4-6 (player table and views for team and player), and the import of a match in a browser against the real backend (BB-66 to BB-71 use the mock API). UC-08 A1 (no shots for the filter) is checked by the component test in `frontend/src/pages/matches/matches.test.tsx`, not in a browser.

## Black box tests - end-to-end through the web client: reports and team (mock API)

They run in a browser against the web client with its mock API (`e2e/tests/reports-and-team.spec.ts`). The mock holds two prepared reports, a post-match report that is shared with the players and a scouting report that is not.

| Test ID | Requirement | Use case and flow | Checks | Status |
|---|---|---|---|---|
| BB-59 | FR-28 | UC-12 main flow | A coach generates a post-match report and the list of reports grows by one | Passed |
| BB-60 | FR-29, FR-04 | UC-12 alternative flow | An analyst can make scouting reports only: there is no choice of report type, and no share switch and no delete button | Passed |
| BB-61 | FR-30 | UC-12 main flow | A coach downloads a report; the file has a name that ends with `.pdf` and starts with `%PDF-` (the content of the PDF is not read in the browser) | Passed |
| BB-62 | FR-31, FR-04 | UC-12 | A player sees only the shared report; after the coach shares the scouting report, the player sees both | Passed |
| BB-63 | none (no numbered requirement for deleting a report) | UC-12 | A coach deletes a report after confirming and the list of reports shrinks by one | Passed |
| BB-64 | FR-05 | UC-03 main flow | A coach opens the team page, invites a new person and the invitation is listed as pending | Passed |
| BB-65 | FR-04 | UC-03 alternative flow | A player sees the note that only a coach can invite, change roles and link players, and has no invitation button and no button for a new season (the test does not try the role change or the link of a player) | Passed |

## Black box tests - end-to-end through the web client: import (mock API)

They run in a browser against the web client with its mock API (`e2e/tests/import.spec.ts`). The mock lists invented matches, a job goes one step further each time the list of jobs is read, and it holds one failed job that can be started again.

| Test ID | Requirement | Use case and flow | Checks | Status |
|---|---|---|---|---|
| BB-66 | FR-06 | UC-04 main flow | A coach chooses a match of an open dataset and starts the import; the job reaches Succeeded and the match opens | Passed |
| BB-67 | FR-06 | UC-04 main flow, step 3 | A source without dates (Metrica) asks for the date of the match before the import starts | Passed |
| BB-68 | FR-07 | UC-05 main flow, steps 1-4 | A coach uploads a correct CSV file with the data of the match and its job is listed | Passed |
| BB-69 | FR-07 | UC-05 A1 | A file with mistakes is rejected; the rows and fields of the mistakes are listed and no job is made (the list of jobs is loaded anew to check this) | Passed |
| BB-70 | FR-08 | UC-04 E1 | A failed import shows its reason and can be started again; it then succeeds | Passed |
| BB-71 | FR-04 | UC-04 E2 (page level) | A player has no link to the import page and is refused when opening its address | Passed |

## Black box tests - API contract (real backend)

These tests run when `API_URL` is set and are skipped otherwise. The pipeline sets it in the job "API contract tests (real backend, PostgreSQL)": it applies the migrations, loads the demo data, starts the backend and runs the tests. They check the endpoints listed in `frontend/README.md`, section "API contract". The contract fixes the success statuses (201, 202, 204), the error body (`code`, `message`, and `field` when one input is wrong) and 401 for a missing or invalid token. For other errors the tests require a client error status (4xx).

| Test ID | Requirement | Use case and flow | Equivalence class or check | Location | Status |
|---|---|---|---|---|---|
| BB-06 | FR-01 | UC-01 main flow, steps 1-3 | Valid registration | `e2e/tests/api-contract.spec.ts` | Passed |
| BB-07 | FR-01 | UC-01 E1 | E-mail already in use, field `email` | same | Passed |
| BB-08 | FR-01 | UC-01 E1 | E-mail with invalid format, field `email` | same | Passed |
| BB-09 | FR-01 | UC-01 E1 | Password with 7 characters, field `password` | same | Passed |
| BB-10 | FR-01 | UC-01 E1 | Password without a digit, field `password` | same | Passed |
| BB-11 | FR-01 | UC-01 E1 | Password without a letter, field `password` | same | Passed |
| BB-12 | FR-01 | UC-01 main flow, step 2 | Boundary: password with exactly 8 characters, letter and digit is accepted | same | Passed |
| BB-13 | FR-02 | UC-01 main flow, step 5 | Valid credentials return a bearer token | same | Passed |
| BB-14 | FR-02 | UC-01 main flow, step 6 | The token returns the own account with no team | same | Passed |
| BB-15 | FR-02 | UC-01 E2 | Wrong password and unknown e-mail get the same refusal | same | Passed |
| BB-16 | FR-02 | UC-01 post-condition | No token gives 401 | same | Passed |
| BB-17 | FR-02 | UC-01 post-condition | Invalid token gives 401 | same | Passed |
| BB-18 | FR-03 | UC-02 main flow, steps 1-3 | Known e-mail is accepted (202) | same | Passed |
| BB-19 | FR-03 | UC-02 A1 | Unknown e-mail gets the same answer as a known one | same | Passed |
| BB-20 | FR-03 | UC-02 E1 | A reset link that does not exist is refused | same | Passed |
| BB-21 | FR-05 | UC-03 main flow, steps 1-2 | A registered user creates a team and becomes its coach | same | Passed |
| BB-22 | FR-05 | UC-03 post-condition | The new team is listed in the memberships | same | Passed |
| BB-23 | FR-04 | UC-03 pre-condition | Creating a team without a token gives 401 | same | Passed |
| BB-24 | FR-05 | UC-03 E2 | An invitation that does not exist is refused | same | Passed |
| BB-25 | FR-04 | UC-03 pre-condition | Accepting an invitation without a token gives 401 | same | Passed |
| BB-26 | FR-05 | UC-03 E2 | Accepting an invitation that does not exist is refused | same | Passed |

## Unit tests

The web client has unit and component tests (Vitest and React Testing Library) in these files. Each test case will get one `UNIT-##` ID when the list is fixed.

| Source | Test file | Test IDs |
|---|---|---|
| Validation rules | `frontend/src/auth/validation.test.ts` | to be assigned |
| Login page | `frontend/src/pages/auth/login.test.tsx` | to be assigned |
| Registration page | `frontend/src/pages/auth/register.test.tsx` | to be assigned |
| Password reset page | `frontend/src/pages/auth/resetPassword.test.tsx` | to be assigned |
| Application routing | `frontend/src/App.test.tsx` | to be assigned |
| Administration pages | `frontend/src/pages/admin/admin.test.tsx`, `format.test.ts` | to be assigned |
| AI analyst page | `frontend/src/pages/analyst/analyst.test.tsx` | to be assigned |
| Match pages | `frontend/src/pages/matches/matches.test.tsx`, `overview.test.tsx`, `passing.test.tsx` | to be assigned |
| Import page | `frontend/src/pages/import/import.test.tsx` | to be assigned |
| Reports page | `frontend/src/pages/reports/reports.test.tsx` | to be assigned |
| Team page | `frontend/src/pages/team/team.test.tsx` | to be assigned |
| Scouting page | `frontend/src/pages/scouting/scouting.test.tsx` | to be assigned |
| Pitch geometry | `frontend/src/components/pitch/geometry.test.ts` | to be assigned |

The backend has its own pytest tests (`backend/tests/`, SQLite in memory; the same tests run on PostgreSQL with `TEST_DATABASE_URL`). Each function gets a `UNIT-##` or `IT-##` ID when the list is fixed. The ones that carry the access, password and report requirements:

| Test file | Subject | Examples |
|---|---|---|
| `test_auth.py` | Registration, login, tokens, password reset | `test_registration_stores_only_a_salted_hash`, `test_password_rule`, `test_tokens_that_are_refused`, `test_reset_works_once_and_ends_old_sessions`, `test_expired_reset_link`, `test_the_reset_token_is_stored_as_a_hash`, `test_deactivation_ends_the_session_and_the_login` |
| `test_teams.py` | Teams, invitations, roles, linking a player | `test_only_the_coach_manages_the_team`, `test_a_team_is_invisible_to_others`, `test_expired_cancelled_and_replaced_invitations`, `test_linking_a_player_account` |
| `test_matches.py` | Matches, shots, heatmap, pass network, metrics | `test_views_are_for_staff_of_the_team`, `test_only_the_coach_deletes_a_match_and_all_that_belongs_to_it`, `test_metrics_are_stored_until_the_match_data_change` |
| `test_metrics.py` | Metrics from events with hand-computed fixtures | `test_ppda_counts_both_sides_in_the_same_zone`, `test_field_tilt`, `test_players_add_up_to_the_team` |
| `test_reports.py` | Match and scouting reports, PDF, sharing | `test_every_number_in_the_text_is_a_computed_value`, `test_matches_of_another_team_are_not_used`, `test_only_shared_reports_reach_the_players` |
| `test_scouting.py` | Search for players, similar players, roles | `test_who_may_search`, `test_players_of_other_teams_are_never_returned`, `test_too_few_minutes` |
| `test_season_summary.py` | Player summary of a season | `test_a_season_is_the_sum_of_its_matches`, `test_who_may_see_a_season` |
| `test_admin.py` | Administration, quota, AI use | `test_everybody_else_is_refused`, `test_quota`, `test_an_invalid_quota_keeps_the_old_one`, `test_ai_use_of_a_month` |
| `test_app.py` | Health, error format, settings, mail | `test_health`, `test_an_unexpected_error_shows_no_details` |

The data and model package has tests in `backend/tests/ml/` (loaders for the open data sets, the upload template, tracking, metrics, xG). Tests that read the open data sets through the network are marked `network`; they run on request (`pytest -m network`).

The AI layer has its own unit and integration tests in the root `tests/` folder. Its scenario catalog (`tests/scenarios.toml`) gives each behavior a scenario ID, and a test belongs to a scenario through its name (`test_gw01_...` belongs to GW-01). Those scenario IDs and test names stay as they are. The table maps each scenario family to the Test Specification groups and the IDs of the tests are listed below.

| Scenario family | Scenario IDs | Subject | Level | Test IDs |
|---|---|---|---|---|
| Gateway | GW-01 to GW-17 | Routing, fallback, cost, quota, usage records | UNIT, IT | see `docs/test-specification-ai-layer.md` |
| Analyst assistant | AS-01 to AS-19 | Metric query tools, number check, refusal, endpoint | UNIT, IT | see `docs/test-specification-ai-layer.md` |
| Evaluation | EV-01 to EV-11 | Question sets, grading, cost cap, runner | IT, CI | see `docs/test-specification-ai-layer.md` |
| Observability and deployment | OB-01 to OB-10 | Health, metrics, tracing, containers, monitoring | IT, System | see `docs/test-specification-ai-layer.md` |
| Runs against the real service | E2E-01 to E2E-03 | Real model, unreachable model, quota used up (recorded runs, not pytest) | System | see `docs/test-specification-ai-layer.md` |
| Test reporting | TR-01 to TR-18 | The generator of the test result report | UNIT | none (tooling), `docs/test-specification-ai-layer.md` |

The team IDs of the AI layer are `IT-01` to `IT-11`, `BB-27` to `BB-46`, `UNIT-01` to `UNIT-19`, `SEC-01` to `SEC-08`, `PERF-01` and `LOAD-01`; the table in `docs/test-specification-ai-layer.md` maps each scenario to its ID. The unit tests of the web client continue from `UNIT-20`.

## Runs

| Run | Date | Tests | Environment | Result |
|---|---|---|---|---|
| RUN-01 | 2026-12-27 | BB-06 to BB-26 (API contract) | Backend of `main` (commit `cd6124f`) with migrations and demo data, PostgreSQL 16, `API_URL=http://localhost:8000` | 21 passed, 0 failed |
| RUN-02 | 2026-12-27 | BB-06 to BB-26 (API contract) | Job "API contract tests (real backend, PostgreSQL)" on GitHub Actions, service container `postgres:18.7-alpine` (pull request 18) | 21 passed, 0 failed |
| RUN-03 | 2026-12-27 | BB-01 to BB-05 and BB-47 to BB-58 | Playwright with Chrome on Linux, web client with the mock API, repeated runs of the whole suite | 17 passed, 0 failed; BB-04 failed once in 25 runs before its wait for the login page was added, 0 in 25 after. After the review of pull request 20 (stricter BB-48, BB-50, BB-53, BB-54, BB-58): the 12 tests BB-47 to BB-58 three times in a row, 36 passed, 0 failed |
| RUN-04 | 2026-12-27 | Security scans of the pipeline | Job "Security scans" on GitHub Actions (pull request 18): gitleaks on the commits of the pull request, pip-audit of the 22 packages listed in `backend/requirements.txt` (not their own dependencies), npm audit of `frontend` and `e2e`; `uv.lock` and `evals/package-lock.json` of the AI layer are not scanned | No leaks found; no known vulnerabilities |
| RUN-05 | 2026-12-27 | BB-01 to BB-05 and BB-47 to BB-58 | Job "End-to-end tests (Playwright)" on GitHub Actions (pull request 20) | Job passed |
| RUN-06 | 2026-12-27 | Known vulnerabilities in the packages of the AI layer (NFR-01) | Job "Dependency audit (AI layer)" on GitHub Actions (pull request 21): `uv audit` of `uv.lock` and `npm audit` of `evals/package-lock.json` | Job passed; all 10 checks of the pull request green |
| RUN-07 | 2026-12-28 | BB-59 to BB-65 and the whole end-to-end suite | Playwright with Chrome on Linux, web client with the mock API; the 7 tests three times in a row, then BB-01 to BB-05 and BB-47 to BB-65 together | 21 passed, 0 failed; whole suite 24 passed, 0 failed. With the mock changed on purpose to show unshared reports to players, BB-62 failed; the change was then reverted |
| RUN-08 | 2026-12-28 | BB-01 to BB-05 and BB-47 to BB-65 | Job "End-to-end tests (Playwright)" on GitHub Actions (pull request 30) | Job passed; all 10 checks of the pull request green |
| RUN-09 | 2026-12-28 | BB-66 to BB-71 and the whole end-to-end suite | Playwright with Chrome on Linux, web client with the mock API; the 6 tests three times in a row after the correction of BB-69, and the whole suite BB-01 to BB-05 and BB-47 to BB-71 before it | 18 passed, 0 failed; whole suite 30 passed, 0 failed. With the mock changed on purpose (any file accepted, a rejected file that still makes a job, no retry, the import link shown to players) BB-69, BB-70 and BB-71 failed; the changes were then reverted |
| RUN-10 | 2026-12-28 | BB-01 to BB-05 and BB-47 to BB-71 | Job "End-to-end tests (Playwright)" on GitHub Actions (pull request 34, after the correction of BB-69, BB-67 and BB-71) | Job passed; all 10 checks of the pull request green |
| RUN-11 | 2026-12-29 | The whole suite on the merged state of pull requests 36 to 42 | `main` at `6bb1371`, run on one computer: web client (tsc, oxlint, build, Vitest), backend (pytest on SQLite, coverage gate 80 %, ruff), AI layer (pytest, ruff) and Playwright with Chrome (web client with the mock API) | Web client: 279 passed. Backend: 334 passed, coverage 97.83 %, 15 deselected by the default marker. AI layer: 2045 passed, 21 skipped (3 because promptfoo is not installed, 18 PostgreSQL tests of the usage store because TEST_POSTGRES_URL is not set; both run in the pipeline), 1 deselected by hand (the IPv6 case of `test_no_network.py`: this computer has no IPv6; it passes in the pipeline). End-to-end: 30 passed, 21 skipped (the API contract tests of `api-contract.spec.ts`, which need a real backend and are skipped while API_URL is not set; they run in the pipeline). tsc, oxlint, build and ruff clean |
| RUN-12 | 2026-12-29 | FR-47, NFR-16 and FR-12 on the public site | By hand in Chrome on the public address, signed in as the coach of the demo team (the password is not recorded here); the job "AI layer (deployment)" of GitHub Actions after the merge of pull request 45 (`c675b8e`, 56 seconds, https://github.com/curasinan/ISE304-project/actions/runs/52482714987) and after the merge of pull request 44 (`92105f5`, 1 minute 27 seconds, https://github.com/curasinan/ISE304-project/actions/runs/52487170140) | Both jobs passed. Sign-in worked; a match page opened; the player summary changed to "Season 2026/27" (2 matches, 180 minutes per player); the import of Argentina - Canada (StatsBomb) ended with Succeeded; one question to the AI analyst was answered with the statistics used, and its numbers equal those of the match page |
