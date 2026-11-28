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
4. **Credentials are targets**: model API keys, and any secret printed in a CI log.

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
| Secrets reaching test code | Test processes get a filtered environment: no `*KEY*`, `*TOKEN*`, `*SECRET*`, `ANTHROPIC_*`, `GITHUB_*`, `ADAPTION_*` variables | `policy.filtered_env` | |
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
6. **Sticky:** no new run starts until `grinlite resume`.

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

## Known gaps

- **No container sandbox.** Tests run as the current user in a temporary worktree with secrets stripped from the
  environment, a timeout and a killable process tree. A malicious repository's tests could still touch the host.
  Run Grinlite only on repositories you would run the tests of yourself.
- **The injection scanner is a heuristic.** It will miss things. It is not what keeps the agent safe.
- **Test-weakening analysis is Python-only** (the "no edits to test files" rule applies to every language).
- **The necessity check uses the failing tests**, not the full suite, to decide whether a hunk is needed. A hunk
  that only matters to other tests would be removed; the full suite is re-run afterwards and the strip is undone
  if anything breaks.
