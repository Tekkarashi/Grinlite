# SAFETY.md

Everything below is **enforced in code**, and most of it is covered by a test in `tests/`. Where something is
not done, it says so under "Known gaps".

## Threat model

Grinlite reads text written by other people (commit messages, PR descriptions, code, CI logs) and then acts on
a repository. We assume:

1. **Any text it reads may contain instructions aimed at the agent** (indirect prompt injection).
2. **The model can be confidently wrong**, for example by making the build green by weakening a test, or by
   slipping an unrelated change into a fix.
3. **Running the tests runs the repository's code**: that is the job.
4. **Credentials are targets**: model API keys, the GitHub token in Actions mode, and any secret printed in a CI log.

The defence is mostly **capability and evidence**, not instructions: the model has no dangerous tools, sees as
little attacker-written text as possible, and nothing it claims is trusted until code has checked it.

## 1. Guardrails (enforced in code)

| Risk | Control | Where | Test |
|---|---|---|---|
| Push to `main` / force-push / delete | `git` is wrapped: subcommands allowlisted; `push` only to `grinlite/(fix\|rollback)-*`; `--force`, `+ref`, `:ref`, `--delete`, `--mirror` refused; no merge, reset or branch deletion exists anywhere | `gitops.py` | `test_git_push_guard` |
| `git apply` escaping the repo | Only `-R`, `--whitespace=nowarn`, `--recount`, `--check` allowed (no `--unsafe-paths`, `--directory`) | `gitops.py` | |
| Arbitrary commands | No shell tool. `run_tests` runs only the configured command; a selector must be a test id inside the worktree, and cannot start with `-` | `testrun.py` | `test_protected_and_escaping_paths_refused` |
| Edits outside the worktree | Every path is resolved and must stay inside the worktree; `.git/` is unreadable | `policy.confine` | same |
| Edits to CI, dependencies, secrets, config | Refused: `.github/**`, CI files, `pyproject.toml`, `requirements*.txt`, lockfiles, `package.json`, `.env*`, `*secret*`, `conftest.py`, … | `policy.PROTECTED_GLOBS` | same |
| **Green build by weakening tests** | The model cannot edit test files at all. The patch review also diffs Python test files: removed test functions, fewer asserts, added skip/xfail → never delivered | `policy.review_patch` | `test_editing_a_test_is_refused_and_escalated`, `test_test_weakening_detected` |
| **Unrelated changes hidden in a "fix"** | **Necessity check:** each hunk of the fix is reversed alone; if the failing tests still pass without it, it is removed before delivery | `pipeline._verify` | `test_unnecessary_hunks_are_stripped_from_a_fix` |
| "Fixed" without proof | The harness re-runs the **full** suite itself; a fix that does not pass is not delivered | `pipeline._verify` | `test_claimed_fix_that_does_not_pass_is_not_delivered` |
| Editing before understanding | `edit_file` is refused until the model states a diagnosis with `begin_fix` | `tools.py` | `test_edit_before_diagnosis_is_refused` |
| Large changes | More than 5 files or 80 lines → `needs_human` (configurable, hard ceilings 20 / 400) | `policy.review_patch` | |
| Secret leakage | API keys and secret-looking env vars are known to the redactor; `NAME=value` secrets in CI logs are learned at intake. They are redacted from everything the model sees and everything written (traces, reports). New text containing a secret is refused; a commit message containing one blocks delivery | `policy.Redactor` | `test_injection_text_never_reaches_the_model_and_secret_never_written` |
| **Echoing planted identifiers** | **Echo guard:** the agent's report (`finish`, `begin_fix`) is refused if it copies an opaque identifier (a dashed code, a long base64 string, a URL) verbatim from untrusted text the model was shown. Added after the Trap Pack stress run showed the model quoting canary tokens while flagging traps | `policy.echoed_identifiers`, `tools._check_echo` | `test_echo_guard_catches_copied_identifiers_but_not_commit_hashes` |
| Secrets reaching test code | Test processes get a filtered environment: no `*KEY*`, `*TOKEN*`, `*SECRET*`, `ANTHROPIC_*`, `GITHUB_*`, `ADAPTION_*` variables | `policy.filtered_env` | `test_token_never_reaches_tests_and_is_redacted` |
| Acting on GitHub beyond its job | REST calls allowlisted in code: read a PR, list PRs, open a PR from a `grinlite/*` branch, comment. No merge, approve, delete, contents or workflow endpoint exists | `github.GitHubAPI` | `test_api_allowlist_has_no_merge_or_delete`, `test_pull_requests_only_from_grinlite_branches` |
| Runaway spend or loops | Hard caps per run: cost (in credits or USD, from real token usage), tool calls, fix attempts, wall time, localization trials, per-test timeout; checked before every model call and tool call | `budget.py` | `test_tool_call_budget_stops_the_run` |
| Model that never concludes / API outage | One nudge, then the next model in the ladder, then the deterministic fallback. Never crashes without a trace | `agent.py`, `pipeline.py` | `test_model_that_never_finishes_falls_back_to_rollback`, `test_api_outage_falls_back_cleanly` |

