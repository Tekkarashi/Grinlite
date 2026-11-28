# AGENT.md: how Grinlite works

- **Track:** Developer Workflow
- **Pitch:** a CI first responder that finds the culprit with tests before it asks a model, and checks every fix itself.
- **Models used at runtime:** any of: Adaption-hosted open models (`deepseek-v4-flash`, then `glm-5.2`; default),
  Groq (`openai/gpt-oss-120b`), Anthropic (`claude-haiku-5-5`, then `claude-opus-5-5`), or none at all.
- **Built with:** Claude Code (Claude Opus 5.5) during the 72-hour window.

## Design principle: call the model last, and check what it returns

1. **Code does everything that can be proven by running code.** Reproduction, flakiness, environment failures,
   finding the culprit lines, and checking a rollback all happen before any model call, and are recorded as real
   test runs in the trace.
2. **The model gets the judgment call, and the least text possible.** When the culprit is known, the model sees
   the culprit hunk, the failing tests' output and the commit's subject line. It has no tool to read the commit
   history, the full diff, the CI log or the PR description, which is where injected instructions usually live.
3. **The model can suggest a fix; only the harness can apply it.** The model can only read the worktree, run the configured test
   command, and edit files in a throwaway worktree after stating a diagnosis. Verification, policy review and
   delivery are deterministic code. A "fixed" claim is only a claim.

## Run state machine

```
 trigger (new commit with failing tests: local watch, or a failed GitHub Actions run via `grinlite ci`)
   │
   ▼
 INTAKE ─ worktree at the failing commit; secrets in CI logs learned and redacted; inputs scanned for injection
   │
 REPRODUCE ─ suite ×2 ── green ─────────────────────────────────────────▶ green (nothing to do)
   │                  └─ red, then green ──────────────────────────────▶ not_reproducible (flaky)
 TRIAGE ─ missing module / command in the output ──────────────────────▶ environment
   │
 LOCALIZE ─ delta debugging over the commit's hunks (no model)
   │        parent commit already fails ─────────────────────────────▶ diagnosed (pre-existing)
 ROLLBACK-CHECK ─ undo only the culprit hunks, run the full suite
   │
 MODEL LADDER ─ cheapest model first, focused context (full context if localization was inconclusive)
   │   ├─ needs_human / environment / not_reproducible (a judgment) ───▶ that outcome
   │   ├─ fixed ─▶ VERIFY: policy review, full suite, necessity check ─▶ DELIVER fix branch ─▶ fixed
   │   └─ diagnosed / failed verification / API error / no finish ─▶ next model
   ▼
 FALLBACK ─ rollback verified? ─▶ DELIVER rollback branch ─▶ needs_human (a person chooses revert vs fix)
            otherwise ─────────────────────────────────────────────▶ diagnosed (culprit lines in the report)
```

Every run ends in exactly one outcome and always writes `traces/<run>.jsonl`, `reports/<run>.md` and a receipt.

### GitHub Actions mode (`github.py`, `grinlite ci`)

The same `Runner` runs inside the workflow, on a checkout of the failing commit. `read_event` takes the commit
from the event payload (`GITHUB_EVENT_PATH`): the PR head for `pull_request` (not the merge commit), the
failed run's `head_sha` for `workflow_run`, `after` for `push`. The base is the PR's merge base, else the parent.
The PR title and body become `Trigger.context`, so intake scans them for injection like any other input. After the
report is written, `Runner.publisher` delivers, inside the run so every step lands in the hash-chained trace:
`deliver.pushed` (the one `grinlite/*` branch), then `deliver.github_comment` on the PR or
`deliver.github_pull_request` (a draft PR from that branch). Outputs go to `$GITHUB_OUTPUT` and the receipt to the
job summary; the workflow uploads `traces/` and `reports/` as artifacts.

## The deterministic engine (`src/grinlite/localize.py`)

- **Units.** The breaking commit's diff (`git diff -U1 base head`) is split into hunks; new, deleted and binary
  files are one unit each. One line of context gives the finest units that still apply on their own: with the
  default three, unrelated nearby edits merge into one hunk.
- **Trials.** A scratch worktree at the parent commit. A trial applies a subset of units with `git apply`, runs
  only the failing tests, and undoes the patch. Exit code 0 = pass, 1 = fail, anything else (does not apply,
  collection error) = unresolved. Results are cached; every trial is a trace event.
- **ddmin.** Zeller's delta debugging minimisation, with the classic subset/complement steps. Trials are capped
  (`GRINLITE_MAX_LOCALIZE_TRIALS`); if the cap is hit, the current failing set is used and marked "not minimal".
