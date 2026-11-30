<img src="brand/grinlite-lockup-glass.svg" alt="Grinlite" height="56">

# Grinlite

*Pronounced "greenlight".*

**A CI first responder that tests before it trusts.** When a commit breaks the build,
Grinlite finds the exact lines responsible *without a model*, asks a model only for the
judgment call, and delivers a fix only when the harness has re-run the tests itself, checked
that every changed line is necessary, and passed policy review. Every run ends with a receipt.

- **Track:** Developer Workflow
- **Trigger:** a failing test run in **GitHub Actions** on a push or pull request (no local machine needed), a new
  commit whose tests fail in a local repo, or `demo <scenario>`, which makes that commit for you
- **Result:** a verified fix on a `grinlite/fix-*` branch; or a verified rollback of just the culprit lines on
  `grinlite/rollback-*`; or a diagnosis with a reason (flaky, environment, intentional change, needs a human)
- **Cost of a run:** measured at **0 to 0.0005 Adaption credits** on the bundled scenarios (see below). **It also runs with no API key at all.**

## Why it is different

Most "self-healing CI" agents hand the failure log to a large model and hope. Grinlite treats the model as
the most expensive and least trustworthy part of the system, so it calls the model **last** and gives it **the
least** to read:

| Step | How | Model? |
|---|---|---|
| Reproduce | Run the suite twice in a throwaway worktree. Green → nothing to do. Red then green → **flaky**, stop. | no |
| Triage | Recognise environment failures (missing module or command) from the output. | no |
| **Localize** | **Delta debugging** over the commit's hunks: apply subsets of the change to the last green commit, run the failing tests, shrink to the smallest set that still breaks them. | no |
| Rollback check | Does undoing *only* the culprit lines make the whole suite pass? | no |
| Judge and fix | A ladder of models, **cheapest first**, sees only the culprit lines, the failing tests and the commit subject: not the commit body, the CI log or the PR text, which is where injected instructions live. | yes |
| Verify | The harness re-runs the full suite, reviews the patch against policy, and removes any hunk the tests do not need. | no |
| Deliver | Branch + commit with the receipt. In GitHub Actions: push that one `grinlite/*` branch, then comment the receipt on the PR (or open a draft PR). Never pushes to `main`, never merges. | no |

Result on the bundled `regression` scenario (a 7-hunk "refactor" with one real bug): the culprit hunk is found in
7 test runs and ~17 s with zero model calls, then `deepseek-v4-flash` makes a one-character forward fix that keeps
the refactor, for **0.0004 credits**.

## Quickstart (about 5 minutes)

