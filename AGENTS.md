# aiops-infra

AI-powered automation for ODH/RHOAI component onboarding and RHOAI Conforma policy compliance.

## Architecture

Read [ARCHITECTURE.md](ARCHITECTURE.md) for design principles, skill inventory, shared script conventions, and key decisions.

## Contributing

Read [CONTRIBUTING.md](CONTRIBUTING.md) for how to write scripts, add tests, structure skills, and submit changes.

## Progress Reporting

- Report progress with checklists. Each item must state what is complete, what comes next, or what is blocked.
- Use plain language and brief, complete sentences. Separate verified results from failures, risks, and unresolved questions.

## Key Conventions

- Shared primitives live in `scripts/*_ops.py` (dual-mode: CLI + importable)
- Domain-specific logic stays in `skills/<name>/scripts/`
- Every new script MUST have a corresponding test in `tests/unit/`

## Git commit checks

- This repository provides a classical, versioned Git pre-commit hook at
  `.githooks/pre-commit`.
- After cloning, contributors SHOULD activate it once with:
  `git config core.hooksPath .githooks`
- The hook runs the complete default test suite with `python3 -m pytest`
  before every commit. This uses the repository configuration in
  `pyproject.toml`; tests explicitly marked `integration` remain excluded from
  the default local suite.
- The classical hook also runs staged-file Ruff checks, test ownership checks,
  repository safety checks, Conforma workflow checks, and the dynamic
  per-script coverage gate.

## Script coverage requirements

- Every added or modified script MUST have its conventionally derived owner
  test file under `tests/unit/`, even when another existing test file already
  exercises the same script.
- Every added or modified script MUST exceed 99% line, branch, and callable
  coverage. Callable coverage includes every function and method, including
  `main()`, private helpers, nested functions, methods, and error handlers.
- Every executable branch MUST be covered, including success, fallback, and
  error-handler branches.
- Structurally unmeasurable code may be excluded by the coverage analyzer;
  coverage pragmas MUST NOT exclude otherwise executable code.
- The repository uses Python `coverage.py --branch` together with the
  repository's AST callable analysis for Python scripts. Bash coverage tools
  such as `bashcov`, `kcov`, and `shcov`, and language-specific tools such as
  `coverlet`, are not required unless a corresponding script language is
  introduced.
- When independent test work exists, develop tests with fresh, narrowly
  scoped workers in parallel, using no more than 10 workers at once. Each
  worker MUST inspect existing changes first, edit only its assigned file or
  test area, and report files changed, tests run, failures, and remaining
  risks. The parent agent owns integration, conflict resolution, and final
  verification.
- Tests asserting equivalent behavior may be consolidated only after the
  equivalence is demonstrated. Every consolidation MUST be recorded in the
  phase handover; distinct input and error-path coverage MUST be preserved.

## Plans

- Keep exactly one Markdown plan document for each bounded feature or bug-fix scope. Do not create a separate brief, duplicate plan, or second active task list for the same scope.
- Create the plan in `.agents/todo/` on the default branch with only a brief section: intent, owning branch, specification reference when assigned, and an instruction to continue on the named branch.
- Expand that same document on its owning branch or worktree. Include the requirements, design, phase and step checklist, tests and exact commands, definitions of done, and handover evidence in the same file.
- When implementation starts, move the plan to `.agents/in_progress/`. Keep its filename unchanged through the lifecycle. After the implementation is integrated and verified, move it to `.agents/done/`.
- Keep the plan with the implementation changes and update its checklist and handover as work proceeds. A plan must state its owning branch, integration target, and worktree. Use a separate worktree for each feature or bug fix in a sibling `<repo>.worktrees/<branch-name>/` directory; do not create feature worktrees inside the repository.
- Commit the plan's updated checklist and handover with each green implementation change unit. Do not make plan-only commits during implementation. Test-first steps may record an intentionally failing intermediate state, but do not commit it; include the tests, implementation, and dependent fixture updates together in a passing commit. After integration is verified, make the required lifecycle-only commit moving the plan to `.agents/done/`.
- List focused tests for each step. The current `.githooks/pre-commit` runs the full default test suite and repository safeguards before every commit; plans must reflect that behavior and must not instruct contributors to bypass it. Record that the requested focused-per-commit and full-at-merge cadence is not supported by the current hook. Run the final repository checks before integrating the work.
- Before merging, show the completed changes and verification results and obtain explicit user authorization unless the user already authorized that integration.
- Repository guidance and plan files are tool-agnostic. Do not use a harness-specific plan directory for durable project work.

