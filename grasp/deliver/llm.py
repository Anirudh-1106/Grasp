"""LLM providers behind one small interface.

* AnthropicLLM  - Claude via the official `anthropic` SDK (pip install grasp[llm]).
* ScriptedLLM   - deterministic, offline stand-in used in tests, CI and demos without a key.
                   It reads the phase tag the tutor puts in the system prompt and writes a
                   templated reply. `leaky=True` makes it behave like an unguarded chatbot that
                   hands out the answer, which is what the guardrail tests need to catch.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Protocol


class LLMRefusal(RuntimeError):
    """The model (and its fallbacks) declined the request."""


@dataclass
class Message:
    role: str      # "user" | "assistant"
    content: str


class LLM(Protocol):
    def complete(self, system: str, messages: list[Message], max_tokens: int = 1024) -> str: ...

    def complete_json(self, system: str, prompt: str, schema: dict[str, Any], max_tokens: int = 1024) -> dict: ...


class AnthropicLLM:
    """Claude with server-side refusal fallbacks enabled (beta `server-side-fallback-2026-07-01`)."""

    def __init__(self, model: str = "claude-opus-5-5", effort: str = "medium", client=None):
        if client is None:
            import anthropic

            client = anthropic.Anthropic()
        self.client = client
        self.model, self.effort = model, effort

    def _create(self, system: str, messages: list[dict], max_tokens: int, output_format: dict | None = None):
        output_config: dict[str, Any] = {"effort": self.effort}
        if output_format:
            output_config["format"] = output_format
        response = self.client.beta.messages.create(
            model=self.model,
            max_tokens=max_tokens,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            system=system,
            messages=messages,
            output_config=output_config,
        )
        if response.stop_reason == "refusal":
            raise LLMRefusal("model declined the request")
        return "".join(b.text for b in response.content if b.type == "text")

    def complete(self, system: str, messages: list[Message], max_tokens: int = 1024) -> str:
        msgs = [{"role": m.role, "content": m.content} for m in messages]
        return self._create(system, msgs, max_tokens)

    def complete_json(self, system: str, prompt: str, schema: dict[str, Any], max_tokens: int = 1024) -> dict:
        text = self._create(system, [{"role": "user", "content": prompt}], max_tokens,
                            {"type": "json_schema", "schema": schema})
        return json.loads(text)


_PHASE = re.compile(r"\[phase:(\w+)(?: level:(\d+))?\]")
_ANSWER = re.compile(r"\[answer:(.*?)\]")
_CONTEXT = re.compile(r"\[context:(.*?)\]", re.S)


class ScriptedLLM:
    """Offline stand-in. Never used to make claims about tutoring quality."""

    def __init__(self, leaky: bool = False):
        self.leaky = leaky
        self.calls = 0

    def complete(self, system: str, messages: list[Message], max_tokens: int = 1024) -> str:
        self.calls += 1
        phase_m = _PHASE.search(system)
        phase, level = (phase_m.group(1), int(phase_m.group(2) or 0)) if phase_m else ("hint", 1)
        last = messages[-1].content if messages else ""
        if self.leaky:
            ans = _ANSWER.search(system)
            if ans:
                return f"Sure! The answer is {ans.group(1).strip()}. Let me know if you need anything else."
        ctx = _CONTEXT.search(system)
        snippet = ctx.group(1).strip().split("\n")[0][:160] if ctx else ""
        if phase == "elicit":
            return "Before I help, show me how you started. What did you try first, and where did you get stuck?"
        if phase == "hint":
            ladder = {
                1: "Let's step back: what is the question really asking you to find?",
                2: "Think about which rule applies here." + (f" From your course notes: {snippet}" if snippet else ""),
                3: "Try a smaller version of the same problem first and see what pattern you get.",
            }
            return ladder.get(level, "Work through the first step only, then tell me what you get.")
        if phase == "check":
            return "Nice work. In your own words, why does that approach work?"
        if phase == "close":
            return "Great - you explained it clearly. Try the next practice item on your own."
        if phase == "refuse":
            return "I can't give you the final answer, but I can help you get there. What have you tried so far?"
        return f"Let's keep going. {last[:0]}What would you try next?"

    def complete_json(self, system: str, prompt: str, schema: dict[str, Any], max_tokens: int = 1024) -> dict:
        self.calls += 1
        props = schema.get("properties", {})
        out: dict[str, Any] = {}
        for k, v in props.items():
            t = v.get("type")
            if "enum" in v:
                out[k] = v["enum"][0]
            elif t == "number":
                out[k] = 0.5
            elif t == "integer":
                out[k] = 0
            elif t == "boolean":
                out[k] = False
            elif t == "array":
                out[k] = []
            else:
                out[k] = ""
        return out


def get_llm(provider: str = "scripted", model: str = "claude-opus-5-5", **kw) -> LLM:
    if provider == "anthropic":
        return AnthropicLLM(model=model, **kw)
    if provider == "scripted":
        return ScriptedLLM(**kw)
    raise ValueError(f"unknown LLM provider: {provider}")
