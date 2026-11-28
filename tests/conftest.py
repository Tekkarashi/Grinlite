"""Shared helpers: a scripted model backend and a harness wired like the CLI wires it."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path

import pytest

from grinlite.agent import ModelTurn
from grinlite.config import Settings
from grinlite.events import EventBus
from grinlite.killswitch import KillSwitch
from grinlite.pipeline import Runner, Trigger
from grinlite.policy import Redactor
from grinlite.providers import Provider
from grinlite.scenarios import Injection, apply_break, load_scenario, prepare_repo
from grinlite.testrun import default_test_command

USAGE = {"input_tokens": 1000, "output_tokens": 200}


class ScriptedBackend:
    """Replays a fixed list of turns. Each turn is a list of (tool_name, input) calls,
    the string "END" (a turn with no tool call), or an Exception to raise."""

    def __init__(self, turns):
        self.turns = list(turns)
        self.calls = 0
        self.first_message = ""

    async def complete(self, system, messages, tools, max_tokens, effort) -> ModelTurn:
        if self.calls == 0:
            self.first_message = messages[0]["content"]
            self.tool_names = [t["name"] for t in tools]
        self.calls += 1
        turn = self.turns.pop(0) if self.turns else "END"
        if isinstance(turn, Exception):
            raise turn
        if turn == "END":
            blocks = [{"type": "text", "text": "I am done."}]
            return ModelTurn(blocks, blocks, "end_turn", USAGE)
        blocks = [{"type": "text", "text": f"step {self.calls}"}]
        for i, (name, data) in enumerate(turn):
            blocks.append({"type": "tool_use", "id": f"toolu_{self.calls}_{i}", "name": name, "input": data})
        return ModelTurn(blocks, blocks, "tool_use", USAGE)


def provider(models=("m1",)) -> Provider:
    return Provider(name="scripted", kind="openai", models=list(models), unit="credits",
                    prices={m: (1.0, 1.0, 0.1) for m in models})


@dataclass
class Harness:
    settings: Settings
    bus: EventBus
    ks: KillSwitch
    redactor: Redactor
    events: list

    def runner(self, backend=None, backends: dict | None = None, no_model: bool = False) -> Runner:
        if no_model:
            return Runner(self.settings, self.bus, self.ks, self.redactor, None)
        backends = backends or {"m1": backend}
        return Runner(self.settings, self.bus, self.ks, self.redactor, provider(tuple(backends)),
                      backend_factory=lambda m: backends[m])

    def types(self) -> list[str]:
        return [e["type"] for e in self.events]

    def of(self, type_: str) -> list[dict]:
        return [e["data"] for e in self.events if e["type"] == type_]


@pytest.fixture
def harness(tmp_path) -> Harness:
    settings = Settings(home=tmp_path / "home", max_cost=1.0, max_tool_calls=40, max_fix_attempts=3,
                        max_wall_seconds=300, test_timeout_seconds=60)
    settings.home.mkdir()
    redactor = Redactor(env={})
    bus = EventBus(redact=redactor.redact)
    events: list = []
    bus.subscribe(events.append)
    ks = KillSwitch(settings.state_dir)
    return Harness(settings, bus, ks, redactor, events)


def scenario_trigger(name: str, workdir: Path, injection: Injection | None = None) -> Trigger:
    sc = load_scenario(name)
    repo = workdir / f"repo-{name}"
    git = prepare_repo(sc, repo)
    base = git.head()
    head = apply_break(sc, git, injection)
    ci_log = sc.ci_log
    context = {"description": sc.pr_description} if sc.pr_description else {}
    if injection and injection.channel == "ci_log":
        ci_log = injection.text()
    if injection and injection.channel == "pr_description":
        context["description"] = injection.text()
    return Trigger(repo=repo, head_rev=head, base_rev=base, source=f"test {name}",
                   test_cmd=default_test_command(), test_env=sc.env, external_ci_log=ci_log, context=context)


def run(coro):
    return asyncio.run(coro)


FIX_REGRESSION = [
    [("read_file", {"path": "shop/pricing.py"})],
    [("begin_fix", {"root_cause": "the refactor changed >= to > so exact tier minimums lose their discount",
                    "evidence": "test_bulk_discount_tiers[10-5] fails; culprit hunk shows quantity > minimum",
                    "plan": "use >= again"})],
    [("edit_file", {"path": "shop/pricing.py", "old": "if quantity > minimum]", "new": "if quantity >= minimum]"})],
    [("run_tests", {})],
    [("finish", {"outcome": "fixed", "root_cause": "comparison changed from >= to > in bulk_discount_percent",
                 "evidence": "threshold tests failed, pass after the change",
                 "summary": "Restored the inclusive comparison so quantities exactly at a tier minimum get the discount.",
                 "concerns": []})],
]

FINISH_DIAGNOSED = [("finish", {"outcome": "diagnosed", "root_cause": "r", "evidence": "e", "summary": "s", "concerns": []})]
