# Requirement to test matrix

Last updated 2026-12-28. Every functional requirement of the Requirements Specification, with the way the specification says it is verified, the test level, the tests that exist (IDs from `test-register.md`) and the current state.

Links to the AI layer are made from the scenario titles in `tests/scenarios.toml`; the owner of the AI layer confirms them.

State values: **Written** (tests exist; the register gives the status of each), **Partly written** (some of the verification is still missing), **Planned** (no test yet). A test that exists is not counted as passed until it has been run; see the register. Backend tests are named by their function in `backend/tests/`; they get IDs when the Test Specification fixes the list.

| Requirement | Priority | Verification in the specification | Level | Tests | State |
|---|---|---|---|---|---|
| FR-01 Register | Must | API tests: valid, duplicate and invalid-password registration | BB (API, UI) | BB-04 to BB-12 | Written |
| FR-02 Log in, token | Must | Login success, wrong password, expired token gives 401 | BB (API, UI), IT | BB-01, BB-02, BB-13 to BB-17; backend: `test_tokens_that_are_refused`, `test_deactivation_ends_the_session_and_the_login` | Written |
| FR-03 Reset password | Must | Reset succeeds once; reused or expired link rejected | BB (API), IT | BB-18 to BB-20; backend: `test_reset_works_once_and_ends_old_sessions`, `test_expired_reset_link`, `test_the_reset_token_is_stored_as_a_hash` | Written |
| FR-04 Role-based access | Must | Authorization tests for each role and cross-team access | BB (API), IT | BB-03, BB-23, BB-25, BB-51, BB-58, BB-60, BB-62, BB-65, BB-71; backend: `test_only_the_coach_manages_the_team`, `test_a_team_is_invisible_to_others`, `test_views_are_for_staff_of_the_team`, `test_everybody_else_is_refused`; AI layer: scenario AS-11 | Partly written (a table of every role against every endpoint is still missing) |
| FR-05 Create team, invite | Must | Create team, invite, accept, wrong-role attempt, linked player | BB (API, UI) | BB-04, BB-21, BB-22, BB-24, BB-26, BB-64; backend: `test_a_new_person_registers_through_the_invitation`, `test_an_existing_user_accepts_once`, `test_expired_cancelled_and_replaced_invitations`, `test_linking_a_player_account` | Partly written (the API contract tests cover the error paths; BB-64 invites a person through the team page with the mock API; accepting an invitation and linking a player are in the backend tests only) |
| FR-06 Import open data | Must | One match per dataset imports; event counts equal source counts | IT, BB (UI) | BB-66, BB-67; backend: `test_a_match_goes_from_the_source_to_the_library`, `test_statsbomb_matches_and_line_ups`, `test_idsse_matches_and_line_ups`, `test_metrica_matches`, `test_a_match_is_imported_once`; component tests of the import page in `frontend/src/pages/import/import.test.tsx` | Partly written (the sources are tested with stand-ins; downloads from the real sources are not run in the pipeline; BB-66 and BB-67 use the mock API) |
| FR-07 Upload CSV or JSON | Must | Valid file, file over 50 MB, each kind of invalid file | BB (API, UI) | BB-68, BB-69; backend: `test_files_of_the_wrong_kind`, `test_a_file_that_is_too_large`, `test_every_mistake_is_named_with_its_row_and_field`, `test_the_template_itself_can_be_uploaded`, `test_only_staff_of_the_team_imports`; component tests of the upload in `frontend/src/pages/import/import.test.tsx`; `scripts/check_import.py` in the build (OB-06) uploads the template to the running system | Written (backend tests, component tests, BB-68 and BB-69 with the mock API) |
| FR-08 Import as background job | Must | Injected failure; status through API and UI | IT, BB (UI) | BB-70; backend: `test_a_job_fails_after_the_last_attempt_and_can_be_started_again`, `test_a_failure_in_the_middle_leaves_nothing_behind`, `test_the_next_worker_takes_over`, `backend/tests/test_worker.py`, `test_a_job_waits_for_the_database`; component tests of the list of jobs in `frontend/src/pages/import/import.test.tsx`; `scripts/check_import.py` in the build (OB-06) lets the worker take the uploaded template through to a stored match | Partly written (status through the API, in the component tests and in BB-70 with the mock API; not in a browser with the real service) |
| FR-09 Store and list matches | Must | List, open, delete; access by a non-member refused | BB (API) | Backend: `test_list_of_a_season`, `test_match_with_its_line_up`, `test_views_are_for_staff_of_the_team`, `test_only_the_coach_deletes_a_match_and_all_that_belongs_to_it` | Written (list, open and delete; an imported match reaches the library in `test_a_match_goes_from_the_source_to_the_library`) |
| FR-10 Basic match metrics | Must | Counts equal recomputed counts; others match hand-computed fixtures | UNIT, IT | Backend: `test_possession_and_accuracy`, `test_shots_goals_and_xg`, `test_a_match_without_events`; data package: `backend/tests/ml/test_metrics.py` | Written |
| FR-11 PPDA, field tilt | Must | Hand-computed fixture: field tilt within 1 percentage point, PPDA within 1 % relative | UNIT | Backend: `test_ppda_counts_both_sides_in_the_same_zone`, `test_field_tilt`; data package: `backend/tests/ml/test_metrics.py` | Written |
| FR-12 Player summary | Must | Fixture tests; player sums equal team values | UNIT | Backend: `test_players_add_up_to_the_team`, `test_progressive_pass` | Written |
| FR-13 Metric API, cache | Must | API tests; documentation page; cache-hit test | BB (API), IT | Backend: `test_metrics_of_the_demo_match`, `test_metrics_are_stored_until_the_match_data_change`; AI layer: scenario AS-02 | Written |
| FR-14 Shot dataset | Must | Dataset build test; feature values on sample shots | UNIT | `backend/tests/ml/test_xg.py`: `test_features`, `test_shot_rows_leave_out_the_shootout_and_shots_without_a_place` | Written |
| FR-15 Train xG model | Must | Validation report against baseline and calibration target | Validation | - | Planned |
| FR-16 Serve xG | Must | All shots of a sample match have xG; totals equal sum | IT | Backend: `test_xg_is_null_until_every_shot_has_one`; `backend/tests/ml/test_xg.py::test_every_shot_of_a_match_gets_its_xg`; BB-48 | Written |
| FR-17 Responsive client | Must | Component tests; navigation at desktop and tablet widths | UNIT, BB (UI) | BB-01, BB-47 | Partly written (both widths planned) |
| FR-18 Shot map, heatmap | Must | Component tests; render for the sample match | UNIT | BB-48 to BB-50; `frontend/src/pages/matches/matches.test.tsx` (markers, filters, heatmap, empty pitch) | Written |
| FR-19 xG on shot map | Must | Values equal the API values | UNIT | BB-48; `frontend/src/pages/matches/matches.test.tsx` (one marker per shot with the xG of the API, size grows with xG) | Written |
| FR-20 Pass network | Must | Component test with the sample match | UNIT | `frontend/src/pages/matches/passing.test.tsx` | Written |
| FR-21 Comparison charts | Must | Chart values equal the API values | UNIT | `frontend/src/pages/matches/passing.test.tsx` (describe "comparison") | Written |
| FR-22 2D replay | Could | Manual and component test | UNIT, manual | - | Planned |
| FR-23 Metric query tools | Must | Unit test of every tool; schema validation | UNIT | Scenarios AS-01, AS-02 | Written |
| FR-24 Answer questions | Must | Evaluation suite: correct and grounded, as defined in the notes | Evaluation | Scenarios AS-03, AS-04, EV-01, EV-08 | Written |
| FR-25 Show statistics | Must | Component and E2E test: each answer lists its statistics | UNIT, BB (UI) | BB-52, BB-54; `frontend/src/pages/analyst/analyst.test.tsx` | Written |
| FR-26 Refuse when data missing | Must | Evaluation cases with missing data and off-topic questions | Evaluation | BB-55; scenarios AS-05, EV-02 | Partly written |
| FR-27 Chat page | Must | Component and E2E tests | UNIT, BB (UI) | BB-52 to BB-57; `frontend/src/pages/analyst/analyst.test.tsx` | Written |
| FR-28 Post-match report | Must | All sections; each number equals the API value | IT, BB (UI) | BB-59; backend: `test_post_match_report_has_the_numbers_of_the_api`, `test_every_number_in_the_text_is_a_computed_value`, `test_a_match_without_xg_says_so` | Written |
| FR-29 Scouting report | Must | Sample opponent; other teams' matches not used | IT, BB (UI) | BB-60; backend: `test_scouting_report`, `test_scouting_averages_several_matches`, `test_matches_of_another_team_are_not_used` | Written |
| FR-30 Download PDF | Must | E2E: downloaded file is a valid PDF with the content | BB (UI) | BB-61; backend: `test_pdf` | Partly written (BB-61 checks the name and the first bytes of the file, not its content) |
| FR-31 Share report | Should | Shared report visible to players, unshared not | BB (API, UI) | BB-62; backend: `test_only_shared_reports_reach_the_players` | Written |
| FR-32 Player profiles | Could | Unit test of a profile vector | UNIT | - | Planned |
| FR-33 Similar players | Could | Known neighbours; other teams' players never returned | UNIT, BB (API) | - | Planned |
| FR-34 Player search page | Could | Component and E2E test | UNIT, BB (UI) | - | Planned |
| FR-35 Gateway and fallback | Must | Fault injection: API blocked, local model answers | IT | Scenarios GW-01, GW-04, GW-10, GW-17 | Written |
| FR-36 Record tokens and cost | Must | Usage rows exist for a sample request | UNIT, IT | Scenarios GW-07, GW-13, GW-15 | Written |
| FR-37 Cost quota | Must | Quota just above one request refuses the next | UNIT, IT | Scenarios GW-09, GW-16, AS-18 | Written |
| FR-38 Trace LLM calls | Should | Every call has a trace with a prompt version | IT | Scenarios OB-04, OB-09 | Written (tracing with a live service needs keys) |
| FR-39 Evaluation on every pull request | Must | A deliberately wrong answer fails the threshold; nightly run uses the production model | CI | `ai-eval-pr.yml`, `ai-eval-nightly.yml`; scenario EV-06 (BB-43): `evals/test_evals_gate.py`, `evals/test_evals_run.py` | Written (both workflows have run on GitHub) |
| FR-40 Administration | Must | API and E2E tests; a non-admin is refused | BB (API, UI) | Backend: `test_everybody_else_is_refused`, `test_list_of_users`, `test_deactivation_applies_at_once_and_ends_old_sessions`, `test_changing_the_role_in_a_team`; `frontend/src/pages/admin/admin.test.tsx` | Partly written (E2E of the admin panel planned) |
| FR-41 Storage and quota setting | Must | API test; the changed quota takes effect | BB (API) | Backend: `test_quota`, `test_an_invalid_quota_keeps_the_old_one`, `test_ai_use_of_a_month`; AI layer: the quota of the admin API counts from the next question | Written |
| FR-42 Cost dashboard | Could | Dashboard values equal recorded usage | IT | - | Planned |
| FR-43 CI gates | Must | A pull request with a failing test or coverage below 80 % cannot be merged | CI | `ci.yml`, `ai-ci.yml` | Partly written (coverage gates of 80 % in the web client, the backend and the AI layer; a failing test or coverage below 80 % blocks a merge only for the checks that are marked Required in the repository settings: on 2026-12-27 these were the AI evaluation, the tests of the AI layer, the frontend, the backend and the end-to-end tests; the API contract tests are made Required by the repository owner after their merge; the lint and the image build of the AI layer, the security scans and the dependency audit of the AI layer are not Required) |
| FR-44 Automated test levels | Must | Test reports in CI; E2E covers login, import, metrics, assistant | CI, BB (UI) | UI: BB-01 to BB-05, BB-47 to BB-71; API: BB-06 to BB-26 in the pipeline job "API contract tests (real backend, PostgreSQL)" | Partly written (login, metrics and assistant flows are covered; the import page is covered by BB-66 to BB-71 with the mock API; the real service in a browser is not) |
| FR-45 Validate metrics and xG | Must | Validation results are in the Test Report | Validation | - | Partly written (metric counts against the sources: 250 StatsBomb matches and three Metrica games were recomputed in a review run on 2026-12-27, the IDSSE tests were not run there; the xG validation report of the data and model package states the Brier score and the calibration against the baseline) |
| FR-46 Containers, one command | Must | Clean-machine smoke test | System | Scenario OB-05 (BB-46): `docker compose up`, record `docs/runs/ob-05.json`; `tests/test_containers.py` | Partly written (OB-05 shows that every container is healthy, the worker of the import jobs included; the clean-machine test of the final version is planned) |
| FR-47 Cloud deployment | Must | A merge to main updates the public URL; smoke test | System | - | Planned |
| FR-48 Dashboards | Should | Dashboards show data after a test run | System | Scenario OB-10 (IT-11): `tests/test_containers.py`; dashboard `ops/grafana/dashboards/ai-layer.json` | Partly written (IT-11 checks the files of Prometheus and Grafana) |
| FR-49 Demo data | Must | Demo rehearsal on the deployed system | System | - | Planned |

