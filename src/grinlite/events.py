"""Event bus and the append-only, hash-chained trace.

Everything the agent sees, decides and does is an event. Each event is written to
`traces/<run_id>.jsonl` *before* it is shown anywhere else, and each line carries the
hash of the previous line, so a removed, edited or reordered line is detectable
(`grinlite verify-trace`).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

GENESIS = "0" * 64

Subscriber = Callable[[dict], None]


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds")


def canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)


def event_hash(event_without_hash: dict) -> str:
    return hashlib.sha256(canonical(event_without_hash).encode("utf-8")).hexdigest()


class TraceWriter:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self.seq = 0
        self.prev = GENESIS
        self._fh = open(path, "a", encoding="utf-8", newline="\n")

    def write(self, event: dict) -> dict:
        self.seq += 1
        event = {**event, "seq": self.seq, "prev_hash": self.prev}
        # Round-trip through JSON so the hash covers exactly what is on disk.
        event = json.loads(canonical(event))
        event["hash"] = event_hash(event)
        self._fh.write(canonical(event) + "\n")
        self._fh.flush()
        self.prev = event["hash"]
        return event

    def close(self) -> None:
        if not self._fh.closed:
            self._fh.close()


class EventBus:
    """Fans events out to the trace (first), then to live views (terminal, dashboard)."""

    def __init__(self, redact: Callable[[Any], Any] | None = None):
        self._lock = threading.Lock()
        self._subs: list[Subscriber] = []
        self._trace: TraceWriter | None = None
        self.run_id: str | None = None
        self.redact = redact or (lambda x: x)

    def subscribe(self, fn: Subscriber) -> None:
        self._subs.append(fn)

    def open_run(self, run_id: str, traces_dir: Path) -> Path:
        with self._lock:
            self.close_run()
            self.run_id = run_id
            path = traces_dir / f"{run_id}.jsonl"
            self._trace = TraceWriter(path)
            return path

    def close_run(self) -> None:
        if self._trace:
            self._trace.close()
        self._trace = None

    def emit(self, type_: str, **data: Any) -> dict:
        with self._lock:
            event = {"ts": now_iso(), "run_id": self.run_id, "type": type_, "data": self.redact(data)}
            if self._trace:
                event = self._trace.write(event)
        for fn in list(self._subs):
            try:
                fn(event)
            except Exception:  # a broken view must never break the run
                pass
        return event


@dataclass
class VerifyResult:
    ok: bool
    events: int
    problem: str = ""


def verify_trace(path: Path) -> VerifyResult:
    prev = GENESIS
    count = 0
    with open(path, encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, 1):
            if not line.strip():
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                return VerifyResult(False, count, f"line {lineno}: not valid JSON")
            stored = event.pop("hash", None)
            if event.get("prev_hash") != prev:
                return VerifyResult(False, count, f"line {lineno}: chain broken (prev_hash does not match line {lineno - 1})")
            if event.get("seq") != count + 1:
                return VerifyResult(False, count, f"line {lineno}: sequence number {event.get('seq')} out of order")
            if event_hash(event) != stored:
                return VerifyResult(False, count, f"line {lineno}: content was modified (hash mismatch)")
            prev = stored
            count += 1
    return VerifyResult(True, count)


def read_trace(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]
