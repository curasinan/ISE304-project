# Test plan

This plan follows the structure of the Test Specification (Sections 2 and 3). The requirement to test mapping is in `fr-test-matrix.md` and the list of tests with their status is in `test-register.md`.

## 1. Scope

The plan covers the web client, the backend API, the metric and xG computation, the AI layer (gateway, assistant, evaluation suite) and the delivery pipeline of TacticLens. Requirement IDs (FR-##, NFR-##) and use case IDs (UC-##) are those of the Requirements Specification.

## 2. Testing strategy

Tests are written before or together with the code they check, from the use cases of the Requirements Specification, Section 3.4. A test is written from the specified behavior of a use case flow, not from the implementation.

| Stage | Under test | Environment and data | Entry condition | Completion criterion |
|---|---|---|---|---|
| Unit | Functions, components and tools in isolation | Vitest and React Testing Library (web client), pytest (backend and AI layer); mocked dependencies; hand-computed fixtures for metrics | Code builds | All unit tests of the changed code pass; coverage gate of the pipeline is met |
| Integration | Backend with database and job queue; gateway with a test model; import jobs; report generation | Test database, test doubles for the e-mail service and the language model | Unit tests pass | All integration tests pass |
| System | Use case flows through the web client and the API | Web client with the mock API (end-to-end, `e2e/`); the real backend on PostgreSQL, started by the pipeline, for the API contract tests (`API_URL`) | Build and containers start | All black box tests of the Must requirements pass |

Execution order: unit, integration, system. The pipeline (`ci.yml`, `ai-ci.yml`) runs lint, unit tests, coverage, the end-to-end tests, the API contract tests against the real backend and the security scans on every pull request. The evaluation of the assistant (`ai-eval-pr.yml`) runs on every pull request and nightly with the production model (`ai-eval-nightly.yml`). Each test creates its own data (unique e-mail addresses, fresh fixtures), so tests do not depend on each other. After a defect fix the failed test and the tests of the same requirement run again.

## 3. Test subjects

| Subject | Requirements | Test levels |
|---|---|---|
| Accounts, login, password reset, teams, roles | FR-01 to FR-05, NFR-01, NFR-02 | BB (API, UI), IT |
| Import of open data and uploads | FR-06 to FR-09, NFR-03, NFR-10 | IT, BB (API) |
| Metrics and xG | FR-10 to FR-16 | UNIT with fixtures, IT, validation |
| Web client and visualizations | FR-17 to FR-22, NFR-07, NFR-09 | UNIT (component), BB (UI) |
| Assistant | FR-23 to FR-27, NFR-05, NFR-11, NFR-13 | UNIT, IT, evaluation |
| Reports and scouting | FR-28 to FR-31 | IT, BB |
| Player similarity (optional) | FR-32 to FR-34 | UNIT, BB |
| AI platform, cost and tracing | FR-35 to FR-39, NFR-14, NFR-18 | UNIT, IT, CI |
| Administration | FR-40 to FR-42 | BB |
| Pipeline, tests, validation | FR-43 to FR-45, NFR-15 | CI |
| Deployment and demo | FR-46 to FR-49, NFR-12, NFR-16 | System |

## 4. Black box testing

### 4.1 Equivalence partitions

Each partition follows a rule of the Requirements Specification. One representative value per class is tested; when one input is invalid, all other inputs are valid.

| Input | Rule | Valid classes | Invalid classes | Tests |
|---|---|---|---|---|
| E-mail address | Valid format; not in use (UC-01 step 2) | Well-formed, unused address | Not well-formed; already in use | BB-06, BB-08, BB-07 |
| Password | At least 8 characters with a letter and a digit (the rule of the web client) | 8 or more characters with a letter and a digit | Fewer than 8 characters; no digit; no letter | BB-12 (boundary), BB-09, BB-10, BB-11 |
| Login credentials | Registered e-mail and matching password (UC-01 step 5) | Registered e-mail with its password | Wrong password; unknown e-mail | BB-13, BB-15 |
| Access token | Present and valid (FR-02) | Valid token | Missing token; invalid token; expired token | BB-14, BB-16, BB-17; expired and altered tokens: backend `test_tokens_that_are_refused` |
| Forgot-password e-mail | Same answer for known and unknown address (UC-02 A1) | Known address | Unknown address | BB-18, BB-19 |
| Reset link | Single use and time limited (UC-02 E1) | Unused link | Unknown link; used link; expired link | BB-20; used and expired: backend `test_reset_works_once_and_ends_old_sessions`, `test_expired_reset_link` |
| Team data | Registered user creates a team (UC-03) | Name and season | Missing token | BB-21, BB-23 |
| Invitation link | Pending link (UC-03 E2) | Pending link | Unknown link; expired link | BB-24, BB-26; expired: backend `test_expired_cancelled_and_replaced_invitations` |
| Match file size (FR-07) | At most 50 MB | 50 MB or less | More than 50 MB | backend `test_a_file_that_is_too_large`; the page refuses it before the upload (component test) |
| Match file content (FR-07) | Required columns, types, coordinate ranges, known event types | Valid file | Missing column; wrong type; coordinate out of range; unknown event type | backend `test_every_mistake_is_named_with_its_row_and_field`, `test_files_of_the_wrong_kind`; BB-68, BB-69 |

Boundary values: password length 7 and 8; file size 50 MB and one byte more.

### 4.2 Black box test cases

The cases are in `test-register.md` with their use case and flow. The end-to-end cases (BB-01 to BB-05 and BB-47 to BB-71) run in a browser against the web client with its mock API. The API contract cases (BB-06 to BB-26) run against the backend. The cases of the AI layer (BB-27 to BB-46) are in `docs/test-specification-ai-layer.md`.

## 5. White box testing

### 5.1 Unit tests and mocks

- Web client: validation rules, pages and components, with the API replaced by the mock API (it stands for the backend that is not part of the unit under test).
- Metrics: every metric function is checked with a hand-computed fixture, with the tolerances of FR-10 and FR-11. Totals are recomputed from the raw events.
- Assistant and AI layer: the language model is replaced by a test model, so that tests need no key and cost nothing. The real model is used only in the evaluation workflows.

### 5.2 Tools

| Purpose | Tool |
|---|---|
| Web client unit and component tests, coverage | Vitest, React Testing Library, coverage threshold in `vite.config.ts` |
| End-to-end and API contract tests | Playwright |
| Backend and AI layer tests | pytest |
| Pipeline | GitHub Actions |

## 6. Coverage

Code coverage of the unit tests is measured with the coverage tool of each part and must be at least 80 % (FR-43, NFR-15). The web client, the backend and the AI layer each enforce it in the pipeline. Use case path coverage (distinct main, alternative and exception paths exercised) is reported next to it for the use cases UC-01 to UC-03 first. The register lists the path each black box test exercises.

## 7. Additional tests

| Type | Plan | Requirements |
|---|---|---|
| Security | Secret scanning (gitleaks, on the commits of every pull request) and dependency scanning (pip-audit of the listed backend packages, npm audit of the web client and the end-to-end tests) in CI, in place since pull request 18, and the dependency audit of the AI layer (`ai-audit.yml`, `uv.lock` and `evals/package-lock.json`) since pull request 21; the scans are not Required checks, because a newly published vulnerability would turn them red without a change of the team; cross-team access tests for every role; upload validation; prompt-injection cases in the evaluation suite | NFR-01 to NFR-03 |
| Performance | Timing tests on a sample 90-minute match (API reads, first assistant response, first render of pitch views) | NFR-04, NFR-05, NFR-07 |
| Load and stress | Load: one test of the AI layer (`LOAD-01`, 20 concurrent requests to the gateway). Stress: not applicable, the specification sets no stress requirement | FR-36, FR-37, NFR-14 |
| User acceptance | Task-based walkthrough with users from outside the team | NFR-08, NFR-09 |

## 8. Pull request review

Every AI-generated change is reviewed in a pull request before it is merged (risk R-10 of the Project Plan). The review checks the changed code against the requirement, the tests that belong to it and the pipeline result. The review effort is recorded for the AI usage report.

## 9. Open points

- Exact error statuses of the API (see `fr-test-matrix.md`, gaps).
- The API contract tests cover only the error paths of UC-03; inviting and linking are tested in the backend tests.
- Which checks are Required in the repository settings (FR-43): on 2026-12-27 the AI evaluation, the tests of the AI layer, the frontend, the backend, the API contract tests (since pull request 18) and the end-to-end tests were; the security scans and the dependency audit are not made Required before the delivery, because a newly published vulnerability would block every merge.
- The import is tested in a browser with the mock API only (BB-66 to BB-71). Downloads from the real open data sources are not run in the pipeline, and the import page has not been run in a browser against the real backend. Fault injection (FR-08, NFR-10) is done in the backend tests with stand-ins.
- The password rule is not stated in the Requirements Specification; the API tests take it from the web client (at least 8 characters, a letter and a digit). It should be written into FR-01 or confirmed with the backend.
- Metric definitions and fixtures with the data and model owner.