## Non-functional requirements

| Requirement | Verification in the specification | Level | State |
|---|---|---|---|
| NFR-01 Passwords, tokens, secrets | Secret and dependency scanning in CI; no plain-text password stored; PR review | CI, UNIT | Partly written (secret scan and dependency scan in the pipeline since pull request 18: RUN-04; backend: `test_registration_stores_only_a_salted_hash`, `test_the_reset_token_is_stored_as_a_hash`; the secret scan reads the commits of each pull request, not the whole history; the dependency scan covers the packages listed in `backend/requirements.txt`, `frontend` and `e2e`; the lock files of the AI layer (`uv.lock`, `evals/package-lock.json`) are audited by `ai-audit.yml` since pull request 21: RUN-06; the scans are not Required checks) |
| NFR-02 Team data isolation | Automated cross-team access tests for every role | BB (API) | Partly written (backend: `test_a_team_is_invisible_to_others`, `test_matches_of_another_team_are_not_used`; AI layer: scenario AS-11; a test for every role against every endpoint is still missing) |
| NFR-03 Upload and prompt validation | Upload tests; prompt-injection cases in the evaluation suite | BB (API), Evaluation | Partly written (scenarios AS-07, AS-08, EV-04; upload validation in `test_files_of_the_wrong_kind`, `test_a_file_that_is_too_large`, `test_every_mistake_is_named_with_its_row_and_field` and BB-69) |
| NFR-04 Metric read time | Timing test, 95th percentile, sample match | Performance | Planned |
| NFR-05 First assistant response | Timing in the evaluation run | Performance | Partly written (scenario EV-09) |
| NFR-06 Background computation | Timing test; job status in the API | Performance | Partly written (the job computes the metrics, `test_metrics_that_fail_do_not_cost_the_match`; the timing test is not written) |
| NFR-07 First render of pitch views | Browser profiling on a sample match | Performance | Planned |
| NFR-08 Steps to import and view | Walkthrough with users from outside the team; automated step count | User acceptance | Planned |
| NFR-09 Responsive, English, messages | Component and E2E tests at both widths; message review | UNIT, BB (UI) | Planned |
| NFR-10 Failed job retry | Fault injection with a bad file and a killed worker | IT | Partly written (a worker that dies and a failure in the middle are tested with stand-ins) |
| NFR-11 Model fallback | Fault injection: API blocked, then both models blocked | IT | Partly written (scenarios GW-04, GW-10, AS-16) |
| NFR-12 Demo data | Deployment smoke test and demo rehearsal | System | Planned |
| NFR-13 Grounded answers | Automated evaluation against ground truth in CI | Evaluation | Partly written (scenarios EV-01, EV-08) |
| NFR-14 AI cost | Usage records; monthly cost report; quota test | IT | Partly written (scenarios GW-09, GW-16, EV-07) |
| NFR-15 Maintainability | CI quality gates; coverage at least 80 % | CI | Partly written (coverage gates of 80 % in the three parts of the pipeline) |
| NFR-16 One-command start | Clean-machine smoke test; CD run | System | Partly written (OB-05 shows that every container is healthy, the worker included; the clean-machine test of the final version is planned) |
| NFR-17 Licence and attribution | Review of data sources and attribution text | Review | Planned |
| NFR-18 Observability | Dashboards show data after a test run | System | Partly written (scenarios OB-02, OB-03, OB-08, OB-10; the dashboard files are checked, data after a test run is planned) |

## Gaps found while writing the API tests

- The client API contract has no endpoints to create or cancel an invitation, list the members of a team, or link a player account. The backend now has them and tests them (see FR-05), but the API contract tests BB-06 to BB-26 still cover only the error paths of UC-03.
- The contract states the success statuses and the error body, but not the status of each error. The API tests require a client error (4xx) and 401 for token problems, as FR-02 says. If the backend fixes exact statuses (for example 409 for a duplicate e-mail address), the tests can be tightened.
- The password rule is not written in the Requirements Specification. BB-09 to BB-12 use the rule of the web client (at least 8 characters, a letter and a digit).
