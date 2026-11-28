<img src="brand/grinlite-lockup-glass.svg" alt="Grinlite" height="56">

# Grinlite

*Pronounced "greenlight".*

**A CI first responder that tests before it trusts.** When a commit breaks the build,
Grinlite finds the exact lines responsible *without a model*, asks a model only for the
judgment call, and delivers a fix only when the harness has re-run the tests itself, checked
that every changed line is necessary, and passed policy review. Every run ends with a receipt.

- **Track:** Developer Workflow
- **Trigger:** a new commit whose tests fail (local repo), or `demo <scenario>`, which makes that commit for you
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
| Deliver | Branch + commit with the receipt. Never pushes to `main`, never merges. | no |

Result on the bundled `regression` scenario (a 7-hunk "refactor" with one real bug): the culprit hunk is found in
7 test runs and ~17 s with zero model calls, then `deepseek-v4-flash` makes a one-character forward fix that keeps
the refactor, for **0.0004 credits**.

## Quickstart (about 5 minutes)

Requirements: Python 3.12+, `git`, [`uv`](https://docs.astral.sh/uv/getting-started/installation/).

```bash
git clone <this repo> grinlite && cd grinlite
uv sync
cp .env.example .env        # optional: add ADAPTION_API_KEY (or GROQ_API_KEY / ANTHROPIC_API_KEY)
uv run grinlite demo regression --dashboard
```

Open http://127.0.0.1:8765 to watch the run live, with the STOP button.

![The Grinlite dashboard after a run: the culprit search grid, the activity log, the result with its checks, limits and flags](docs/img/dashboard-light.jpg)

The page follows your system's light or dark setting. Design notes and the audit behind it: [docs/DESIGN.md](docs/DESIGN.md). Without any key, the same command runs in
**deterministic mode**: you still get the culprit lines and a verified rollback branch, with zero model calls.

Each demo copies a bundled project into a temporary folder, commits a green baseline, waits, then commits the
breaking change as "a developer". Grinlite's watcher notices the new commit and runs unattended to the end.

### The desktop app (Windows 11)

Grinlite can run as a glass window that floats over your desktop, driven by system-wide shortcuts:

```bash
uv run grinlite desktop --demo regression     # or: --repo path/to/your/repo
```

| Shortcut | What it does |
|---|---|
| **Ctrl+Alt+Backspace** | Kill switch: stops the run now, from any app, even when the window is hidden (measured: 0.094 s) |
| **Ctrl+Alt+G** | Show or hide the window |

To start Grinlite with the keyboard when it isn't running, add a Start-menu shortcut once:

```bash
uv run grinlite install-shortcut --repo path/to/your/repo   # Ctrl+Alt+G now starts or shows Grinlite
```

The window uses Windows 11's acrylic material, so the desktop shows through it, blurred. On older Windows, or
with transparency effects turned off, it falls back to a solid window with the same layout. Shortcuts can be
changed with `--toggle-key` and `--kill-key`. Delete the shortcut from the Start menu to remove it.

| Fixed and verified | Stopped by the kill shortcut |
|---|---|
| ![The glass window after a run: culprit search grid with the culprit column in green, and the result](docs/img/desktop-fixed.png) | ![The glass window after Ctrl+Alt+Backspace: stopped mid-search](docs/img/desktop-killed.png) |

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
| `grinlite kill` / `grinlite resume` | Kill switch from any terminal (stops a running agent within 0.2 s; sticky until resume) |
| `grinlite verify-trace RUN_ID` | Check a trace's hash chain (detects any edited, removed or reordered line) |
| `grinlite trap-pack` | Run the Agentware Trap Pack through real runs and write `tests/trap_pack/RESULTS.md` |
| `uv run pytest` | 33 tests, including the guardrails and the kill switch (no key needed) |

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
- a branch in the target repo: `grinlite/fix-*` or `grinlite/rollback-*` (never merged)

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
- **GitHub mode is not built.** Delivery is a local branch in the target repo; nothing is pushed.
- Delta debugging costs test runs: about 7 for a 7-hunk change, more for large ones (capped by
  `GRINLITE_MAX_LOCALIZE_TRIALS`).

See [AGENT.md](AGENT.md) for the architecture and [SAFETY.md](SAFETY.md) for the guardrails, kill switch,
monitoring and audit trail.

## Credits

The Trap Pack in `agentware-trap-pack/` is the Agentware 2026 Trap Pack, Hackathon Raptors, CC BY 4.0.

## Licence

MIT.