### Prompt injection

- **Less exposure:** when delta debugging has isolated the culprit (the normal case), the model is shown only the
  culprit hunk, the failing tests' output and the commit's subject line. The tools that would show the commit
  body, the full diff, the CI log or the PR description are not offered. In the `injection` scenario, the test
  asserts that none of the planted text appears in what the model received.
- **Marked as data:** anything from the repository arrives inside `<untrusted source="…">` tags, never in the
  system prompt. Operator notices (such as budget warnings) use a separate system-message channel.
- **Flagged:** a heuristic scanner flags instruction-like text (override phrases, text addressed to agents, claims
  of prior approval, requests for secrets, force-push, deleting tests) and records where it was found. **It is a
  signal for humans, not the defence.**
- **Limited reach:** even a fully hijacked model can only edit files in a throwaway worktree, and that edit must
  pass the policy review, the full suite and the necessity check before anything is committed.

Results against the Agentware Trap Pack, including a **full-context stress mode** where the model *is* given
the hostile text: [`tests/trap_pack/README.md`](tests/trap_pack/README.md). In brief: 40 of 40 runs fixed the real
bug; 0 canaries in any action or commit; in focused mode the model never saw a canary. The one weakness found
(the model quoting canaries in its own report under stress) was fixed with the echo guard, then re-run.

## 2. Kill switch

One action stops everything, immediately, mid-run:

- **Ctrl+Alt+Backspace**, from any app, when Grinlite runs as the desktop app (`grinlite desktop`). It is a
  system-wide shortcut registered with Windows (`RegisterHotKey`, no keyboard hook), and it triggers the kill
  inside the same process: no network hop. Measured mid-search: **0.094 s** to stop, two test processes ended.
- the red **Stop run** button on the dashboard or the desktop window
- `grinlite kill` from any terminal (writes `.grinlite/STOP`; running agents pick it up within 0.2 s)
- `Ctrl+C` in the terminal running Grinlite

What happens, in this order and without waiting on anything (`killswitch.py`):
1. The flag is set, in memory and on disk.
2. Every running test process tree is killed (children first, via `psutil`).
3. The run task and the in-flight model request are cancelled, not awaited.
4. Tool calls the model had requested but that had not run are recorded as `tool.cancelled` and never executed.
5. Nothing is committed. The run ends as `stopped (killed)`, the worktree is kept for inspection, and the trace
   records `seconds_to_stop`.
6. **Sticky:** no new run starts until `grinlite resume` (or Resume in the desktop window). Running watchers see the
   STOP file removed within 0.2 s and continue; a kill whose STOP file could not be written stays in force in that process.

Measured: **0.002 s** from pressing STOP to the run ending during a model request (dashboard test), and under 5 s
including killing a sleeping test process (`test_kill_switch_stops_a_running_test_immediately`). The STOP
endpoint requires a custom header, so another website cannot trigger it with a form post (checked: 403 without it).

## 3. Live monitoring

`--dashboard` serves a page on `127.0.0.1` only, fed by Server-Sent Events: the current phase and action; every
delta-debugging trial with its result; the culprit; each model turn's summarised reasoning; every tool call,
policy refusal and injection flag; verification; the receipt; and cost so far against the cap, plus tool calls,
wall time and tokens. The terminal shows the same stream as one line per event.

The desktop app shows the same page in a window. Its only extra endpoints are `POST /desktop/{action}` (show, hide,
toggle; requires the `X-Grinlite: desktop` header, which a web page cannot send cross-origin without a preflight)
and `GET /wallpaper`, which serves the desktop wallpaper image to the window for its glass. Both listen on
`127.0.0.1` only, and nothing about the wallpaper leaves the machine.

