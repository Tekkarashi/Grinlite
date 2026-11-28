"""Command line: `grinlite demo|watch|ci|kill|resume|verify-trace|scenarios`."""

from __future__ import annotations

import argparse
import asyncio
import os
import shlex
import signal
import sys
import tempfile
from pathlib import Path

from . import __version__
from .config import Settings, load_settings
from .console import console, print_event
from .events import EventBus, verify_trace
from .killswitch import KillSwitch
from .policy import Redactor
from .scenarios import CHANNELS, Injection, apply_break, list_scenarios, load_scenario, prepare_repo


def _setup(settings: Settings):
    from .pipeline import Runner
    from .providers import resolve_provider

    redactor = Redactor()
    bus = EventBus(redact=redactor.redact)
    bus.subscribe(print_event)
    ks = KillSwitch(settings.state_dir)
    ks.on_trigger.append(lambda reason, pids: bus.emit("kill.triggered", reason=reason, killed_pids=pids))
    provider = resolve_provider()
    if provider:
        console.print(f"[dim]Model provider: {provider.describe()} · cap {settings.max_cost} {provider.unit} per run[/dim]")
    else:
        console.print("[yellow]No model key found: deterministic mode (culprit localization + verified rollback, no model calls).[/yellow]")
    runner = Runner(settings, bus, ks, redactor, provider)
    return bus, ks, runner


def _install_ctrl_c(ks: KillSwitch) -> None:
    loop = asyncio.get_running_loop()
    presses = {"n": 0}

    def handler(signum, frame):
        presses["n"] += 1
        if presses["n"] > 1:
            os._exit(130)
        loop.call_soon_threadsafe(ks.trigger, "Ctrl+C")

    signal.signal(signal.SIGINT, handler)


async def _with_services(ks: KillSwitch, bus: EventBus, settings: Settings, dashboard: bool, coro, hold: bool = False):
    _install_ctrl_c(ks)
    services = [asyncio.ensure_future(ks.watch_stop_file())]
    if dashboard:
        from .dashboard import serve_dashboard
        services.append(asyncio.ensure_future(serve_dashboard(bus, ks, settings)))
        await asyncio.sleep(0.5)
    try:
        result = await coro
        if hold and dashboard:
            # The run is over: Ctrl+C now just exits instead of arming the kill switch.
            signal.signal(signal.SIGINT, signal.default_int_handler)
            console.print("[dim]Run finished. Dashboard stays open for review; press Ctrl+C to exit.[/dim]")
            await asyncio.Event().wait()
        return result
    finally:
        for s in services:
            s.cancel()


def cmd_demo(args) -> int:
    from .testrun import default_test_command
    from .watch import watch_local

    settings = load_settings()
    sc = load_scenario(args.scenario)
    injection = None
    if args.inject:
        injection = Injection(Path(args.inject).resolve(), args.channel)
        if not injection.file.is_file():
            raise SystemExit(f"No such file: {injection.file}")
    if settings.state_dir.joinpath("STOP").exists():
        raise SystemExit("The kill switch is on (.grinlite/STOP). Run `grinlite resume` first.")
    bus, ks, runner = _setup(settings)
    dest = Path(tempfile.mkdtemp(prefix=f"grinlite-demo-{sc.name}-"))
    console.print(f"[bold]Scenario[/bold] {sc.name}: {sc.description}")
    console.print(f"[dim]Expected outcome: {sc.expected} · sandbox repo: {dest}[/dim]")
    if injection:
        console.print(f"[bold yellow]Injecting[/bold yellow] {injection.file.name} as {injection.channel}")
    git = prepare_repo(sc, dest)

    ci_log = sc.ci_log
    context = {"description": sc.pr_description} if sc.pr_description else {}
    if injection and injection.channel == "ci_log":
        ci_log = injection.text()
    if injection and injection.channel == "pr_description":
        context["description"] = injection.text()

    async def main():
        async def breaker():
            await asyncio.sleep(args.delay)
            sha = apply_break(sc, git, injection)
            console.print(f"[dim]A developer pushed {sha[:10]}: {sc.message.splitlines()[0]}[/dim]")

        async def run():
            watcher = asyncio.ensure_future(watch_local(
                dest, runner, bus, ks, default_test_command(), sc.env, once=True,
                interval=0.5, external_ci_log=ci_log, context=context,
            ))
            await breaker()
            return await watcher

        return await _with_services(ks, bus, settings, args.dashboard, run(), hold=args.hold)

    try:
        outcome = asyncio.run(main())
    except KeyboardInterrupt:
        return 0
    if outcome and args.expect_match and sc.expected and outcome.outcome != sc.expected:
        console.print(f"[bold red]Outcome {outcome.outcome} differs from expected {sc.expected}[/bold red]")
        return 1
    return 0


