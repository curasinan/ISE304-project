# AI usage log

This file records which work in this repository was done by an AI agent, how a
human reviewed it, and which AI-introduced errors were found. It is the AI
platform layer's input for the team's AI-usage report.

- **Agent:** Claude Code (model Claude Fable 5.2), with sub-agents it started for
  research and review.
- **Operator and reviewer:** Sinan Cura.
- **Rule:** the agent plans first and writes code only after the operator
  approves; it asks before any paid API call, push, merge or external service
  setup. Every commit made by the agent carries a `Co-Authored-By: Claude` line.

"Human review" is filled in by the operator. An entry that says *pending* has
not been reviewed by a human yet.

## Log

| Date | Branch | Work | What the AI did | Human review | AI-introduced errors found |
|---|---|---|---|---|---|
| 2026-12-22 | none (planning, no files) | Plan for the AI layer | Read the charter, Requirements Specification v1.0 and Project Plan v1.0; listed the conflicts between them and the task description without resolving them; proposed module boundaries, file layout, ordered work list, budget and open decisions. | Plan read by Sinan; start of section S0 approved in chat on 2026-12-22. | Three reviewing agents raised 45 points against the first draft before it was shown (examples: the draft resolved some document conflicts itself instead of showing them; its quota reservation would have failed the acceptance test of FR-37; it presented an invented HTTP path as fact). All were corrected in the plan. |
| 2026-12-22 | none (planning, no files) | Check of current package APIs | Five research agents read the official documentation, registries and tagged source of LiteLLM, the Claude API, Langfuse, promptfoo and the infrastructure packages; five further agents re-checked every claim against the cited source. Nothing was installed or executed. | Summary read by Sinan as part of the plan. | 13 of 190 re-checked claims were partly wrong (examples: LiteLLM's default request timeout stated as 6000 s instead of 600 s; a wrong precedence order for promptfoo's grader options; a documentation example attributed to the wrong page). They were corrected before use. One claim was confirmed locally after installation: the price table bundled with LiteLLM 1.114.2 has no entry for `claude-sonnet-5-6`. |
| 2026-12-22 | `chore/scaffold` | Section S0: tooling, test reporting, documents | Wrote `pyproject.toml` and the lock file, `.gitignore`, `.env.example`, the package skeleton, the scenario catalog, the test-results generator and its tests (tests committed first and seen failing, then the implementation), the test environment guard, `docs/contracts.md`, this log and the README. | Pending. | See the review entry below. |
