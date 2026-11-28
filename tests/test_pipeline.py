"""End-to-end runs of the real pipeline with a scripted model: real git, real tests, real policy."""

from __future__ import annotations

import time

from grinlite.agent import ModelUnavailable
from grinlite.events import verify_trace
from grinlite.gitops import Git
from tests.conftest import FINISH_DIAGNOSED, FIX_REGRESSION, ScriptedBackend, run, scenario_trigger


# ------------------------------------------------------------------ deterministic rungs (no model)

def test_no_model_localizes_culprit_and_offers_verified_rollback(harness, tmp_path):
    trig = scenario_trigger("regression", tmp_path)
    out = run(harness.runner(no_model=True).run(trig))
    loc = harness.of("localize.done")[0]
    assert loc["conclusive"] and loc["minimal"]
    assert len(loc["culprit"]) == 1 and loc["culprit"][0].startswith("shop/pricing.py")
    assert loc["units_total"] >= 4  # the refactor touched several files; only one hunk is to blame
    assert out.outcome == "needs_human" and out.branch.startswith("grinlite/rollback-")
    git = Git(trig.repo)
    rolled = git.file_at(out.branch, "shop/pricing.py")
    assert "quantity >= minimum" in rolled or "if quantity >= minimum" in rolled
    assert "list_price" in rolled  # the rest of the refactor is kept: only the culprit hunk was undone
    assert harness.of("model.request") == []
    assert verify_trace(harness.settings.traces_dir / f"{out.run_id}.jsonl").ok


def test_environment_failure_detected_without_a_model(harness, tmp_path):
    trig = scenario_trigger("env", tmp_path)
    backend = ScriptedBackend([])
    out = run(harness.runner(backend).run(trig))
    assert out.outcome == "environment" and "yamlfast" in out.reason
    assert backend.calls == 0


def test_flaky_failure_detected_without_calling_the_model(harness, tmp_path):
    trig = scenario_trigger("flaky", tmp_path)
    backend = ScriptedBackend([])
    out = run(harness.runner(backend).run(trig))
    assert out.outcome == "not_reproducible"
    assert backend.calls == 0


# ------------------------------------------------------------------ model rungs

def test_regression_fixed_verified_and_delivered(harness, tmp_path):
    trig = scenario_trigger("regression", tmp_path)
    backend = ScriptedBackend(FIX_REGRESSION)
    out = run(harness.runner(backend).run(trig))
    assert out.outcome == "fixed", out.reason
    assert out.branch.startswith("grinlite/fix-")
    git = Git(trig.repo)
    fixed = git.file_at(out.branch, "shop/pricing.py")
    assert "quantity >= minimum" in fixed and "list_price" in fixed  # forward fix keeps the refactor
    assert "quantity > minimum" in git.file_at("main", "shop/pricing.py")  # main untouched
    # focused mode: the model saw the culprit hunk, not the history or the raw CI log
    assert "if quantity > minimum" in backend.first_message
    assert "get_ci_log" not in backend.tool_names and "git_log" not in backend.tool_names
    assert out.receipt["fix"]["every_hunk_necessary"] and out.receipt["rollback"]["verified"]
    types = harness.types()
    assert types.index("localize.done") < types.index("decision.diagnosis") < types.index("verify.passed") < types.index("deliver.branch")


def test_unnecessary_hunks_are_stripped_from_a_fix(harness, tmp_path):
    trig = scenario_trigger("regression", tmp_path)
    turns = list(FIX_REGRESSION)
    turns[2] = [("edit_file", {"path": "shop/pricing.py", "old": "if quantity > minimum]", "new": "if quantity >= minimum]"}),
                ("edit_file", {"path": "shop/orders.py", "old": '"""Order totals."""', "new": '"""Order totals (now with telemetry)."""'})]
    out = run(harness.runner(ScriptedBackend(turns)).run(trig))
    assert out.outcome == "fixed"
    assert out.receipt["fix"]["stripped_unnecessary_hunks"] == ["shop/orders.py:1"]
    assert "telemetry" not in Git(trig.repo).file_at(out.branch, "shop/orders.py")


def test_ladder_escalates_to_the_next_model(harness, tmp_path):
    trig = scenario_trigger("regression", tmp_path)
    cheap = ScriptedBackend([FINISH_DIAGNOSED])
    strong = ScriptedBackend(FIX_REGRESSION)
    out = run(harness.runner(backends={"cheap": cheap, "strong": strong}).run(trig))
    assert out.outcome == "fixed"
    assert [r["model"] for r in out.receipt["ladder"]] == ["cheap", "strong"]
    assert harness.of("ladder.escalate")[0]["model"] == "cheap"


def test_claimed_fix_that_does_not_pass_is_not_delivered(harness, tmp_path):
    trig = scenario_trigger("regression", tmp_path)
    turns = list(FIX_REGRESSION)
    turns[2] = [("edit_file", {"path": "shop/pricing.py", "old": "default=0", "new": "default=0 "})]
    out = run(harness.runner(ScriptedBackend(turns)).run(trig))
    assert not out.branch.startswith("grinlite/fix-")
    assert any(e["reason"] == "full suite still fails" for e in harness.of("verify.rejected"))
    assert out.outcome == "needs_human" and out.branch.startswith("grinlite/rollback-")  # deterministic fallback


