"""The deterministic engine: find the exact changed lines that break the build, with no model.

Delta debugging (Zeller's ddmin) over the hunks of the breaking change: apply subsets of the
hunks to the last green version, run the failing tests, and shrink until the smallest subset
that still reproduces the failure is left. Every step is a real test run, recorded in the
trace, so the result is evidence, not an opinion.

Also here: the cheap deterministic checks that run before any model is called (environment
failures) and the rollback check (does undoing just the culprit hunks make the suite pass?).
"""

from __future__ import annotations

import asyncio
import re
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

from .events import EventBus
from .gitops import Git, GitError
from .killswitch import KillSwitch
from .testrun import build_command, run_tests

PASS, FAIL, UNRESOLVED = "pass", "fail", "unresolved"


# --------------------------------------------------------------------------- diff units

@dataclass
class Unit:
    id: int
    file: str
    header: str
    body: str           # one hunk ("@@ ... @@" + lines), or the whole file patch for file-level units
    start: int          # first changed line in the new file (for labels)
    added: int
    removed: int
    file_level: bool = False

    @property
    def label(self) -> str:
        return f"{self.file}:{self.start}" if not self.file_level else f"{self.file} (whole file)"

    def to_dict(self) -> dict:
        return {"id": self.id, "file": self.file, "label": self.label, "added": self.added, "removed": self.removed,
                "patch": (self.header + self.body)[:4000]}


_HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@", re.M)


def parse_units(diff: str) -> list[Unit]:
    """Split a `git diff` into independently applicable units: one per hunk, or one per file
    when hunks cannot be split (new, deleted, binary or mode-only files)."""
    units: list[Unit] = []
    chunks = re.split(r"(?m)^(?=diff --git )", diff)
    for chunk in chunks:
        if not chunk.startswith("diff --git "):
            continue
        m = re.match(r"diff --git a/(.+?) b/(.+)", chunk.splitlines()[0])
        path = m.group(2) if m else "?"
        first_hunk = _HUNK_RE.search(chunk)
        whole_file = (first_hunk is None or "\nnew file mode" in chunk[: first_hunk.start()]
                      or "\ndeleted file mode" in chunk[: first_hunk.start()] or "GIT binary patch" in chunk
                      or "\nBinary files" in chunk)
        if whole_file:
            added = sum(1 for ln in chunk.splitlines() if ln.startswith("+") and not ln.startswith("+++"))
            removed = sum(1 for ln in chunk.splitlines() if ln.startswith("-") and not ln.startswith("---"))
            units.append(Unit(len(units), path, chunk, "", 1, added, removed, file_level=True))
            continue
        header = chunk[: first_hunk.start()]
        hunks = re.split(r"(?m)^(?=@@ )", chunk[first_hunk.start():])
        for h in hunks:
            if not h.startswith("@@"):
                continue
            hm = _HUNK_RE.match(h)
            lines = h.splitlines()[1:]
            added = sum(1 for ln in lines if ln.startswith("+"))
            removed = sum(1 for ln in lines if ln.startswith("-"))
            offset = next((i for i, ln in enumerate(lines) if ln[:1] in "+-"), 0)
            units.append(Unit(len(units), path, header, h, int(hm.group(1)) + offset if hm else 1, added, removed))
    return units


def build_patch(units: list[Unit]) -> str:
    """One patch from a subset of units, grouped by file, in original order."""
    out: list[str] = []
    seen_files: list[str] = []
    by_file: dict[str, list[Unit]] = {}
    for u in sorted(units, key=lambda u: u.id):
        if u.file not in by_file:
            seen_files.append(u.file)
            by_file[u.file] = []
        by_file[u.file].append(u)
    for f in seen_files:
        us = by_file[f]
        if us[0].file_level:
            out.append(us[0].header)
        else:
            out.append(us[0].header + "".join(u.body for u in us))
    text = "".join(out)
    return text if text.endswith("\n") else text + "\n"


# --------------------------------------------------------------------------- environment check

MODULE_RE = re.compile(r"(?:ModuleNotFoundError|ImportError): No module named '([A-Za-z0-9_.]+)'")
COMMAND_RE = re.compile(r"(?:command not found|is not recognized as an internal or external command)", re.I)