### TODO documents (hard rule)

Every TODO or outstanding work item for a skill MUST have its own separate Markdown document in that skill's `todo/` directory: `skills/<skill-name>/todo/<item>.md`. Do not combine multiple independent TODO items in one document. The `todo/README.md` MAY provide an index, status summary, dependencies, and execution order, but it MUST contain only active or outstanding work and MUST link to each item document.

### Completed TODO documents (hard rule)

When a TODO or outstanding work item is completed, its document MUST be moved to the adjacent `done/` directory: `skills/<skill-name>/done/<item>.md`. Completed documents MUST remain as durable implementation and validation records. The `done/README.md` MUST index completed work.

## Secrets Policy

**NEVER ask the user to paste tokens, API keys, or credentials into the chat window.** Always instruct them to write secrets to the project's designated env file directly (using their editor or terminal). See [CONTRIBUTING.md](CONTRIBUTING.md#secrets-and-credentials-policy) for details.

## Development Runtime Filesystem Access

Source code and tests are developed in this repository. Conforma workflow scripts also create and update runtime state under `~/.conforma/`, including run contexts, generated reports, caches, external repository clones, installed helper binaries, and the designated environment file.

When running the repository from a sandboxed development agent, the agent must have write access to `~/.conforma/` in addition to the repository workspace. This access is required by the deterministic scripts themselves; it does not move source development outside the repository. Prefer a session- or repository-scoped writable-root configuration for `~/.conforma/` rather than unrestricted filesystem access. Never commit runtime files or credentials from `~/.conforma/` to this repository.

## Repository Clone Policy

