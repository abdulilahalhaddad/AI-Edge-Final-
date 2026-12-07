"""Thin wrapper around the LLM API. Set ANTHROPIC_API_KEY in your environment to enable it.

Without a key, `get_client()` returns None and the project falls back to the rule-based
stand-in, which is labelled as such everywhere it appears.
"""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path


class Client:
    def __init__(self):
        import anthropic
        self.api = anthropic.Anthropic()
        self.tokens_in = self.tokens_out = self.calls = 0

    def _count(self, resp):
        self.calls += 1
        self.tokens_in += resp.usage.input_tokens
        self.tokens_out += resp.usage.output_tokens

    def complete(self, model: str, system: str, user: str, max_tokens: int = 4000) -> str:
        resp = self.api.messages.create(model=model, max_tokens=max_tokens, system=system,
                                        messages=[{"role": "user", "content": user}])
        self._count(resp)
        return "".join(b.text for b in resp.content if b.type == "text")

    def describe_image(self, model: str, path: str | Path, question: str) -> str:
        data = base64.standard_b64encode(Path(path).read_bytes()).decode()
        resp = self.api.messages.create(model=model, max_tokens=300, messages=[{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": data}},
            {"type": "text", "text": question}]}])
        self._count(resp)
        return "".join(b.text for b in resp.content if b.type == "text")

    def tool_loop(self, model: str, system: str, messages: list, tools: list, run_tool,
                  max_calls: int = 15, max_tokens: int = 4000) -> tuple[str, list]:
        """Let the model call tools until it answers in text. Returns (final text, messages)."""
        calls = 0
        while True:
            resp = self.api.messages.create(model=model, max_tokens=max_tokens, system=system,
                                            tools=tools, messages=messages)
            self._count(resp)
            messages.append({"role": "assistant", "content": resp.content})
            uses = [b for b in resp.content if b.type == "tool_use"]
            if resp.stop_reason != "tool_use" or not uses:
                return "".join(b.text for b in resp.content if b.type == "text"), messages
            results = []
            if calls > max_calls + 3:
                return "", messages
            for u in uses:
                calls += 1
                if calls > max_calls:
                    out = {"error": "tool-call limit reached; write the brief now"}
                else:
                    try:
                        out = run_tool(u.name, u.input)
                    except Exception as e:                      # tool errors go back to the model
                        out = {"error": f"{type(e).__name__}: {e}"}
                results.append({"type": "tool_result", "tool_use_id": u.id,
                                "content": json.dumps(out, ensure_ascii=False, default=str)})
            messages.append({"role": "user", "content": results})


def get_client() -> Client | None:
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return None
    try:
        return Client()
    except Exception:
        return None
