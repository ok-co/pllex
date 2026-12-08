"""Offline token estimate for the dry run.

Anthropic does not publish the Claude tokenizer. ``tiktoken``'s ``o200k_base``
encoding is a stand-in, so every figure it produces is an estimate. The live
pilot logs the token counts the API returns and does not use this module for
the budget guard.
"""

from __future__ import annotations

COUNTER = "tiktoken o200k_base"


def count_tokens(text: str) -> int:
    import tiktoken

    encoding = tiktoken.get_encoding("o200k_base")
    return len(encoding.encode(text or ""))