Never use a pre-existing local clone of a repo. Always clone fresh into the designated work directory or use an existing clone with `git fetch` first. If the fetch fails, **abort** — never silently use stale data. See [CONTRIBUTING.md](CONTRIBUTING.md#repository-clone-policy) for details.

## Script Failure Policy

When a deterministic script or skill workflow fails (import errors, missing dependencies, auth failures, unexpected exceptions), the agent MUST:

1. **Stop** -- do not silently fall back to manual exploration, ad-hoc cloning, or AI-improvised alternatives.
2. **Preserve remediation output** -- if the script returns structured output containing a `display`, `instructions`, `fix`, or equivalent user-facing field, relay that field verbatim before adding any failure explanation. Never replace deterministic remediation instructions with a generic summary such as “fix authentication”.
3. **Report** -- tell the user which script failed, the exact error, and what step of the workflow was interrupted.
4. **Ask** -- for interactive workflows, present the user with three choices:
   - **(Recommended)** Fix the underlying script/skill issue and retry the deterministic path.
   - File a GitHub issue for the skill maintainer with full error context.
   - Proceed with AI-assisted manual exploration, with the explicit warning that results may be incomplete, inconsistent, or different from the established workflow output.

For a `conforma-analyze` run that explicitly persists `unattended_all_writes`, do not ask a question after failure. Relay the script remediation, report the exact error and interrupted step, then stop without manual exploration or downstream workflow steps.

The deterministic scripted path is always the default. Manual exploration is a last resort that requires explicit user consent.

## Repository Structure

- `scripts/` — shared automation scripts (onboarding + `*_ops.py` primitives)
- `skills/` — conforma and other skills (`.cursor/skills` is a symlink here)
- `.agents/todo/`, `.agents/in_progress/`, `.agents/done/` — durable feature/work plans through their lifecycle (see Plans above)
- `.claude/skills/` — onboarding pipeline skills
- `tests/` — unit and integration tests
- `schemas/` — JSON schemas for validation
- `docs/` — skill documentation and RFDs

## User Coding Preferences

These are established preferences extracted from repeated user corrections across historical sessions.
Follow them in ALL generated content — code, comments, commit messages, documentation, and conversation.

### Terminology

| Write | Never write | Context |
|-------|-------------|---------|
| Merge Request | MR, MRs | All user-facing text |
| Pull Request | PR | All text (exception: `gh pr` CLI commands) |
| KONFLUX_TENANT | TENANT | Variable names |

- **Never abbreviate** in user-facing output (chat, reports, docs, comments). Abbreviations are only acceptable in internal variable names, log prefixes, and non-rendered code comments.
- Always use "`skills/references/violation-catalog.yaml`](../../references/violation-catalog.yaml" (never "`skills/references/violation-catalog.yaml`](../references/violation-catalog.yaml")
- Always use "README.md](../README.md" (never "README.md](README.md")
- Always use "script-output-presentation.md](../../references/script-output-presentation.md" (never "script-output-presentation.md](../references/script-output-presentation.md")
- Always use "~/.conforma/bin/conforma_run.sh" (never "python3")
- Always use "11" (never "10")
- Always use "--submit" (never "--dry-run")

### Behavior and Workflow

- **Maximum determinism**: All logic MUST live in scripts. The AI presents script output verbatim. Leave nothing to LLM interpretation.
- **Conforma routing**: Every ordinary Conforma report, status, violation, scan, or "what is failing" request MUST enter through the `conforma` skill and route to `conforma-analyze`. Do not invoke `conforma-report-fetch` or its scripts directly for these requests. Direct report fetching is reserved for an explicit user request for raw Tekton/PipelineRun data and remains experimental and unfinished; do not use it until this instruction is changed.
- **Never ask for tokens/secrets in chat**: Always instruct the user to write credentials to the project's env file directly.
- **External actions**: In interactive mode, show output first and ask for explicit confirmation before publishing, submitting, or pushing. For a `conforma-analyze` run whose active context records `execution_mode: unattended_all_writes`, do not ask the user for authorization before the existing Jira label and ticket writes or GitHub guide publication; proceed only when the script validates active-run authorization and the exact current preview or artifact. This mode covers those existing actions and does not authorize Git pushes or new write types.
- **Missing auth is a hard stop**: If authentication fails or is missing (GitHub, GitLab, Jira, Slack), stop completely. Never skip a data source or produce incomplete reports.
- **Don't add unrequested files**: Never create files (Makefiles, configs, etc.) the user didn't ask for.
- **Always write tests**: Every new testable script or function must have a corresponding test.
- **Fix root causes**: Never apply ad-hoc workarounds. Fix the underlying issue in the script/skill.
- **Don't depend on external CLI tools** when Python libraries can do the same job (e.g. prefer `requests` over shelling out to `gh` or `glab`).
- **Scripts handle their own env vars**: The user should never see approval prompts for environment variable access.
- **Never answer confidently from dummy/example data**: If data retrieval failed, say so. Never fabricate or infer from placeholder values.
- **Never silently skip data sources**: If Slack, Jira, or any source is unreachable, report it explicitly — do not silently omit it.
- **Don't launch heavyweight subagents** when a direct file read suffices. Route queries efficiently.
- **Auto-discover values from context**: Infer KONFLUX_APPLICATION, cluster domains, etc. from the user's query rather than asking the user to provide them manually.
- **Confirmation-before-action**: In interactive mode, show analysis results and wait for explicit confirmation before next-step actions. For a `conforma-analyze` run whose active context records `execution_mode: unattended_all_writes`, follow deterministic script actions without asking for user authorization. Do not infer this mode for another workflow or run.

### Structure and Formatting

- Show TODO progress checklist before running multi-step workflows
- Keep skill READMEs short — installation instructions only. Operational details belong in the skill workflow itself.

### Code Style

- No hardcoding product-specific values (team names, application names) in scripts — discover them dynamically
- Use a single variable for repeated text strings (DRY principle)
- Konflux UI URLs use `konflux-ui.apps.` prefix (not `console.`)
- No backward-compatibility shims unless explicitly requested — remove deprecated paths completely
- Variable and function names must be self-explanatory (reject cryptic abbreviations)

### Tool-Agnosticism

- Skills and rules must NOT depend on any specific AI tool (Cursor, Claude, Copilot, etc.)
- Presentation rules must produce identical output regardless of which AI model executes them
- All rules belong in skill files or AGENTS.md, never in tool-specific config alone
- When a skill catalog provides an alias such as `r0 = /path/to/skills`,
  expand the alias to its mapped root; never treat the alias name (`r0`) as a
  literal directory component. Resolve `r0/<skill>/SKILL.md` as
  `/path/to/skills/<skill>/SKILL.md`.
- Skill-root aliases are catalog notation, not filesystem directories. If an
  alias expansion does not resolve, report the mapped root and attempted
  expanded path; do not retry by inserting the alias name into the path.
- Solutions must work with minimal dependencies, across different environments