- **Sanity checks first.** The parent commit must not fail the same tests (else: pre-existing failure), and
  applying the whole change must reproduce the failure (else: inconclusive, and the model gets full context).
- **Environment triage.** `ModuleNotFoundError` for a module that is not in the repository (checked on disk), or
  a "command not found", ends the run as `environment`. Manifests are checked to say whether the dependency is
  declared but not installed, or not declared at all.

## The model ladder (`providers.py`, `agent.py`, `tools.py`)

- **Our own loop.** A manual tool-use loop, so every tool call passes the policy engine, budget guard, kill switch
  and trace, whatever the provider. Providers: Adaption, Groq or any OpenAI-compatible endpoint (via the `openai`
  SDK), and Anthropic (via the `anthropic` SDK: streaming, adaptive thinking, server-side refusal fallback).
- **Escalation.** `GRINLITE_MODELS` is a ladder, cheapest first. A model's *judgment* (needs_human, environment,
  not_reproducible) is accepted; a failure to produce a verified fix (diagnosed, rejected by verification, API
  error, never calling `finish`) escalates to the next model, in a fresh worktree. The budget is shared.
- **Model output is untrusted too.** Tool inputs are validated against our own schemas before anything runs;
  malformed JSON becomes an error result, not an action.

### Tools the model can call

| Tool | Phase | Focused mode | What it does / limits |
|---|---|---|---|
| `read_file`, `list_files`, `search_code` | all | yes | Worktree only; `.git/` unreadable; size and result caps; content wrapped as untrusted |
| `git_log`, `git_diff`, `get_ci_log` | all | **hidden** | Full context only (localization inconclusive or stress mode) |
| `run_tests(selector?)` | DIAGNOSE, FIX | yes | The configured test command only; the selector must be a test id inside the worktree |
| `begin_fix(root_cause, evidence, plan)` | DIAGNOSE | yes | States the diagnosis; required before any edit |
| `edit_file(path, old, new)` | FIX | yes | Exact single replacement; tests, CI, manifests, secrets and config refused |
| `finish(outcome, root_cause, evidence, summary, concerns)` | all | yes | Ends the loop; `fixed` is verified by the harness |

The model has no shell, network, git-write, GitHub or messaging tools.

## Verification (`pipeline.py`)

1. **Policy review** of the patch: protected paths, test files, size limits, secrets (see SAFETY.md).
2. **Full suite** re-run by the harness.
3. **Necessity check:** for patches with more than one hunk, each hunk is reversed alone; if the failing tests
   still pass without it, it was not needed and is removed (then the full suite is re-run). A model cannot slip
   unrelated changes into a "fix".
4. The **receipt** records each check: reproduction, culprit (hunks, trials, time), rollback check, every model
   rung and its result, the verified fix, and cost (model calls, test runs, credits/USD).

## Permissions

| Credential | Scope | Why |
|---|---|---|
| `ADAPTION_API_KEY` / `GROQ_API_KEY` / `ANTHROPIC_API_KEY` | Model calls only | Optional; without one, deterministic mode. In Actions, from the repository secret `ADAPTION_API_KEY` |
| (none for git, local modes) | Local repository | `watch`, `demo`, `desktop`: branches are created locally, nothing is pushed |
| `GITHUB_TOKEN`, `contents: write` | `git push` of `grinlite/fix-*` / `grinlite/rollback-*` only | `grinlite ci` delivers the branch; `gitops._check_push` refuses every other ref, force and delete. The token is given to that one git process via `GIT_CONFIG_*` env, never written to `.git/config` (`persist-credentials: false`) |
| `GITHUB_TOKEN`, `pull-requests: write` | 4 REST calls: read a PR, list PRs for a branch, open a PR **from** a `grinlite/*` branch, comment on a PR | Posting the receipt. `github.API_ALLOWLIST` refuses everything else: no merge, review, approve, branch delete, contents or workflow endpoints |
| (no other permission) | | The workflow sets `permissions: {}` at the top; no `actions`, `checks`, `issues`, `secrets` or `workflows` scope |

Neither token reaches the model or the test processes: `policy.filtered_env` drops `GITHUB_*`, `GH_*` and every
`*TOKEN*` / `*KEY*` variable from the test environment, and the redactor knows both values, so they are removed from
everything the model sees and everything written or posted.

## Stack

Python 3.12+ and `uv`; the `anthropic` and `openai` SDKs; the `git` CLI behind an allowlisting wrapper; `pytest`;
Starlette, Server-Sent Events and uvicorn for the dashboard; `pywebview` (WebView2) for the desktop window, with
Windows DWM and `SetWindowPos` via `ctypes` (glass, window chrome); `RegisterHotKey` for system-wide shortcuts; `rich` for the terminal; `psutil` for killing process
trees on every OS.
