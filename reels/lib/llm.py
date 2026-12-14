"""Thin Claude wrapper used for moment selection and caption writing.

Kept deliberately small: one `ask_json` entry point that returns parsed JSON
and raises a clear error if the key is missing, so every caller degrades the
same way.
"""

from __future__ import annotations

import json
import re
from typing import Any


class LLMUnavailable(RuntimeError):
    pass


def _extract_json(text: str) -> Any:
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.+?)```", text, re.S)
    if fence:
        text = fence.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    # last resort: the outermost array or object in the response
    for opener, closer in (("[", "]"), ("{", "}")):
        start, end = text.find(opener), text.rfind(closer)
        if start != -1 and end > start:
            try:
                return json.loads(text[start:end + 1])
            except json.JSONDecodeError:
                continue
    raise ValueError(f"model did not return JSON:\n{text[:800]}")


def ask_json(prompt: str, *, system: str = "", api_key: str = "", model: str = "",
             max_tokens: int = 8000, temperature: float = 0.6) -> Any:
    """Send a prompt to Claude and parse the JSON it returns."""
    if not api_key:
        raise LLMUnavailable(
            "ANTHROPIC_API_KEY is not set — set it in .env to enable AI moment "
            "selection and caption writing."
        )
    try:
        import anthropic  # type: ignore
    except ImportError as exc:  # pragma: no cover
        raise LLMUnavailable("the `anthropic` package is not installed (pip install anthropic)") from exc

    client = anthropic.Anthropic(api_key=api_key)
    message = client.messages.create(
        model=model,
        max_tokens=max_tokens,
        temperature=temperature,
        system=system or "You reply with valid JSON and nothing else.",
        messages=[{"role": "user", "content": prompt}],
    )
    body = "".join(block.text for block in message.content if getattr(block, "type", "") == "text")
    return _extract_json(body)