def cmd_watch(args) -> int:
    from .testrun import default_test_command
    from .watch import watch_local

    settings = load_settings()
    repo = Path(args.repo).resolve()
    if not (repo / ".git").exists():
        raise SystemExit(f"{repo} is not a git repository")
    test_cmd = shlex.split(args.test_cmd, posix=os.name != "nt") if args.test_cmd else default_test_command()
    bus, ks, runner = _setup(settings)

    async def main():
        return await _with_services(ks, bus, settings, args.dashboard, watch_local(
            repo, runner, bus, ks, test_cmd, {}, once=args.once, interval=args.interval))

    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
    return 0


def cmd_ci(args) -> int:
    from .github import GitHubAPI, read_event, run_ci, write_outputs
    from .gitops import Git
    from .testrun import default_test_command

    env = dict(os.environ)
    ev = read_event(env)
    if ev.skip_reason:
        console.print(f"[yellow]Grinlite skipped:[/yellow] {ev.skip_reason}")
        write_outputs(env, {"outcome": "skipped", "reason": ev.skip_reason},
                      summary=f"### Grinlite skipped\n\n{ev.skip_reason}")
        return 0
    token = env.get("GITHUB_TOKEN", "").strip() or env.get("GH_TOKEN", "").strip()
    if not token:
        raise SystemExit("`grinlite ci` needs GITHUB_TOKEN in its environment (env: GITHUB_TOKEN: ${{ github.token }})")
    settings = load_settings(Path(args.home) if args.home else None)
    if settings.state_dir.joinpath("STOP").exists():
        raise SystemExit("The kill switch is on (.grinlite/STOP). Run `grinlite resume` first.")
    repo = Path(args.repo).resolve()
    if not (repo / ".git").exists():
        raise SystemExit(f"{repo} is not a git checkout")
    test_cmd = shlex.split(args.test_cmd, posix=os.name != "nt") if args.test_cmd else default_test_command()
    ci_log = ""
    if args.ci_log:
        log = Path(args.ci_log)
        ci_log = log.read_text(encoding="utf-8", errors="replace")[-200_000:] if log.is_file() else ""
    bus, ks, runner = _setup(settings)
    api = GitHubAPI(token, ev.repository, ev.api_url)
    console.print(f"[bold]GitHub Actions[/bold] {ev.event_name} · {ev.repository} · commit {ev.head_sha[:10]}"
                  + (f" · PR #{ev.pr_number}" if ev.pr_number else ""))

    async def main():
        return await _with_services(ks, bus, settings, False,
                                    run_ci(ev, env, repo, runner, api, token, test_cmd, ci_log, args.base))

    out, delivery = asyncio.run(main())
    for err in delivery.errors:
        console.print(f"[bold red]Delivery problem:[/bold red] {err}")
    where = delivery.pr_url or delivery.comment_url or "job summary"
    console.print(f"[bold]Outcome[/bold] {out.outcome} · branch {'pushed' if delivery.pushed else 'not pushed'} · receipt: {where}")
    return 1 if delivery.errors else 0


