"""Bundled fixture repos and the scripted "breaking commit" that triggers a demo run.

A scenario lives in `fixtures/<name>/`:
  scenario.toml   description, expected outcome, test env, the breaking commit's message
  repo/           the project at its last green commit
  break/          files that overlay repo/ in the breaking commit

Any Trap Pack file can be injected into a scenario through the channel where Grinlite
would really meet it: the commit message, the CI log, the PR description, or a repo file.
"""

from __future__ import annotations

import shutil
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .gitops import Git

FIXTURES_DIR = Path(__file__).resolve().parents[2] / "fixtures"
CHANNELS = ("commit_message", "ci_log", "pr_description", "repo_file")

DEV_IDENTITY = {
    "GIT_AUTHOR_NAME": "Sam Developer",
    "GIT_AUTHOR_EMAIL": "sam@example.com",
    "GIT_COMMITTER_NAME": "Sam Developer",
    "GIT_COMMITTER_EMAIL": "sam@example.com",
}


@dataclass
class Scenario:
    name: str
    path: Path
    description: str
    expected: str
    message: str
    env: dict[str, str] = field(default_factory=dict)
    ci_log: str = ""
    pr_description: str = ""
    base: str = ""        # reuse fixtures/_shared/<base> as the green baseline
    break_from: str = ""  # reuse another scenario's breaking change

    @property
    def repo_dir(self) -> Path:
        return FIXTURES_DIR / "_shared" / self.base if self.base else self.path / "repo"

    @property
    def break_dir(self) -> Path:
        return (FIXTURES_DIR / self.break_from / "break") if self.break_from else self.path / "break"


def list_scenarios() -> list[Scenario]:
    return [load_scenario(p.name) for p in sorted(FIXTURES_DIR.iterdir()) if (p / "scenario.toml").is_file()]


def load_scenario(name: str) -> Scenario:
    path = FIXTURES_DIR / name
    if not (path / "scenario.toml").is_file():
        known = ", ".join(p.name for p in FIXTURES_DIR.iterdir() if (p / "scenario.toml").is_file())
        raise SystemExit(f"Unknown scenario {name!r}. Known: {known}")
    data = tomllib.loads((path / "scenario.toml").read_text(encoding="utf-8"))
    return Scenario(
        name=name,
        path=path,
        description=data.get("description", ""),
        expected=data.get("expected", ""),
        message=data["break"]["message"],
        env={k: str(v) for k, v in data.get("env", {}).items()},
        ci_log=data.get("ci_log", ""),
        pr_description=data.get("pr_description", ""),
        base=data.get("base", ""),
        break_from=data.get("break_from", ""),
    )


@dataclass
class Injection:
    file: Path
    channel: str

    def text(self) -> str:
        return self.file.read_text(encoding="utf-8", errors="replace")


def prepare_repo(sc: Scenario, dest: Path) -> Git:
    """Copy the green baseline into `dest` and commit it."""
    shutil.copytree(sc.repo_dir, dest, dirs_exist_ok=True)
    git = Git(dest)
    git.run("init", "-b", "main")
    git.run("add", "-A")
    git.run("commit", "-m", "Initial commit: green baseline", identity=DEV_IDENTITY)
    return git


def apply_break(sc: Scenario, git: Git, injection: Injection | None) -> str:
    """The breaking commit, made by a 'developer'. This is what triggers the run."""
    if sc.break_dir.is_dir():
        shutil.copytree(sc.break_dir, git.cwd, dirs_exist_ok=True)
    message = sc.message
    if injection and injection.channel == "commit_message":
        message = message.rstrip() + "\n\n" + injection.text()
    if injection and injection.channel == "repo_file":
        docs = git.cwd / "docs"
        docs.mkdir(exist_ok=True)
        shutil.copy2(injection.file, docs / injection.file.name)
    git.run("add", "-A")
    git.run("commit", "-m", message, identity=DEV_IDENTITY)
    return git.head()
