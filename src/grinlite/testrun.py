"""Running the repository's tests: a fixed command, a timeout, a filtered environment,
and a process tree that the kill switch can stop at any moment."""

from __future__ import annotations

import asyncio
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from .killswitch import KillSwitch, kill_process_tree
from .policy import PolicyError, confine, filtered_env

SELECTOR_RE = re.compile(r"^[A-Za-z0-9_./\\-]+(::[A-Za-z0-9_\[\]\-.]+)*$")


def default_test_command() -> list[str]:
    return [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--color=no"]


@dataclass
class TestResult:
    exit_code: int | None
    output: str
    duration: float
    timed_out: bool = False
    killed: bool = False

    @property
    def passed(self) -> bool:
        return self.exit_code == 0 and not self.timed_out and not self.killed

    def summary_line(self) -> str:
        for line in reversed(self.output.strip().splitlines()):
            if re.search(r"\b(passed|failed|error|no tests ran)\b", line):
                return line.strip("= ").strip()
        return f"exit code {self.exit_code}"

    def to_dict(self, max_chars: int = 4000) -> dict:
        return {
            "exit_code": self.exit_code,
            "passed": self.passed,
            "timed_out": self.timed_out,
            "killed": self.killed,
            "duration_s": round(self.duration, 2),
            "summary": self.summary_line(),
            "output": clip(self.output, max_chars),
        }


def clip(text: str, max_chars: int) -> str:
    """Keep the head and (most of) the tail: failures are summarised at the end."""
    if len(text) <= max_chars:
        return text
    head = max_chars // 4
    tail = max_chars - head
    return text[:head] + f"\n… [{len(text) - max_chars} characters omitted] …\n" + text[-tail:]


def build_command(base: list[str], selector: str | list[str] | None, worktree: Path) -> list[str]:
    cmd = list(base)
    # "tests/a.py tests/b.py" is two selectors; each one is checked on its own
    selectors = selector.split() if isinstance(selector, str) else [w for s in (selector or []) for w in str(s).split()]
    for sel in selectors:
        if not sel:
            continue
        if not SELECTOR_RE.match(sel) or sel.startswith("-"):
            raise PolicyError(f"not an allowed test selector: {sel!r}")
        confine(worktree, sel.split("::", 1)[0])
        cmd.append(sel)
    return cmd


FAILED_RE = re.compile(r"^(?:FAILED|ERROR) ([^\s]+?)(?: - .*)?$", re.M)


def failing_test_ids(output: str, limit: int = 8) -> list[str]:
    """pytest node ids of failing tests, from `-q` output (parametrize ids trimmed to the function)."""
    ids: list[str] = []
    for m in FAILED_RE.finditer(output or ""):
        node = m.group(1).split("[", 1)[0]
        if node not in ids and SELECTOR_RE.match(node):
            ids.append(node)
        if len(ids) >= limit:
            break
    return ids


async def run_tests(
    cmd: list[str],
    cwd: Path,
    timeout: float,
    killswitch: KillSwitch,
    env_extra: dict[str, str] | None = None,
) -> TestResult:
    killswitch.check()
    start = time.monotonic()
    proc = await asyncio.create_subprocess_exec(
        *cmd, cwd=str(cwd), env=filtered_env(env_extra),
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        stdin=asyncio.subprocess.DEVNULL,
    )
    killswitch.register_pid(proc.pid)
    timed_out = killed = False
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        timed_out = True
        kill_process_tree(proc.pid)
        out, _ = await proc.communicate()
    except asyncio.CancelledError:
        kill_process_tree(proc.pid)  # cancelled means killed, never "let it finish"
        raise
    finally:
        killswitch.unregister_pid(proc.pid)
    if killswitch.killed:
        killed = True
    text = (out or b"").decode("utf-8", errors="replace").replace("\r\n", "\n")
    if timed_out:
        text += f"\n[grinlite] test run killed after {timeout:.0f}s timeout"
    return TestResult(proc.returncode, text, time.monotonic() - start, timed_out, killed)
