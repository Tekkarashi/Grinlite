"""Model providers. Grinlite treats the model as an interchangeable, untrusted component.

Presets:
  adaption    hosted open models through Adaption's OpenAI-compatible API (the Agentware
              partner; every builder gets free credits). Default when ADAPTION_API_KEY is set.
  groq        Groq's OpenAI-compatible API (free tier). Used when GROQ_API_KEY is set.
  anthropic   Claude through the official Anthropic SDK. Used when ANTHROPIC_API_KEY is set.
  openai      any other OpenAI-compatible endpoint: GRINLITE_BASE_URL + GRINLITE_API_KEY.
  none        no model at all: Grinlite still localizes the culprit and verifies a rollback.

The models form an escalation ladder (GRINLITE_MODELS, cheapest first): the next model is
only tried when the previous one could not produce a fix that passes verification.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field

from .agent import ModelTurn, ModelUnavailable

# Price per million tokens: (input, output, cached input), in the provider's unit.
ADAPTION_PRICES = {  # credits per 1M tokens, from docs.adaptionlabs.ai/inference-stacks/models
    "deepseek-v4-flash": (0.045, 0.14, 0.0015),
    "glm-5.3-flash": (0.15, 0.50, 0.03),
    "glm-5.2": (1.40, 4.40, 0.26),
    "qwen3.5-397b": (0.55, 3.50, 0.23),
    "qwen3.8-27b": (0.039, 1.25, 0.0039),
    "gemma-4-31b-it": (0.09, 0.34, 0.05),
    "gemma-4-26b-a4b-it": (0.077, 0.26, 0.043),
}
ANTHROPIC_PRICES = {  # USD per 1M tokens
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10),
    "claude-opus-5-5": (4.00, 20.00, 0.20),
    "claude-fable-5-2": (8.00, 40.00, 0.20),
}


@dataclass
class Provider:
    name: str
    kind: str                     # "openai" | "anthropic"
    models: list[str]
    unit: str                     # "credits" | "USD"
    prices: dict = field(default_factory=dict)
    base_url: str = ""
    key_env: str = ""

    def price(self, model: str) -> tuple[float, float, float]:
        if model in self.prices:
            return self.prices[model]
        # Unknown model: assume the most expensive known price so the cap still bites.
        return max(self.prices.values(), key=lambda p: p[1]) if self.prices else (10.0, 50.0, 1.0)

    def describe(self) -> str:
        return f"{self.name} ({' → '.join(self.models)})"


PRESETS = {
    "adaption": dict(kind="openai", base_url="https://api.prod.adaptionlabs.ai/api/v1", key_env="ADAPTION_API_KEY",
                     models=["deepseek-v4-flash", "glm-5.2"], unit="credits", prices=ADAPTION_PRICES),
    "groq": dict(kind="openai", base_url="https://api.groq.com/openai/v1", key_env="GROQ_API_KEY",
                 models=["openai/gpt-oss-120b"], unit="USD", prices={}),
    "anthropic": dict(kind="anthropic", key_env="ANTHROPIC_API_KEY",
                      models=["claude-haiku-5-5", "claude-opus-5-5"], unit="USD", prices=ANTHROPIC_PRICES),
    "openai": dict(kind="openai", base_url="", key_env="GRINLITE_API_KEY", models=[], unit="USD", prices={}),
}
AUTO_ORDER = ["adaption", "groq", "anthropic"]


def resolve_provider(env: dict | None = None) -> Provider | None:
    env = env if env is not None else os.environ
    choice = env.get("GRINLITE_PROVIDER", "auto").strip().lower() or "auto"
    if choice == "none":
        return None
    if choice == "auto":
        choice = next((n for n in AUTO_ORDER if env.get(PRESETS[n]["key_env"], "").strip()), "none")
        if choice == "none":
            return None
    if choice not in PRESETS:
        raise SystemExit(f"GRINLITE_PROVIDER must be one of auto, none, {', '.join(PRESETS)} (got {choice!r})")
    p = dict(PRESETS[choice])
    if choice == "openai":
        p["base_url"] = env.get("GRINLITE_BASE_URL", "").strip()
        if not p["base_url"]:
            raise SystemExit("GRINLITE_PROVIDER=openai needs GRINLITE_BASE_URL")
    if not env.get(p["key_env"], "").strip():
        raise SystemExit(f"Provider {choice!r} needs {p['key_env']} in .env")
    models = [m.strip() for m in env.get("GRINLITE_MODELS", "").split(",") if m.strip()] or p["models"]
    if not models:
        raise SystemExit("Set GRINLITE_MODELS (comma-separated, cheapest first)")
    if env.get("GRINLITE_UNIT"):
        p["unit"] = env["GRINLITE_UNIT"]
    return Provider(name=choice, kind=p["kind"], models=models, unit=p["unit"], prices=p["prices"],
                    base_url=p.get("base_url", ""), key_env=p["key_env"])


def make_backend(provider: Provider, model: str):
    if provider.kind == "anthropic":
        from .agent import AnthropicBackend
        refusal_fallback = os.environ.get("GRINLITE_REFUSAL_FALLBACK", "1").strip() != "0"
        return AnthropicBackend(model=model, refusal_fallback=refusal_fallback)
    return OpenAICompatBackend(provider.base_url, os.environ[provider.key_env].strip(), model)


# --------------------------------------------------------------------------- OpenAI-compatible

def to_openai_messages(system: str, messages: list[dict]) -> list[dict]:
    out: list[dict] = [{"role": "system", "content": system}]
    for m in messages:
        role, content = m["role"], m["content"]
        if role == "system":
            out.append({"role": "system", "content": content})
        elif role == "user":
            if isinstance(content, str):
                out.append({"role": "user", "content": content})
            else:
                for r in content:
                    if r.get("type") == "tool_result":
                        text = r["content"] if not r.get("is_error") else "ERROR: " + r["content"]
                        out.append({"role": "tool", "tool_call_id": r["tool_use_id"], "content": text})
        elif role == "assistant":
            text = "".join(b.get("text", "") for b in content if b.get("type") == "text")
            calls = [{"id": b["id"], "type": "function",
                      "function": {"name": b["name"], "arguments": json.dumps(b.get("input") or {})}}
                     for b in content if b.get("type") == "tool_use"]
            msg: dict = {"role": "assistant", "content": text or None}
            if calls:
                msg["tool_calls"] = calls
            out.append(msg)
    return out


def to_openai_tools(tool_defs: list[dict]) -> list[dict]:
    return [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                              "parameters": t["input_schema"]}} for t in tool_defs]


STOP_MAP = {"tool_calls": "tool_use", "stop": "end_turn", "length": "max_tokens", "content_filter": "refusal"}


class OpenAICompatBackend:
    def __init__(self, base_url: str, api_key: str, model: str):
        import openai

        self._openai = openai
        self.model = model
        self.client = openai.AsyncOpenAI(base_url=base_url, api_key=api_key, max_retries=3, timeout=180)

    async def complete(self, system: str, messages: list[dict], tools: list[dict], max_tokens: int, effort: str) -> ModelTurn:
        o = self._openai
        try:
            r = await self.client.chat.completions.create(
                model=self.model, messages=to_openai_messages(system, messages), tools=to_openai_tools(tools),
                tool_choice="auto", max_tokens=min(max_tokens, 16000),
            )
        except (o.AuthenticationError, o.PermissionDeniedError) as exc:
            raise ModelUnavailable(f"authentication failed: {exc}") from exc
        except o.BadRequestError as exc:
            raise ModelUnavailable(f"request rejected (400): {exc}") from exc
        except o.RateLimitError as exc:
            raise ModelUnavailable(f"rate limited after retries: {exc}") from exc
        except o.APIStatusError as exc:
            raise ModelUnavailable(f"API error {exc.status_code} after retries: {exc}") from exc
        except (o.APIConnectionError, o.APITimeoutError) as exc:
            raise ModelUnavailable(f"connection failed after retries: {exc}") from exc
        if not r.choices:
            raise ModelUnavailable("empty response (no choices)")
        choice = r.choices[0]
        msg = choice.message
        blocks: list[dict] = []
        reasoning = getattr(msg, "reasoning_content", None) or getattr(msg, "reasoning", None)
        if isinstance(reasoning, str) and reasoning.strip():
            blocks.append({"type": "thinking", "thinking": reasoning})
        if msg.content:
            blocks.append({"type": "text", "text": msg.content})
        for tc in msg.tool_calls or []:
            raw = tc.function.arguments or "{}"
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                data = {"__invalid_json__": raw[:2000]}
            blocks.append({"type": "tool_use", "id": tc.id, "name": tc.function.name, "input": data})
        u = r.usage
        cached = 0
        if u and getattr(u, "prompt_tokens_details", None):
            cached = getattr(u.prompt_tokens_details, "cached_tokens", 0) or 0
        usage = {
            "input_tokens": max(0, (u.prompt_tokens if u else 0) - cached),
            "cache_read_input_tokens": cached,
            "output_tokens": u.completion_tokens if u else 0,
        }
        history = [b for b in blocks if b["type"] != "thinking"]
        stop = STOP_MAP.get(choice.finish_reason or "", choice.finish_reason or "")
        if any(b["type"] == "tool_use" for b in blocks) and stop == "end_turn":
            stop = "tool_use"
        return ModelTurn(history, blocks, stop, usage, getattr(r, "id", "") or "", getattr(r, "model", self.model) or self.model)
