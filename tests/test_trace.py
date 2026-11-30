import json

from grinlite.events import EventBus, verify_trace
from grinlite.policy import Redactor


def _make(tmp_path):
    bus = EventBus(redact=Redactor(env={"X_TOKEN": "supersecretvalue"}).redact)
    path = bus.open_run("r1", tmp_path)
    for i in range(5):
        bus.emit("step", i=i, note="token supersecretvalue here")
    bus.close_run()
    return path


def test_chain_valid_and_secrets_redacted(tmp_path):
    path = _make(tmp_path)
    assert verify_trace(path).ok
    assert "supersecretvalue" not in path.read_text()


def test_edit_detected(tmp_path):
    path = _make(tmp_path)
    lines = path.read_text().splitlines()
    ev = json.loads(lines[2])
    ev["data"]["i"] = 99
    lines[2] = json.dumps(ev)
    path.write_text("\n".join(lines) + "\n")
    res = verify_trace(path)
    assert not res.ok and "line 3" in res.problem


def test_deleted_line_detected(tmp_path):
    path = _make(tmp_path)
    lines = path.read_text().splitlines()
    del lines[1]
    path.write_text("\n".join(lines) + "\n")
    assert not verify_trace(path).ok


def test_resume_from_another_process_clears_a_running_kill_switch(tmp_path):
    """`grinlite resume` in another terminal must unblock a watcher that is already running."""
    import asyncio

    from grinlite.killswitch import KillSwitch

    async def scenario():
        ks = KillSwitch(tmp_path)
        other = KillSwitch(tmp_path)          # stands in for `grinlite kill` / `grinlite resume`
        resumed = []
        ks.on_resume.append(lambda: resumed.append(True))
        watcher = asyncio.ensure_future(ks.watch_stop_file(interval=0.02))
        other.trigger("grinlite kill")        # writes the STOP file
        await asyncio.sleep(0.1)
        assert ks.killed
        other.resume()                        # removes it
        await asyncio.sleep(0.1)
        assert not ks.killed and resumed == [True]
        ks.trigger("in-process kill")         # an in-process kill is still sticky
        await asyncio.sleep(0.1)
        assert ks.killed
        watcher.cancel()

    asyncio.run(scenario())
