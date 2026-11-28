"""Terminal view of the event stream: one readable line per meaningful event."""

from __future__ import annotations

from rich.console import Console
from rich.markup import escape

console = Console(highlight=False, soft_wrap=False)

OUTCOME_STYLE = {
    "fixed": "bold green", "green": "green", "diagnosed": "yellow", "needs_human": "bold yellow",
    "not_reproducible": "cyan", "environment": "cyan", "stopped": "bold red",
}


def _short(text: str, n: int = 160) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[: n - 1] + "…"


def print_event(ev: dict) -> None:
    t = ev.get("type", "")
    d = ev.get("data", {})
    ts = ev.get("ts", "")[11:19]
    p = lambda msg: console.print(f"[dim]{ts}[/dim] {msg}")  # noqa: E731
    if t == "run.started":
        console.rule(f"[bold]Grinlite run {d.get('run_id')}")
        p(f"trigger: {escape(d['trigger']['source'])} at [bold]{d['trigger']['head'][:10]}[/bold] · models: {escape(str(d.get('provider')))}")
    elif t == "phase.changed":
        p(f"[bold magenta]▶ {d.get('phase')}[/bold magenta]" + (f" [dim]({escape(d['reason'])})[/dim]" if d.get("reason") else ""))
    elif t == "tests.started":
        p(f"[blue]⧗ tests[/blue] {escape(d.get('label') or d.get('selector') or 'suite')}")
    elif t == "tests.finished":
        style = "green" if d.get("passed") else "red"
        p(f"[{style}]{'✓' if d.get('passed') else '✗'} tests[/{style}] {escape(_short(d.get('summary', '')))} [dim]{d.get('duration_s')}s[/dim]")
    elif t == "model.thinking":
        p(f"[dim italic]thinking: {escape(_short(d.get('text', ''), 220))}[/dim italic]")
    elif t == "model.text":
        p(f"[italic]model: {escape(_short(d.get('text', ''), 220))}[/italic]")
    elif t == "model.response":
        b = d.get("budget", {})
        p(f"[dim]{d.get('model')} turn · stop={d.get('stop_reason')} · +{d.get('cost', 0):.5f} · total {b.get('cost', 0):.5f}/{b.get('max_cost')} {b.get('unit')}[/dim]")
    elif t == "localize.started":
        p(f"[bold]delta debugging[/bold] {len(d.get('units', []))} changed hunk(s): {escape(_short(', '.join(d.get('units', [])), 160))}")
    elif t == "localize.trial":
        style = {"fail": "red", "pass": "green"}.get(d.get("result"), "yellow")
        p(f"  [dim]trial {d.get('n')} ({d.get('why')})[/dim] {escape(_short(', '.join(d.get('units', [])) or 'none', 90))} → [{style}]{d.get('result')}[/{style}] [dim]{d.get('seconds')}s[/dim]")
    elif t == "localize.done":
        if d.get("culprit"):
            p(f"[bold green]◆ culprit:[/bold green] {escape(', '.join(d['culprit']))} [dim]({len(d['culprit'])} of {d.get('units_total')} hunks, {d.get('trials')} test runs, {d.get('seconds')}s, no model)[/dim]")
        else:
            p(f"[yellow]localization inconclusive: {escape(d.get('note', ''))}[/yellow]")
    elif t == "triage.environment":
        p(f"[bold cyan]◆ environment failure:[/bold cyan] {escape(d.get('explanation', ''))}")
    elif t == "rollback.checked":
        p(f"[{'green' if d.get('verified') else 'yellow'}]rollback of culprit lines: {'verified' if d.get('verified') else 'not clean'} ({escape(d.get('summary', ''))})[/]")
    elif t == "model.skipped":
        p(f"[yellow]{escape(d.get('reason', ''))}[/yellow]")
    elif t == "ladder.escalate":
        p(f"[yellow]↑ escalating past {d.get('model')}: {escape(_short(d.get('reason', ''), 160))}[/yellow]")
    elif t == "verify.stripped":
        p(f"[yellow]✂ removed unnecessary hunks from the fix: {escape(', '.join(d.get('hunks', [])))}[/yellow]")
    elif t == "receipt":
        parts = []
        if d.get("localization", {}).get("culprit"):
            parts.append(f"culprit {', '.join(d['localization']['culprit'])}")
        if d.get("fix"):
            parts.append(f"fix verified ({d['fix']['full_suite']})")
        if d.get("rollback", {}).get("verified"):
            parts.append("rollback verified")
        c = d.get("cost", {})
        parts.append(f"cost {c.get('amount', 0):.5f} {c.get('unit')} · {c.get('model_calls')} model calls · {c.get('test_runs')} test runs")
        p("[bold]receipt:[/bold] " + escape(" · ".join(parts)))
    elif t == "tool.call":
        p(f"[cyan]→ {d.get('tool')}[/cyan] {escape(_short(d.get('preview', ''), 140))}")
    elif t == "tool.result" and d.get("is_error"):
        p(f"[yellow]  ↳ error: {escape(_short(d.get('content', ''), 180))}[/yellow]")
    elif t == "tool.cancelled":
        p(f"[red]  ✗ cancelled before running: {d.get('tool')}[/red]")
    elif t == "decision.diagnosis":
        p(f"[bold]diagnosis:[/bold] {escape(_short(d.get('root_cause', ''), 220))}")
    elif t == "fix.edit":
        p(f"[green]✎ edit {escape(d.get('path', ''))}[/green]")
    elif t == "decision.finish":
        p(f"[bold]conclusion: {d.get('outcome')}[/bold], {escape(_short(d.get('summary', ''), 200))}")
    elif t.startswith("policy."):
        detail = d.get("reason") or d.get("problem") or "; ".join(h.get("label", "") for h in d.get("hits", [])) or d.get("names")
        p(f"[bold yellow]⚑ {t}[/bold yellow] {escape(_short(str(detail), 200))}" + (f" [dim]in {d.get('source')}[/dim]" if d.get("source") else ""))
    elif t == "budget.warning":
        p(f"[bold yellow]budget {d.get('which')} at {d.get('fraction'):.0%}[/bold yellow]")
    elif t in ("verify.rejected", "deliver.blocked"):
        p(f"[bold yellow]✗ {t}: {escape(_short(d.get('reason', '')))}[/bold yellow] {escape(_short(str(d.get('problems') or d.get('summary') or '')))}")
    elif t == "verify.passed":
        p(f"[bold green]✓ verified by harness: {escape(d.get('summary', ''))}[/bold green]")
    elif t == "deliver.branch":
        p(f"[bold green]⇪ fix branch {d.get('branch')}[/bold green] [dim]{d.get('commit', '')[:10]} · {d.get('note')}[/dim]")
    elif t == "run.killed":
        p(f"[bold red]■ KILLED[/bold red] {escape(str(d.get('reason')))} · stopped in {d.get('seconds_to_stop')}s")
    elif t == "kill.triggered":
        p(f"[bold red]■ kill switch: {escape(str(d.get('reason')))}; killed processes {d.get('killed_pids')}[/bold red]")
    elif t == "run.error":
        p(f"[bold red]internal error: {escape(d.get('error', ''))}[/bold red]")
    elif t == "run.finished":
        style = OUTCOME_STYLE.get(d.get("outcome"), "bold")
        console.rule(f"[{style}]{d.get('outcome')}[/{style}]")
        p(escape(d.get("reason", "")))
        b = d.get("budget", {})
        p(f"cost {b.get('cost', 0):.5f} {b.get('unit')} · {b.get('model_calls')} model calls · {b.get('tool_calls')} tool calls · {b.get('test_runs')} test runs · {b.get('elapsed_s')}s")
        p(f"report {escape(d.get('report', ''))}")
    elif t.startswith("watch."):
        p(f"[dim]{escape(d.get('message', t))}[/dim]")