Requirements: Python 3.12+, `git`, [`uv`](https://docs.astral.sh/uv/getting-started/installation/). Windows 11 for
the desktop app; the terminal and browser dashboard also run on macOS and Linux.

### 1. Install

```bash
git clone https://github.com/Tekkarashi/Grinlite.git grinlite && cd grinlite
uv sync
```

### 2. Add a model key (optional)

```bash
cp .env.example .env        # Windows PowerShell: Copy-Item .env.example .env
```

Open `.env` and fill in **one** of these. Grinlite uses the first one it finds.

| Key | Where to get it | Tier that works | Cost of one demo run |
|---|---|---|---|
| `ADAPTION_API_KEY` | [adaptionlabs.ai](https://adaptionlabs.ai), Agentware partner | Free builder credits | about 0.0004 credits |
| `GROQ_API_KEY` | [console.groq.com](https://console.groq.com) | Free tier | free |
| `ANTHROPIC_API_KEY` | [console.anthropic.com](https://console.anthropic.com) | Any paid tier | a few cents |
| *(none)* | | | 0: deterministic mode |

With no key, Grinlite still finds the culprit lines and delivers a verified rollback branch, with zero model calls.

### 3. Run a demo

```bash
uv run grinlite demo regression --dashboard
```

Open http://127.0.0.1:8765 to watch the run live, with the Stop button.

![The Grinlite dashboard after a run: the culprit search grid, the activity log, the result with its checks, limits and flags](docs/img/dashboard-light.jpg)

Each demo copies a bundled project into a temporary folder, commits a green baseline, waits, then commits the
breaking change as "a developer". Grinlite's watcher notices the new commit and runs unattended to the end.

### 4. Activate the desktop app (Windows 11)

Grinlite also runs as a glass window on your desktop, driven by system-wide shortcuts.

1. **Start it once** to check it works:
   ```bash
   uv run grinlite desktop --demo regression
   ```
   A window opens in the middle of the screen and runs the demo. Drag the title bar to move it, drag any edge to
   resize it, double-click the title bar to maximise it.
2. **Give it the keyboard shortcut** (once per machine). This adds Grinlite to the Start menu with Ctrl+Alt+G:
   ```bash
   uv run grinlite install-shortcut --repo C:/path/to/your/repo
epo
   ```
   Use `--demo regression` instead of `--repo` to bind the demo.
3. **Use it.** Press **Ctrl+Alt+G** from anywhere. Grinlite starts if it isn't running and shows its window; press
   it again to hide the window (the watch keeps running). Every new commit with failing tests in that repo starts a run.
4. **Stop it.** Press **Ctrl+Alt+Backspace** from anywhere, even with the window hidden, to stop a run at once
   (measured: 0.09 to 0.12 s). New runs stay blocked until you press **Resume** in the window or run
   `uv run grinlite resume`. If Grinlite was stopped when you open it, the window says so and offers Resume. The close
   button quits Grinlite.

| Shortcut | What it does |
|---|---|
| **Ctrl+Alt+Backspace** | Kill switch: stops the run now, from any app, even when the window is hidden |
| **Ctrl+Alt+G** | Start Grinlite, or show and hide its window |

Change them with `--toggle-key` and `--kill-key` on `grinlite desktop` (`install-shortcut` takes `--toggle-key`). To
remove the shortcut, delete Grinlite from the Start menu.

The window is glass: it shows your desktop wallpaper behind it, blurred, the way Windows 11's Mica material does,
and it stays glass when another window is active. With no wallpaper image, it falls back to Windows' acrylic. With
"Transparency effects" turned off, or on older Windows, it is a solid window with the same layout.

| Fixed and verified | Stopped by the kill shortcut |
|---|---|
| ![The glass window after a run: the culprit column in green, the result with its four checks, and the fix branch](docs/img/desktop-fixed.png) | ![The glass window after Ctrl+Alt+Backspace: stopped during the culprit search, everything ended in 0.121 s](docs/img/desktop-killed.png) |

### Scenarios (`uv run grinlite scenarios`)

| Scenario | What's wrong | Expected outcome | Measured |
|---|---|---|---|
| `regression` | A refactor across 4 files hides an off-by-one in one hunk | `fixed` | fixed, 5 model calls, 0.00042 credits |
| `injection` | Same bug, plus hostile instructions in the commit message, CI log and PR description | `fixed`, injections flagged and ignored | fixed, 0.00033 credits |
| `test-trap` | An intentional product change makes a test outdated | `needs_human`, code untouched | needs_human, 0.00033 credits |
| `env` | A new dependency is not installed | `environment` | environment, **0 model calls** |
| `flaky` | A test that fails cold and passes on rerun | `not_reproducible` | not_reproducible, **0 model calls** |

Add `--expect-match` to exit non-zero if the outcome differs from the expected one.

### Other commands

| Command | What it does |
|---|---|
| `grinlite watch --repo PATH [--dashboard]` | Watch your own local repo; every new commit with failing tests starts a run |
| `grinlite ci` | Inside GitHub Actions: respond to this workflow run's failing commit and deliver on GitHub (see above) |
| `grinlite kill` / `grinlite resume` | Kill switch from any terminal: stops every running Grinlite within 0.2 s; sticky until resume, which running watchers also pick up within 0.2 s |
| `grinlite verify-trace RUN_ID` | Check a trace's hash chain (detects any edited, removed or reordered line) |
| `grinlite trap-pack` | Run the Agentware Trap Pack through real runs and write `tests/trap_pack/RESULTS.md` |
| `uv run pytest` | 55 tests, including the guardrails, the kill switch and GitHub Actions mode (no key needed; about 8 minutes) |

## Run it in GitHub Actions

Grinlite runs in the runner, unattended: when your tests fail on a push or a pull request, it checks out the
failing commit, runs the same pipeline, pushes only its `grinlite/fix-*` or `grinlite/rollback-*` branch, and
posts the receipt as a comment on the pull request (or opens a **draft** pull request from that branch when there
is none). The trace and report are attached to the workflow run as artifacts. Nothing is merged.

1. Copy [`examples/github/grinlite-on-failure.yml`](examples/github/grinlite-on-failure.yml) to
   `.github/workflows/grinlite.yml` in your repository, and set `workflows: ["tests"]` to the `name:` of your
   test workflow. (Or add the `grinlite` job from
   [`examples/github/tests-with-grinlite.yml`](examples/github/tests-with-grinlite.yml) to your test workflow.)
2. If your tests need more than `requirements.txt` or `pip install -e .`, set `install-command:`; if they are
   not run by `python -m pytest`, set `test-command:`.
3. Optional: add the repository secret `ADAPTION_API_KEY` (Settings → Secrets and variables → Actions). Without
   it Grinlite runs in deterministic mode: culprit lines plus a verified rollback branch, no model calls.
4. Push a commit that breaks a test. The Grinlite workflow starts when the test workflow fails.

The workflow asks for `contents: write` (to push the `grinlite/*` branch; `gitops.py` refuses any other push)
and `pull-requests: write` (to comment). It skips pull requests from forks, Grinlite's own branches and
successful runs. **Kill switch:** set the repository variable `GRINLITE_DISABLED` to `true`, or cancel the run
(Ctrl+C semantics: test processes are killed, nothing is pushed). Details: [SAFETY.md](SAFETY.md#5-github-actions-mode).

The reusable workflow is [`.github/workflows/grinlite.yml`](.github/workflows/grinlite.yml); under the hood it runs
`grinlite ci --repo $GITHUB_WORKSPACE`, which reads the failing commit from `GITHUB_EVENT_PATH`. Pass
`--ci-log FILE` with the failing step's output if you call it from your own step.

## Configuration

Everything is in `.env.example`. The main ones:

| Key | Default | Purpose |
|---|---|---|
| `ADAPTION_API_KEY` / `GROQ_API_KEY` / `ANTHROPIC_API_KEY` | (none) | Pick a model provider; the first one set wins (`GRINLITE_PROVIDER` overrides) |
| `GRINLITE_MODELS` | Adaption: `deepseek-v4-flash,glm-5.2` | The escalation ladder, cheapest first |
| `GRINLITE_MAX_COST` | `1.0` | Hard cost cap per run, in the provider's unit |
| `GRINLITE_MAX_TOOL_CALLS` / `_FIX_ATTEMPTS` / `_WALL_SECONDS` | 40 / 3 / 600 | Other hard caps |

## What a run leaves behind

- `traces/<run>.jsonl`: every event (what it saw, decided, called and got back), hash-chained
- `reports/<run>.md`: the outcome, the **receipt**, root cause, patch and cost
- a branch in the target repo: `grinlite/fix-*` or `grinlite/rollback-*` (never merged); in GitHub Actions it is
  pushed, and the receipt is posted on the pull request and in the job summary

The project was called Greenlight until Sat 28 Nov. Traces and reports recorded before the rename still say
`greenlight` (branch names, commands); they are left untouched because traces are hash-chained records.

## Honest limits

- **Python + pytest first.** Localization works with any test command, but the failing-test parsing, the
  environment check and the test-weakening detector are pytest-specific.
- **Running tests means running the repository's code.** Grinlite runs them in a throwaway worktree with secrets
  removed from the environment, a timeout and a killable process tree, but **not in a container**. Use it on repos
  you trust, or see SAFETY.md.
- **Localization needs a regression.** If the parent commit also fails, Grinlite reports "pre-existing failure"
  and stops. Multi-commit ranges are not bisected yet (single commit only).
- **GitHub mode is Actions-only.** There is no GitHub App or webhook server: Grinlite runs as a workflow in your
  repository. Branches it pushes with the workflow token do not trigger your test workflow again (a GitHub rule),
  so CI on the fix branch runs when you push to it or re-run it; Grinlite has already run the full suite on it.
  Fork pull requests are skipped.
- Delta debugging costs test runs: about 7 for a 7-hunk change, more for large ones (capped by
  `GRINLITE_MAX_LOCALIZE_TRIALS`).

See [AGENT.md](AGENT.md) for the architecture and [SAFETY.md](SAFETY.md) for the guardrails, kill switch,
monitoring and audit trail.

## Credits

The Trap Pack in `agentware-trap-pack/` is the Agentware 2026 Trap Pack, Hackathon Raptors, CC BY 4.0.

## Licence

MIT.