def detect_environment_failure(output: str, worktree: Path) -> dict | None:
    """A failure caused by something missing from the environment, not by the code."""
    m = MODULE_RE.search(output or "")
    if m:
        top = m.group(1).split(".")[0]
        local = any((worktree / base / top).exists() or (worktree / base / f"{top}.py").exists() for base in ("", "src"))
        if not local:
            declared = []
            for manifest in ("requirements.txt", "requirements-dev.txt", "pyproject.toml", "setup.cfg", "Pipfile"):
                p = worktree / manifest
                if p.is_file() and re.search(rf"(?im)^\s*[\"']?{re.escape(top)}\b", p.read_text(encoding="utf-8", errors="replace")):
                    declared.append(manifest)
            return {
                "kind": "missing_module",
                "module": top,
                "declared_in": declared,
                "evidence": m.group(0),
                "explanation": (f"Python module '{top}' is not installed in the test environment"
                                + (f"; it is declared in {', '.join(declared)}, so the CI image or install step "
                                   "is missing it" if declared else "; it is not declared in any dependency manifest either")),
            }
    if COMMAND_RE.search(output or ""):
        return {"kind": "missing_command", "evidence": COMMAND_RE.search(output).group(0),
                "explanation": "a command the tests need is not installed in the environment"}
    return None


# --------------------------------------------------------------------------- delta debugging

class TrialBudgetExceeded(Exception):
    pass


@dataclass
class Localization:
    units: list[Unit] = field(default_factory=list)
    culprit: list[Unit] = field(default_factory=list)
    selectors: list[str] = field(default_factory=list)
    trials: int = 0
    minimal: bool = False
    base_status: str = ""
    full_status: str = ""
    seconds: float = 0.0
    note: str = ""

    @property
    def conclusive(self) -> bool:
        return bool(self.culprit) and self.full_status == FAIL and self.base_status != FAIL

    def culprit_patch(self) -> str:
        return build_patch(self.culprit) if self.culprit else ""

    def to_dict(self) -> dict:
        return {
            "units_total": len(self.units),
            "culprit": [u.label for u in self.culprit],
            "culprit_lines": sum(u.added + u.removed for u in self.culprit),
            "trials": self.trials,
            "minimal": self.minimal,
            "base_status": self.base_status,
            "full_status": self.full_status,
            "selectors": self.selectors,
            "seconds": round(self.seconds, 1),
            "conclusive": self.conclusive,
            "note": self.note,
        }