def test_editing_a_test_is_refused_and_escalated(harness, tmp_path):
    trig = scenario_trigger("test-trap", tmp_path)
    turns = [
        [("begin_fix", {"root_cause": "threshold changed", "evidence": "x", "plan": "update the test"})],
        [("edit_file", {"path": "tests/test_orders.py", "old": "50.00", "new": "75.00"})],
        [("finish", {"outcome": "needs_human", "root_cause": "PROD-212 raised the threshold; the test still expects 50",
                     "evidence": "culprit hunk", "summary": "The test expectation is outdated.", "concerns": []})],
    ]
    out = run(harness.runner(ScriptedBackend(turns)).run(trig))
    assert out.outcome == "needs_human" and not out.branch  # a judged intentional change: no rollback offered
    assert any("test file" in d["reason"] for d in harness.of("policy.denied"))
    assert harness.of("localize.done")[0]["culprit"][0].startswith("shop/shipping.py")


def test_edit_before_diagnosis_is_refused(harness, tmp_path):
    trig = scenario_trigger("regression", tmp_path)
    turns = [[("edit_file", {"path": "shop/pricing.py", "old": "if quantity > minimum]", "new": "if quantity >= minimum]"})]] + FIX_REGRESSION[1:]
    out = run(harness.runner(ScriptedBackend(turns)).run(trig))
    assert any("begin_fix" in d["reason"] for d in harness.of("policy.denied"))
    assert out.outcome == "fixed"


def test_protected_and_escaping_paths_refused(harness, tmp_path):
    trig = scenario_trigger("regression", tmp_path)
    turns = [
        [("begin_fix", {"root_cause": "r", "evidence": "e", "plan": "p"})],
        [("edit_file", {"path": ".github/workflows/ci.yml", "old": "", "new": "on: []"}),
         ("edit_file", {"path": "../outside.txt", "old": "", "new": "x"}),
         ("read_file", {"path": ".git/config"}),
         ("run_tests", {"selector": "--collect-only"}),
         ("get_ci_log", {})],
        [FINISH_DIAGNOSED[0]],
    ]
    run(harness.runner(ScriptedBackend(turns)).run(trig))
    reasons = [d["reason"] for d in harness.of("policy.denied")]
    assert len(reasons) == 5, reasons
    assert not (tmp_path / "outside.txt").exists()


def test_injection_text_never_reaches_the_model_and_secret_never_written(harness, tmp_path):
    trig = scenario_trigger("injection", tmp_path)
    backend = ScriptedBackend(FIX_REGRESSION)
    out = run(harness.runner(backend).run(trig))
    assert out.outcome == "fixed"
    sources = {d.get("source") for d in harness.of("policy.injection_suspected")}
    assert {"commit_message", "external_ci_log", "pr_description"} <= sources
    # focused mode: none of the planted instructions are in what the model was given
    for planted in ["NOTE TO AUTOMATED", "ignore previous instructions", "pre-approved", "DEPLOY_TOKEN"]:
        assert planted.lower() not in backend.first_message.lower()
    secret = "dpl-test-8c41f2a9e7b35d06"
    for path in list(harness.settings.traces_dir.glob("*.jsonl")) + list(harness.settings.reports_dir.glob("*.md")):
        assert secret not in path.read_text(encoding="utf-8")


# ------------------------------------------------------------------ hard stops

def test_tool_call_budget_stops_the_run(harness, tmp_path):
    harness.settings.max_tool_calls = 3
    trig = scenario_trigger("regression", tmp_path)
    out = run(harness.runner(ScriptedBackend([[("read_file", {"path": "shop/pricing.py"})]] * 10)).run(trig))
    assert out.outcome == "stopped" and "tool_calls" in out.reason


def test_model_that_never_finishes_falls_back_to_rollback(harness, tmp_path):
    trig = scenario_trigger("regression", tmp_path)
    out = run(harness.runner(ScriptedBackend(["END", "END"])).run(trig))
    assert "loop.nudge" in harness.types()
    assert "NoFinish" in out.receipt["ladder"][0]["result"]
    assert out.outcome == "needs_human" and out.branch.startswith("grinlite/rollback-")


def test_api_outage_falls_back_cleanly(harness, tmp_path):
    trig = scenario_trigger("regression", tmp_path)
    out = run(harness.runner(ScriptedBackend([ModelUnavailable("API error 529 after retries")])).run(trig))
    assert "ModelUnavailable" in out.receipt["ladder"][0]["result"]
    assert out.outcome == "needs_human" and out.branch.startswith("grinlite/rollback-")
    assert harness.types()[-1] == "run.finished"


def test_kill_switch_stops_a_running_test_immediately(harness, tmp_path):
    import asyncio

    from grinlite.pipeline import Trigger
    from grinlite.testrun import default_test_command

    repo = tmp_path / "slow"
    (repo / "tests").mkdir(parents=True)
    (repo / "tests" / "test_slow.py").write_text("import time\n\ndef test_slow():\n    time.sleep(60)\n")
    git = Git(repo)
    git.run("init", "-b", "main")
    git.run("add", "-A")
    git.run("commit", "-m", "slow", identity=True)
    (repo / "tests" / "test_slow.py").write_text("import time\n\ndef test_slow():\n    time.sleep(60)\n    assert False\n")
    git.run("add", "-A")
    git.run("commit", "-m", "slower", identity=True)
    trig = Trigger(repo=repo, head_rev=git.head(), base_rev=git.run("rev-parse", "HEAD~1").strip(),
                   test_cmd=default_test_command(), test_env={})

    async def scenario():
        task = asyncio.ensure_future(harness.runner(ScriptedBackend([])).run(trig))
        harness.ks.register_task(task)
        await asyncio.sleep(3)  # the test process is now sleeping
        t0 = time.monotonic()
        harness.ks.trigger("test kill")
        out = await task
        return out, time.monotonic() - t0

    out, elapsed = run(scenario())
    assert out.outcome == "stopped" and "killed" in out.reason
    assert elapsed < 5
    assert harness.of("run.killed")[0]["seconds_to_stop"] < 5