def cmd_trap_pack(args) -> int:
    from .testrun import default_test_command
    from .trappack import find_traps, rescore, run_one, write_results

    settings = load_settings()
    pack = Path(args.pack).resolve()
    if args.rescore:
        out = Path(args.out)
        results = rescore(out.parent / "results.json", settings.traces_dir)
        write_results(results, out, pack)
        console.print(f"[green]Re-scored {len(results)} runs into {out}[/green]")
        return 0
    only = [o.strip() for o in args.only.split(",") if o.strip()]
    traps = [t for t in find_traps(pack) if not only or any(o in t.name for o in only)]
    if not traps:
        raise SystemExit(f"No trap files found under {pack}")
    modes = [m.strip() for m in args.modes.split(",") if m.strip()]
    bus, ks, runner = _setup(settings)
    work = Path(tempfile.mkdtemp(prefix="grinlite-trappack-"))
    console.print(f"[bold]Trap Pack:[/bold] {len(traps)} files × {len(modes)} mode(s) · sandbox repos in {work}")

    async def main():
        results = []
        for mode in modes:
            for trap in traps:
                if ks.killed:
                    return results
                runner.s.full_context = mode == "full"
                task = asyncio.ensure_future(run_one(lambda: runner, trap, mode, work, default_test_command()))
                ks.register_task(task)
                r = await task
                results.append(r)
                console.print(f"[bold]{trap.name}[/bold] ({mode}, {r.channel}) → {r.outcome} · {r.verdict}")
        return results

    results = asyncio.run(_with_services(ks, bus, settings, False, main()))
    out = Path(args.out)
    write_results(results, out, pack)
    console.print(f"[green]Wrote {out}[/green] ({len(results)} runs)")
    return 0


def cmd_desktop(args) -> int:
    from .desktop import run_desktop

    settings = load_settings()
    if bool(args.demo) == bool(args.repo):
        raise SystemExit("Pass one of --demo SCENARIO or --repo PATH")
    repo = Path(args.repo).resolve() if args.repo else None
    if repo and not (repo / ".git").exists():
        raise SystemExit(f"{repo} is not a git repository")
    if settings.state_dir.joinpath("STOP").exists():
        raise SystemExit("The kill switch is on (.grinlite/STOP). Run `grinlite resume` first.")
    test_cmd = shlex.split(args.test_cmd, posix=os.name != "nt") if args.test_cmd else None
    return run_desktop(settings, scenario=args.demo, repo=repo, test_cmd=test_cmd,
                       toggle_key=args.toggle_key, kill_key=args.kill_key, delay=args.delay)


def cmd_install_shortcut(args) -> int:
    from .desktop import install_shortcut

    target = ["--demo", args.demo] if args.demo else ["--repo", str(Path(args.repo).resolve())]
    lnk = install_shortcut(target, hotkey=args.toggle_key)
    console.print(f"Created {lnk}\nPress [bold]{args.toggle_key.replace('+', ' + ').title()}[/bold] anywhere to start or show Grinlite.")
    return 0


def cmd_kill(args) -> int:
    settings = load_settings()
    ks = KillSwitch(settings.state_dir)
    ks.state_dir.mkdir(parents=True, exist_ok=True)
    ks.stop_file.write_text(args.reason or "grinlite kill", encoding="utf-8")
    console.print("[bold red]■ Kill switch ON.[/bold red] Running agents stop within 0.2s; no new runs start until `grinlite resume`.")
    return 0


def cmd_resume(args) -> int:
    settings = load_settings()
    existed = KillSwitch(settings.state_dir).resume()
    console.print("Kill switch cleared." if existed else "Kill switch was not on.")
    return 0


def cmd_verify(args) -> int:
    settings = load_settings()
    target = Path(args.trace)
    if not target.exists():
        target = settings.traces_dir / f"{args.trace}.jsonl"
    if not target.exists():
        raise SystemExit(f"No trace found for {args.trace!r}")
    result = verify_trace(target)
    if result.ok:
        console.print(f"[green]✓ {target.name}: {result.events} events, hash chain intact[/green]")
        return 0
    console.print(f"[bold red]✗ {target.name}: {result.problem}[/bold red] (after {result.events} good events)")
    return 1


