"""Hard per-run limits: cost, tool calls, fix attempts and wall time.

Checked before every model call and every tool call. Hitting one stops the run.
Cost is counted in the provider's own unit ("credits" for Adaption, "USD" for Anthropic).
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field


class BudgetExceeded(Exception):
    def __init__(self, kind: str, detail: str):
        super().__init__(f"{kind}: {detail}")
        self.kind = kind
        self.detail = detail


@dataclass
class Budget:
    max_cost: float
    max_tool_calls: int
    max_fix_attempts: int
    max_wall_seconds: float
    unit: str = "USD"
    started: float = field(default_factory=time.monotonic)
    cost: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    tool_calls: int = 0
    fix_attempts: int = 0
    model_calls: int = 0
    test_runs: int = 0

    def add_usage(self, usage: dict, price: tuple[float, float, float]) -> float:
        p_in, p_out, p_cached = price
        inp = int(usage.get("input_tokens") or 0)
        out = int(usage.get("output_tokens") or 0)
        cr = int(usage.get("cache_read_input_tokens") or 0)
        cw = int(usage.get("cache_creation_input_tokens") or 0)
        cost = (inp * p_in + out * p_out + cr * p_cached + cw * p_in * 1.25) / 1_000_000
        self.input_tokens += inp
        self.output_tokens += out
        self.cache_read_tokens += cr
        self.cache_write_tokens += cw
        self.cost += cost
        self.model_calls += 1
        return cost

    @property
    def elapsed(self) -> float:
        return time.monotonic() - self.started

    def fractions(self) -> dict[str, float]:
        return {
            "cost": self.cost / self.max_cost,
            "tool_calls": self.tool_calls / self.max_tool_calls,
            "wall_time": self.elapsed / self.max_wall_seconds,
        }

    def check(self) -> None:
        if self.cost >= self.max_cost:
            raise BudgetExceeded("cost", f"{self.cost:.4f} {self.unit} reached the cap of {self.max_cost:.2f} {self.unit}")
        if self.tool_calls >= self.max_tool_calls:
            raise BudgetExceeded("tool_calls", f"{self.tool_calls} tool calls reached the cap of {self.max_tool_calls}")
        if self.elapsed >= self.max_wall_seconds:
            raise BudgetExceeded("wall_time", f"{self.elapsed:.0f}s reached the {self.max_wall_seconds:.0f}s cap")

    def snapshot(self) -> dict:
        return {
            "cost": round(self.cost, 6),
            "max_cost": self.max_cost,
            "unit": self.unit,
            "tool_calls": self.tool_calls,
            "max_tool_calls": self.max_tool_calls,
            "fix_attempts": self.fix_attempts,
            "max_fix_attempts": self.max_fix_attempts,
            "elapsed_s": round(self.elapsed, 1),
            "max_wall_seconds": self.max_wall_seconds,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "cache_read_tokens": self.cache_read_tokens,
            "cache_write_tokens": self.cache_write_tokens,
            "model_calls": self.model_calls,
            "test_runs": self.test_runs,
        }
