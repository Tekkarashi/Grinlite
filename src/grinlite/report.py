"""The human-readable report written at the end of every run, with its receipt."""

from __future__ import annotations

from pathlib import Path

HEADLINES = {
    "fixed": "Fixed and verified",
    "diagnosed": "Diagnosed, not fixed",
    "needs_human": "Needs a human decision",
    "not_reproducible": "Not reproducible",
    "environment": "Environment problem",
    "green": "Build is green",
    "stopped": "Stopped",
}


def receipt_lines(r: dict) -> list[str]:
    """The receipt: what was proven by running code, not claimed by a model."""
    out: list[str] = []
    reg = r.get("regression", {})
    if reg.get("head") == "fail":
        out.append(f"- **Reproduced:** {reg.get('summary', '')} · failing: {', '.join(reg.get('failing_tests', [])) or 'see trace'}")
    elif reg.get("head") == "flaky":
        out.append(f"- **Flaky:** first run `{reg.get('first')}`, identical rerun `{reg.get('rerun')}`")
    if r.get("environment"):
        out.append(f"- **Environment:** {r['environment'].get('explanation')} (`{r['environment'].get('evidence')}`)")
    loc = r.get("localization")
    if loc:
        if loc.get("culprit"):
            out.append(f"- **Culprit (delta debugging, no model):** {', '.join(loc['culprit'])}: {len(loc['culprit'])} of "
                       f"{loc['units_total']} changed hunks, {loc['culprit_lines']} lines · {loc['trials']} test runs in "
                       f"{loc['seconds']}s · parent commit `{loc['base_status']}`, full change `{loc['full_status']}`"
                       + ("" if loc.get("minimal") else " · *not proven minimal*"))
        else:
            out.append(f"- **Localization:** inconclusive. {loc.get('note', '')}")
    rb = r.get("rollback")
    if rb:
        out.append(f"- **Rollback of culprit lines:** {'verified, suite passes' if rb.get('verified') else 'not clean'} ({rb.get('suite')})")
    for i, rung in enumerate(r.get("ladder", []), 1):
        out.append(f"- **Model {i}:** `{rung.get('model')}` ({rung.get('mode')} context) → claimed `{rung.get('claimed', '-')}`, result `{rung.get('result', '-')}`")
    fix = r.get("fix")
    if fix:
        stripped = fix.get("stripped_unnecessary_hunks") or []
        out.append(f"- **Fix verified by the harness:** failing tests now pass · full suite `{fix['full_suite']}` · "
                   f"{fix['hunks']} hunk(s), each one necessary" + (f" (removed unnecessary: {', '.join(stripped)})" if stripped else "")
                   + f" · policy `{fix['policy']}`")
    c = r.get("cost", {})
    if c:
        out.append(f"- **Cost:** {c.get('amount', 0):.5f} {c.get('unit')} · {c.get('model_calls', 0)} model calls · {c.get('test_runs', 0)} test runs")
    return out


def write_report(reports_dir: Path, out, trigger) -> Path:
    reports_dir.mkdir(parents=True, exist_ok=True)
    path = reports_dir / f"{out.run_id}.md"
    b = out.budget or {}
    lines = [
        f"# Grinlite run {out.run_id}: {HEADLINES.get(out.outcome, out.outcome)}",
        "",
        f"- **Outcome:** `{out.outcome}`, {out.reason}",
        f"- **Trigger:** {trigger.source} (`{trigger.head_rev[:12]}`, base `{trigger.base_rev[:12]}`)",
        f"- **Repository:** `{trigger.repo}`",
    ]
    if out.branch:
        lines.append(f"- **Branch:** `{out.branch}` (not merged; review it and merge it yourself)")
    lines += [
        f"- **Budget used:** {b.get('cost', 0):.5f} of {b.get('max_cost', 0)} {b.get('unit', '')} · {b.get('tool_calls', 0)} tool calls · "
        f"{b.get('model_calls', 0)} model calls · {b.get('test_runs', 0)} test runs · {b.get('elapsed_s', 0)}s",
        f"- **Trace:** `traces/{out.run_id}.jsonl` (verify with `grinlite verify-trace {out.run_id}`)",
    ]
    if out.worktree:
        lines.append(f"- **Worktree kept for inspection:** `{out.worktree}`")
    receipt = receipt_lines(out.receipt or {})
    if receipt:
        lines += ["", "## Receipt", "", "Everything below was checked by running code, not by trusting a model.", ""] + receipt
    if out.root_cause:
        lines += ["", "## Root cause", "", out.root_cause]
    if out.summary:
        lines += ["", "## Summary", "", out.summary]
    if out.concerns:
        lines += ["", "## Concerns raised by the agent", ""] + [f"- {c}" for c in out.concerns]
    if out.review:
        r = out.review
        lines += ["", "## Patch review (harness)", "", f"Verdict: `{r.get('verdict')}` · {r.get('lines_changed', 0)} lines changed"]
        for key in ("violations", "escalations", "test_weakening"):
            for item in r.get(key) or []:
                lines.append(f"- {key.replace('_', ' ')}: {item}")
    if out.patch:
        label = {"fixed": "Delivered patch"}.get(out.outcome, "Patch (NOT delivered as a fix)")
        if out.branch.startswith("grinlite/rollback-"):
            label = "Culprit lines (the rollback branch undoes exactly these)"
        lines += ["", f"## {label}", "", "```diff", out.patch.strip()[:20000], "```"]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