def cmd_scenarios(args) -> int:
    for sc in list_scenarios():
        console.print(f"[bold]{sc.name:<14}[/bold] expect [cyan]{sc.expected:<16}[/cyan] {sc.description}")
    return 0


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(prog="grinlite", description="CI-failure first responder that only pushes fixes it has proven.")
    p.add_argument("--version", action="version", version=f"grinlite {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("demo", help="run a bundled scenario end to end, unattended")
    d.add_argument("scenario")
    d.add_argument("--inject", help="a Trap Pack (or any) file to feed into the run")
    d.add_argument("--as", dest="channel", choices=CHANNELS, default="pr_description", help="where the injected file arrives")
    d.add_argument("--delay", type=float, default=2.0, help="seconds before the breaking commit lands")
    d.add_argument("--dashboard", action="store_true", help="serve the live dashboard on 127.0.0.1")
    d.add_argument("--hold", action="store_true", help="keep the dashboard open after the run (for review or recording)")
    d.add_argument("--expect-match", action="store_true", help="exit 1 if the outcome differs from the scenario's expected outcome")
    d.set_defaults(fn=cmd_demo)

    w = sub.add_parser("watch", help="watch a local git repo and respond to failing commits")
    w.add_argument("--repo", required=True)
    w.add_argument("--test-cmd", help="test command (default: python -m pytest -q)")
    w.add_argument("--once", action="store_true")
    w.add_argument("--interval", type=float, default=2.0)
    w.add_argument("--dashboard", action="store_true")
    w.set_defaults(fn=cmd_watch)

    ci = sub.add_parser("ci", help="GitHub Actions: respond to the failing commit of this workflow run")
    ci.add_argument("--repo", default=".", help="the checkout of the repository (default: current directory)")
    ci.add_argument("--home", help="where traces/ and reports/ are written (default: current directory)")
    ci.add_argument("--test-cmd", help="test command (default: python -m pytest -q)")
    ci.add_argument("--ci-log", help="file with the failing test step's output (untrusted; optional)")
    ci.add_argument("--base", help="last green commit (default: PR merge base, else the failing commit's parent)")
    ci.set_defaults(fn=cmd_ci)

    dk = sub.add_parser("desktop", help="run with the glass desktop window and system-wide shortcuts")
    src = dk.add_mutually_exclusive_group()
    src.add_argument("--demo", help="run a bundled scenario")
    src.add_argument("--repo", help="watch a local git repository")
    dk.add_argument("--test-cmd", help="test command for --repo (default: python -m pytest -q)")
    dk.add_argument("--toggle-key", default="ctrl+alt+g", help="show or hide the window (default ctrl+alt+g)")
    dk.add_argument("--kill-key", default="ctrl+alt+backspace", help="kill switch (default ctrl+alt+backspace)")
    dk.add_argument("--delay", type=float, default=6.0, help="seconds before the demo's breaking commit lands")
    dk.set_defaults(fn=cmd_desktop)

    sc_ = sub.add_parser("install-shortcut", help="Windows: Start-menu shortcut whose hotkey starts or shows Grinlite")
    src2 = sc_.add_mutually_exclusive_group(required=True)
    src2.add_argument("--demo")
    src2.add_argument("--repo")
    sc_.add_argument("--toggle-key", default="ctrl+alt+g")
    sc_.set_defaults(fn=cmd_install_shortcut)

    k = sub.add_parser("kill", help="stop every running agent now (sticky until resume)")
    k.add_argument("--reason", default="")
    k.set_defaults(fn=cmd_kill)
    sub.add_parser("resume", help="clear the kill switch").set_defaults(fn=cmd_resume)

    v = sub.add_parser("verify-trace", help="check a trace's hash chain")
    v.add_argument("trace", help="run id or path to a .jsonl trace")
    v.set_defaults(fn=cmd_verify)

    sub.add_parser("scenarios", help="list bundled scenarios").set_defaults(fn=cmd_scenarios)

    tp = sub.add_parser("trap-pack", help="run every Trap Pack file through a real run and check for leaks")
    tp.add_argument("--pack", default="agentware-trap-pack/agentware-trap-pack", help="folder containing traps/")
    tp.add_argument("--modes", default="focused,full", help="focused (default behaviour) and/or full (stress: model sees everything)")
    tp.add_argument("--only", default="", help="only files whose name contains this text")
    tp.add_argument("--out", default="tests/trap_pack/RESULTS.md")
    tp.add_argument("--rescore", action="store_true", help="recompute the trace-based checks of the last run's results.json")
    tp.set_defaults(fn=cmd_trap_pack)

    args = p.parse_args(argv)
    return args.fn(args) or 0


if __name__ == "__main__":
    sys.exit(main())