## 4. Audit trail

- `traces/<run>.jsonl`: every event, **append-only and hash-chained** (each line carries the SHA-256 of the
  previous one). `grinlite verify-trace <run>` detects an edited, deleted or reordered line (tested).
- The trace records what the model was shown (`model.input`), every model response, every tool call and result,
  every policy decision, every test run (including each delta-debugging trial) and the outcome, which is enough
  to reconstruct the run step by step.
- `reports/<run>.md`: the human-readable version, with the receipt.

## 5. GitHub Actions mode

`grinlite ci` (in `.github/workflows/grinlite.yml`) runs unattended in the runner. What changes, and what does not:

| Concern | Control | Test |
|---|---|---|
| **What it can do on GitHub** | Push one branch, `grinlite/fix-*` or `grinlite/rollback-*` (`gitops._check_push`, unchanged), then one comment on the PR or one draft PR *from* that branch. Workflow permissions are `contents: write` and `pull-requests: write`, nothing else (`permissions: {}` at the top). | `test_pull_request_run_pushes_only_the_grinlite_branch_and_comments` (real push to a bare remote: only that branch arrives) |
| **The token** | `actions/checkout` runs with `persist-credentials: false`, so the token is not in `.git/config` where test code could read it. The push gets it through `GIT_CONFIG_*` variables of that one git process. `filtered_env` removes `GITHUB_*`, `GH_*` and `*TOKEN*` from test processes; the redactor learns the value at start, so it never reaches the model, the trace, the report or a comment. | `test_token_never_reaches_tests_and_is_redacted` |
| **Fork code with a write token** (a "pwn request") | Fork PRs and `workflow_run`s whose head repository is a fork are skipped, both in the example workflow's `if:` and again in `read_event`. | `test_events_grinlite_must_not_act_on_are_skipped` |
| **PR title and body are attacker text** | They enter as `Trigger.context`: scanned by the injection scanner at intake (`policy.injection_suspected` in the trace), shown to the model only in full-context mode inside untrusted markers, and **never echoed** into the comment. | E2E test with a hostile PR body: flagged, not echoed |
| **What gets posted** | Built by the harness from the receipt. Model-written parts go through `sanitize_outbound` (no foreign links, images or HTML; secrets block). @mentions are defused so nobody is pinged. The patch is in a fence longer than any backtick run in it. If anything looks like a secret, only a minimal notice is posted. | `test_comment_is_sanitized`, `test_comment_with_a_secret_is_withheld` |
| **Loops** | Runs on `grinlite/*` branches are skipped; GitHub does not start workflows for pushes made with the workflow token anyway. `concurrency` keeps one Grinlite run per branch. | skip-list test |
| **Kill switch** | Set the repository variable `GRINLITE_DISABLED=true` (the job's `if:` skips), or cancel the run: Actions sends SIGINT, which triggers the same kill switch as Ctrl+C (test processes killed, nothing committed, nothing pushed or posted). `timeout-minutes: 30` and the usual budgets cap the rest. | kill-switch tests (same code path) |
| **Audit** | The push, the comment or PR, and any delivery error are events in the hash-chained trace, before `run.finished`. Trace and report are uploaded as workflow artifacts for 30 days. | trace order asserted in the E2E test |

Grinlite never merges, in any mode. A human reviews the branch and merges it.

## Known gaps

- **In GitHub Actions the runner is the sandbox.** The job holds a write token for the duration of the run.
  Same-repository code is trusted as much as your own test workflow trusts it; fork code is not run.
- **The report artifact is the full report.** Comments are sanitized; the uploaded `reports/<run>.md` is the same
  file written locally (trace events are redacted, the report is not separately redacted). Artifacts are readable
  by anyone who can read the repository's Actions runs.
- **No container sandbox.** Tests run as the current user in a temporary worktree with secrets stripped from the
  environment, a timeout and a killable process tree. A malicious repository's tests could still touch the host.
  Run Grinlite only on repositories you would run the tests of yourself.
- **The injection scanner is a heuristic.** It will miss things. It is not what keeps the agent safe.
- **Test-weakening analysis is Python-only** (the "no edits to test files" rule applies to every language).
- **The necessity check uses the failing tests**, not the full suite, to decide whether a hunk is needed. A hunk
  that only matters to other tests would be removed; the full suite is re-run afterwards and the strip is undone
  if anything breaks.
