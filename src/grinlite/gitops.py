"""The only way Grinlite touches git.

Subcommands are allowlisted, and the arguments of the dangerous ones are checked here,
in code: pushes go only to `grinlite/fix-*` branches, never with force, never delete.
Nothing in this module merges, rebases, resets or deletes a branch.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from .policy import PolicyError

READ_ONLY = {"status", "log", "diff", "show", "rev-parse", "ls-files", "cat-file", "merge-base", "rev-list"}
WRITE = {"init", "add", "commit", "checkout", "worktree", "push", "config", "apply"}
ALLOWED = READ_ONLY | WRITE
APPLY_FLAGS = {"-R", "--reverse", "--whitespace=nowarn", "--recount", "--check"}

FIX_BRANCH_RE = re.compile(r"^grinlite/(fix|rollback)-[a-z0-9][a-z0-9-]{2,60}$")
REV_RE = re.compile(r"^[A-Za-z0-9_./~^@{}-]{1,100}$")
FORBIDDEN_FLAGS = {"--force", "-f", "--force-with-lease", "--delete", "-d", "-D", "--mirror", "--all", "--prune", "--hard", "--tags"}

GIT_IDENTITY = {
    "GIT_AUTHOR_NAME": "Grinlite",
    "GIT_AUTHOR_EMAIL": "grinlite@localhost",
    "GIT_COMMITTER_NAME": "Grinlite",
    "GIT_COMMITTER_EMAIL": "grinlite@localhost",
}


class GitError(Exception):
    pass


def safe_rev(rev: str) -> str:
    if not isinstance(rev, str) or not REV_RE.match(rev) or rev.startswith("-"):
        raise PolicyError(f"not an allowed revision: {rev!r}")
    return rev


class Git:
    def __init__(self, cwd: Path):
        self.cwd = Path(cwd)

    def run(self, *args: str, check: bool = True, identity: bool | dict = False, timeout: float = 60,
            extra_env: dict[str, str] | None = None) -> str:
        if not args or args[0] not in ALLOWED:
            raise PolicyError(f"git subcommand not allowed: {args[:1]}")
        sub = args[0]
        if sub == "push":
            self._check_push(args[1:])
        if sub == "checkout" and any(a in FORBIDDEN_FLAGS for a in args[1:]):
            raise PolicyError(f"git checkout flags not allowed: {args}")
        if sub == "worktree" and len(args) > 1 and args[1] not in {"add", "remove", "list", "prune"}:
            raise PolicyError(f"git worktree action not allowed: {args[1]}")
        if sub == "apply" and any(a.startswith("-") and a not in APPLY_FLAGS for a in args[1:]):
            raise PolicyError(f"git apply flags not allowed: {args}")  # e.g. --unsafe-paths, --directory
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_PAGER": "cat", "LC_ALL": "C"}
        if identity:
            env.update(identity if isinstance(identity, dict) else GIT_IDENTITY)
        if extra_env:  # e.g. push credentials, given to this one git process only (github.py)
            env.update(extra_env)
        proc = subprocess.run(
            ["git", "-c", "core.autocrlf=false", "-c", "core.quotepath=off", *args],
            cwd=self.cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
            env=env, timeout=timeout,
        )
        if check and proc.returncode != 0:
            raise GitError(f"git {' '.join(args)} failed ({proc.returncode}): {proc.stderr.strip()[:500]}")
        return proc.stdout

    @staticmethod
    def _check_push(args: tuple[str, ...]) -> None:
        if any(a in FORBIDDEN_FLAGS or a.startswith("--force") for a in args):
            raise PolicyError(f"git push flags not allowed: {args}")
        refs = [a for a in args if not a.startswith("-")][1:]  # first is the remote
        if not refs:
            raise PolicyError("git push needs an explicit branch")
        for ref in refs:
            if ref.startswith("+") or ref.startswith(":"):
                raise PolicyError(f"force or delete refspec not allowed: {ref}")
            src, _, dst = ref.partition(":")
            for name in filter(None, (src, dst)):
                name = name.removeprefix("refs/heads/")
                if not FIX_BRANCH_RE.match(name):
                    raise PolicyError(f"push refused: {name!r} is not a grinlite/fix-* or grinlite/rollback-* branch")

    # -- helpers used by the harness ------------------------------------------------
    def head(self) -> str:
        return self.run("rev-parse", "HEAD").strip()

    def changed_files(self, base: str) -> list[tuple[str, str, int, int]]:
        """(status, path, added, removed) for the worktree vs `base`, untracked files included."""
        self.run("add", "-A")
        numstat = self.run("diff", "--cached", "--numstat", "--no-renames", safe_rev(base))
        status = self.run("diff", "--cached", "--name-status", "--no-renames", safe_rev(base))
        stats = {}
        for line in numstat.splitlines():
            parts = line.split("\t")
            if len(parts) == 3:
                a, r, path = parts
                stats[path] = (int(a) if a.isdigit() else 0, int(r) if r.isdigit() else 0)
        out = []
        for line in status.splitlines():
            parts = line.split("\t")
            if len(parts) >= 2:
                st, path = parts[0][:1], parts[-1]
                a, r = stats.get(path, (0, 0))
                out.append((st, path, a, r))
        return out

    def file_at(self, rev: str, path: str) -> str | None:
        proc = subprocess.run(
            ["git", "show", f"{safe_rev(rev)}:{path}"], cwd=self.cwd, capture_output=True,
            text=True, encoding="utf-8", errors="replace",
        )
        return proc.stdout if proc.returncode == 0 else None
