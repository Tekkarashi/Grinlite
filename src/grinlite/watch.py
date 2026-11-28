"""Triggers. Local mode: poll a repository's HEAD; a new commit starts a run."""

from __future__ import annotations

import asyncio
from pathlib import Path

from .events import EventBus
from .gitops import Git, GitError
from .killswitch import KillSwitch
from .pipeline import Outcome, Runner, Trigger


async def watch_local(
    repo: Path,
    runner: Runner,
    bus: EventBus,
    ks: KillSwitch,
    test_cmd: list[str],
    test_env: dict[str, str],
    once: bool = False,
    interval: float = 1.0,
    external_ci_log: str = "",
    context: dict[str, str] | None = None,
) -> Outcome | None:
    git = Git(repo)
    last = git.head()
    bus.emit("watch.waiting", message=f"watching {repo} (HEAD {last[:10]}); a new commit with failing tests starts a run")
    paused_logged = False
    while True:
        if ks.killed:  # sticky: no new runs until `grinlite resume`
            if not paused_logged:
                bus.emit("watch.paused", message="kill switch is on: not starting new runs (run `grinlite resume`)")
                paused_logged = True
            if once:
                return None
            await asyncio.sleep(interval)
            continue
        paused_logged = False
        try:
            head = git.head()
        except GitError as exc:
            bus.emit("watch.error", message=f"cannot read HEAD: {exc}")
            await asyncio.sleep(interval)
            continue
        if head != last:
            try:
                base = git.run("rev-parse", f"{head}~1").strip()
            except GitError:
                base = head
            subject = git.run("log", "-n1", "--format=%s", head).strip()
            bus.emit("watch.trigger", message=f"new commit {head[:10]}: {subject[:80]}")
            trigger = Trigger(
                repo=repo, head_rev=head, base_rev=base, kind="local",
                source=f"new commit {head[:10]} on {repo.name}",
                test_cmd=test_cmd, test_env=test_env,
                external_ci_log=external_ci_log, context=dict(context or {}),
            )
            task = asyncio.ensure_future(runner.run(trigger))
            ks.register_task(task)
            outcome = await task
            last = head
            if once:
                return outcome
            bus.emit("watch.waiting", message=f"watching {repo}")
        await asyncio.sleep(interval)
