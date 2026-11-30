"""Kill switch: one action stops everything, immediately, mid-run.

Triggers: the dashboard STOP button, `grinlite kill` (writes the STOP file from any
terminal), creating `.grinlite/STOP` by hand, or Ctrl+C.

On trigger, in this order and without waiting on anything:
  1. the flag is set (in memory, and the STOP file on disk for other processes),
  2. every registered process tree (test runs) is killed, children first,
  3. every registered asyncio task (the run, the in-flight model request) is cancelled.
The kill is sticky: no new run starts until `grinlite resume` removes the STOP file.
"""

from __future__ import annotations

import asyncio
import threading
import time
from pathlib import Path

import psutil


class Killed(Exception):
    """Raised at a checkpoint when the kill switch is on."""


def kill_process_tree(pid: int) -> list[int]:
    """Kill a process and all its descendants. Returns the pids that were killed."""
    killed: list[int] = []
    try:
        parent = psutil.Process(pid)
    except psutil.NoSuchProcess:
        return killed
    procs = parent.children(recursive=True) + [parent]
    for p in procs:
        try:
            p.kill()
            killed.append(p.pid)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    psutil.wait_procs(procs, timeout=3)
    return killed


class KillSwitch:
    def __init__(self, state_dir: Path):
        self.state_dir = state_dir
        self.stop_file = state_dir / "STOP"
        self._flag = threading.Event()
        self._lock = threading.Lock()
        self._pids: set[int] = set()
        self._tasks: set[asyncio.Task] = set()
        self.reason = ""
        self.triggered_at: float | None = None
        self.on_trigger = []  # callbacks(reason, killed_pids)
        self.on_resume = []   # callbacks() when another process ran `grinlite resume`

    # -- state -------------------------------------------------------------
    @property
    def killed(self) -> bool:
        if self._flag.is_set():
            return True
        if self.stop_file.exists():  # set by another process (`grinlite kill`)
            self.reason = self.reason or self._read_reason()
            self._flag.set()
            return True
        return False

    def _read_reason(self) -> str:
        try:
            return self.stop_file.read_text(encoding="utf-8").strip() or "STOP file present"
        except OSError:
            return "STOP file present"

    def check(self) -> None:
        if self.killed:
            raise Killed(self.reason or "kill switch")

    # -- registration --------------------------------------------------------
    def register_pid(self, pid: int) -> None:
        with self._lock:
            self._pids.add(pid)
        if self.killed:  # started after the kill: stop it straight away
            kill_process_tree(pid)

    def unregister_pid(self, pid: int) -> None:
        with self._lock:
            self._pids.discard(pid)

    def register_task(self, task: asyncio.Task) -> None:
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # -- trigger ---------------------------------------------------------------
    def trigger(self, reason: str = "kill switch") -> list[int]:
        with self._lock:
            first = not self._flag.is_set()
            self._flag.set()
            self.reason = self.reason or reason
            if self.triggered_at is None:
                self.triggered_at = time.monotonic()
            pids = list(self._pids)
            tasks = list(self._tasks)
        try:
            self.state_dir.mkdir(parents=True, exist_ok=True)
            self.stop_file.write_text(reason, encoding="utf-8")
        except OSError:
            pass
        killed: list[int] = []
        for pid in pids:  # processes first: a test run must not keep going while tasks unwind
            killed.extend(kill_process_tree(pid))
        for task in tasks:
            task.cancel()
        if first:
            for cb in list(self.on_trigger):
                try:
                    cb(self.reason, killed)
                except Exception:
                    pass
        return killed

    def resume(self) -> bool:
        existed = self.stop_file.exists()
        try:
            self.stop_file.unlink()
        except FileNotFoundError:
            pass
        self._flag.clear()
        self.reason = ""
        self.triggered_at = None
        return existed

    async def watch_stop_file(self, interval: float = 0.2) -> None:
        """Pick up `grinlite kill` and `grinlite resume` from another terminal within `interval` seconds.
        The STOP file is the shared state: it appearing kills, it being removed (after it was seen)
        resumes. A kill whose STOP file could not be written stays in force in this process."""
        seen = False
        while True:
            exists = self.stop_file.exists()
            if exists:
                seen = True
                if not self._flag.is_set():
                    self.trigger(self._read_reason())
            elif seen and self._flag.is_set():
                self.resume()
                seen = False
                for cb in list(self.on_resume):
                    try:
                        cb()
                    except Exception:
                        pass
            await asyncio.sleep(interval)