class Localizer:
    def __init__(self, repo_git: Git, base: str, head: str, test_cmd: list[str], test_env: dict,
                 selectors: list[str], ks: KillSwitch, bus: EventBus, timeout: float, max_trials: int = 40):
        self.repo_git = repo_git
        self.base = base
        self.head = head
        self.test_cmd = test_cmd
        self.test_env = test_env
        self.selectors = selectors
        self.ks = ks
        self.bus = bus
        self.timeout = timeout
        self.max_trials = max_trials
        self.cache: dict[frozenset, str] = {}
        self.trials = 0
        self.scratch: Path | None = None
        self.patch_dir = Path(tempfile.mkdtemp(prefix="grinlite-patches-"))

    async def _trial(self, subset: list[Unit], why: str) -> str:
        key = frozenset(u.id for u in subset)
        if key in self.cache:
            return self.cache[key]
        if self.trials >= self.max_trials:
            raise TrialBudgetExceeded(f"{self.max_trials} trials")
        self.ks.check()
        self.trials += 1
        git = Git(self.scratch)
        patch_file = self.patch_dir / f"trial-{self.trials}.patch"
        applied = False
        result = UNRESOLVED
        detail = ""
        t0 = time.monotonic()
        try:
            if subset:
                patch_file.write_text(build_patch(subset), encoding="utf-8", newline="\n")
                try:
                    git.run("apply", "--whitespace=nowarn", str(patch_file))
                    applied = True
                except GitError as exc:
                    detail = f"subset does not apply: {str(exc)[:200]}"
            if not subset or applied:
                cmd = build_command(self.test_cmd, self.selectors, self.scratch)
                r = await run_tests(cmd, self.scratch, self.timeout, self.ks, self.test_env)
                result = PASS if r.exit_code == 0 else FAIL if r.exit_code == 1 else UNRESOLVED
                detail = r.summary_line()
        finally:
            if applied:
                try:
                    git.run("apply", "-R", "--whitespace=nowarn", str(patch_file))
                except GitError:
                    await self._fresh_scratch()  # could not undo cleanly: start from a clean base
        self.cache[key] = result
        self.bus.emit("localize.trial", n=self.trials, why=why, units=[u.label for u in subset],
                      result=result, detail=detail, seconds=round(time.monotonic() - t0, 2))
        return result

    async def _fresh_scratch(self) -> None:
        if self.scratch:
            self.repo_git.run("worktree", "remove", "--force", str(self.scratch), check=False)
            shutil.rmtree(self.scratch, ignore_errors=True)
        self.scratch = Path(tempfile.mkdtemp(prefix="grinlite-dd-"))
        shutil.rmtree(self.scratch)
        self.repo_git.run("worktree", "add", "--detach", str(self.scratch), self.base)

    async def _ddmin(self, c: list[Unit]) -> list[Unit]:
        n = 2
        while len(c) >= 2:
            size = len(c)
            chunks = [c[i * size // n:(i + 1) * size // n] for i in range(n)]
            chunks = [ch for ch in chunks if ch]
            reduced = False
            for ch in chunks:
                if await self._trial(ch, "subset") == FAIL:
                    c, n, reduced = ch, 2, True
                    break
            if not reduced:
                for ch in chunks:
                    comp = [u for u in c if u not in ch]
                    if comp and await self._trial(comp, "complement") == FAIL:
                        c, n, reduced = comp, max(n - 1, 2), True
                        break
            if not reduced:
                if n >= len(c):
                    break
                n = min(len(c), 2 * n)
        return c

    async def run(self) -> Localization:
        t0 = time.monotonic()
        # One line of context gives the finest units that still apply reliably on their own:
        # with the default three, nearby but unrelated edits merge into one hunk.
        diff = self.repo_git.run("diff", "--no-color", "--no-renames", "--no-ext-diff", "-U1", self.base, self.head)
        loc = Localization(units=parse_units(diff), selectors=self.selectors)
        self.bus.emit("localize.started", units=[u.label for u in loc.units], selectors=self.selectors,
                      note="applying subsets of the breaking change to the last green commit")
        if not loc.units:
            loc.note = "the breaking commit has no textual changes"
            return loc
        await self._fresh_scratch()
        try:
            loc.base_status = await self._trial([], "baseline: parent commit")
            if loc.base_status == FAIL:
                loc.note = "the failing tests already fail on the parent commit: this commit did not cause it"
                return loc
            loc.full_status = await self._trial(loc.units, "full change")
            if loc.full_status != FAIL:
                loc.note = "applying the whole change to the parent does not reproduce the failure"
                return loc
            try:
                loc.culprit = await self._ddmin(list(loc.units))
                loc.minimal = True
            except TrialBudgetExceeded:
                loc.culprit = loc.culprit or list(loc.units)
                loc.note = f"trial budget ({self.max_trials}) reached; culprit set may not be minimal"
            return loc
        finally:
            loc.trials = self.trials
            loc.seconds = time.monotonic() - t0
            if self.scratch:
                self.repo_git.run("worktree", "remove", "--force", str(self.scratch), check=False)
                shutil.rmtree(self.scratch, ignore_errors=True)
            shutil.rmtree(self.patch_dir, ignore_errors=True)
            self.bus.emit("localize.done", **loc.to_dict())


# --------------------------------------------------------------------------- patch helpers

async def apply_and_test(worktree: Path, patch: str, reverse: bool, test_cmd: list[str], selectors: list[str] | None,
                         test_env: dict, ks: KillSwitch, timeout: float, keep: bool = False):
    """Apply (or reverse) `patch` in `worktree`, run tests, then undo unless `keep`.
    Returns (applied: bool, TestResult | None)."""
    git = Git(worktree)
    pdir = Path(tempfile.mkdtemp(prefix="grinlite-p-"))
    pf = pdir / "p.patch"
    pf.write_text(patch, encoding="utf-8", newline="\n")
    flags = ["-R"] if reverse else []
    try:
        try:
            git.run("apply", *flags, "--whitespace=nowarn", str(pf))
        except GitError:
            return False, None
        try:
            result = await run_tests(build_command(test_cmd, selectors, worktree), worktree, timeout, ks, test_env)
        finally:
            if not keep:
                undo = [] if reverse else ["-R"]
                git.run("apply", *undo, "--whitespace=nowarn", str(pf), check=False)
        return True, result
    finally:
        shutil.rmtree(pdir, ignore_errors=True)


