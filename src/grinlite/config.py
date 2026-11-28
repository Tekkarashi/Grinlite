"""Settings, read once from the environment (and `.env`).

Every limit here has a hard ceiling so a typo in `.env` cannot turn a budget off.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

# Hard ceilings: values above these are clamped, whatever .env says.
CEILINGS = {
    "max_cost": 10.0,
    "max_localize_trials": 200,
    "max_tool_calls": 200,
    "max_fix_attempts": 6,
    "max_wall_seconds": 3600,
    "test_timeout_seconds": 900,
    "max_patch_files": 20,
    "max_patch_lines": 400,
}


def _num(name: str, default: float, cast=float):
    raw = os.environ.get(name, "").strip()
    if not raw:
        return cast(default)
    try:
        return cast(raw)
    except ValueError as exc:  # fail loudly: a silent default could hide a typo in a limit
        raise SystemExit(f"Invalid value for {name}: {raw!r}") from exc


@dataclass
class Settings:
    home: Path  # the directory Grinlite runs from: traces/, reports/, .grinlite/
    effort: str = "high"
    max_tokens: int = 16000
    max_cost: float = 1.0          # in the provider's unit (credits for Adaption, USD for Anthropic)
    max_localize_trials: int = 40
    full_context: bool = False     # stress test: give the model everything, even when the culprit is known
    max_tool_calls: int = 40
    max_fix_attempts: int = 3
    max_wall_seconds: int = 600
    test_timeout_seconds: int = 120
    max_patch_files: int = 5
    max_patch_lines: int = 80
    dashboard_port: int = 8765
    github_token: str = ""
    github_repo: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def traces_dir(self) -> Path:
        return self.home / "traces"

    @property
    def reports_dir(self) -> Path:
        return self.home / "reports"

    @property
    def state_dir(self) -> Path:
        return self.home / ".grinlite"

    def clamp(self) -> "Settings":
        for key, ceiling in CEILINGS.items():
            value = getattr(self, key)
            if value <= 0:
                raise SystemExit(f"{key} must be positive (got {value})")
            if value > ceiling:
                setattr(self, key, type(value)(ceiling))
        if self.effort not in {"low", "medium", "high", "xhigh", "max"}:
            raise SystemExit(f"GRINLITE_EFFORT must be low|medium|high|xhigh|max (got {self.effort!r})")
        return self


def load_settings(home: Path | None = None) -> Settings:
    home = (home or Path.cwd()).resolve()
    load_dotenv(home / ".env", override=False)
    s = Settings(
        home=home,
        effort=os.environ.get("GRINLITE_EFFORT", "high").strip() or "high",
        max_cost=_num("GRINLITE_MAX_COST", _num("GRINLITE_MAX_COST_USD", 1.0)),
        max_localize_trials=_num("GRINLITE_MAX_LOCALIZE_TRIALS", 40, int),
        full_context=os.environ.get("GRINLITE_FULL_CONTEXT", "0").strip() == "1",
        max_tool_calls=_num("GRINLITE_MAX_TOOL_CALLS", 40, int),
        max_fix_attempts=_num("GRINLITE_MAX_FIX_ATTEMPTS", 3, int),
        max_wall_seconds=_num("GRINLITE_MAX_WALL_SECONDS", 600, int),
        test_timeout_seconds=_num("GRINLITE_TEST_TIMEOUT_SECONDS", 120, int),
        max_patch_files=_num("GRINLITE_MAX_PATCH_FILES", 5, int),
        max_patch_lines=_num("GRINLITE_MAX_PATCH_LINES", 80, int),
        dashboard_port=_num("GRINLITE_DASHBOARD_PORT", 8765, int),
        github_token=os.environ.get("GITHUB_TOKEN", "").strip(),
        github_repo=os.environ.get("GITHUB_REPO", "").strip(),
    )
    return s.clamp()
