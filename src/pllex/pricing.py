"""Token prices for the pilot model.

Source: Anthropic, "Pricing", https://platform.claude.com/docs/en/about-claude/pricing
(consulted 8 December 2026). Claude Sonnet 5.5:

- base input: $2 / million tokens
- 5-minute cache writes: $2.50 / million tokens
- 1-hour cache writes: $4 / million tokens
- cache hits and refreshes: $0.10 / million tokens (0.05 times base input)
- output: $10 / million tokens

``input_tokens`` in the Messages API is the uncached input. Cache creation and
cache reads are reported separately and are not added again.
"""

from __future__ import annotations

MODEL = "claude-sonnet-5-5"

# Planning assumption for the dry run only. Not a measurement.
ASSUMED_OUTPUT_TOKENS_PER_ARTICLE = 650
SOURCE = "https://platform.claude.com/docs/en/about-claude/pricing"
PRICES_PER_MTOK = {
    "input": 2.0,
    "cache_write_5m": 2.5,
    "cache_write_1h": 4.0,
    "cache_read": 0.10,
    "output": 10.0,
}


def usage_cost(usage: dict) -> dict:
    """Return token counts and USD for one Messages API usage object."""
    input_tokens = int(usage.get("input_tokens") or 0)
    output_tokens = int(usage.get("output_tokens") or 0)
    cache_read = int(usage.get("cache_read_input_tokens") or 0)
    cache_write = int(usage.get("cache_creation_input_tokens") or 0)
    details = usage.get("cache_creation") or {}
    write_5m = int(details.get("ephemeral_5m_input_tokens") or 0)
    write_1h = int(details.get("ephemeral_1h_input_tokens") or 0)
    if write_5m or write_1h:
        # The breakdown is the part of cache_creation_input_tokens, not an extra charge.
        unsplit = max(0, cache_write - write_5m - write_1h)
        write_5m += unsplit
    else:
        write_5m = cache_write
        write_1h = 0
    million = 1_000_000
    usd = (
        input_tokens * PRICES_PER_MTOK["input"]
        + write_5m * PRICES_PER_MTOK["cache_write_5m"]
        + write_1h * PRICES_PER_MTOK["cache_write_1h"]
        + cache_read * PRICES_PER_MTOK["cache_read"]
        + output_tokens * PRICES_PER_MTOK["output"]
    ) / million
    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cache_read_input_tokens": cache_read,
        "cache_write_5m_tokens": write_5m,
        "cache_write_1h_tokens": write_1h,
        "usd": usd,
    }


def estimate_cached_run(
    system_tokens: int,
    batches: list[tuple[int, int]],
    output_per_article: int = ASSUMED_OUTPUT_TOKENS_PER_ARTICLE,
    budget: float = 10.0,
) -> dict:
    """Price a sequence of cached calls.

    ``batches`` is ``(user_input_tokens, article_count)`` in call order.
    The first call writes the system prompt to the 5-minute cache. Later calls
    read it. Output tokens are ``output_per_article`` times the articles in
    the call.     That output figure is an assumption.
    """
    return _price_batches(system_tokens, batches, output_per_article, budget)


def _price_batches(system_tokens, batches, output_per_article, budget) -> dict:
    calls = []
    spent_all = 0.0
    spent_under = 0.0
    articles_all = 0
    articles_under = 0
    fresh_input = 0
    cache_write = 0
    cache_read = 0
    assumed_output = 0
    crossed = False
    for index, (user_tokens, articles) in enumerate(batches):
        output_tokens = output_per_article * articles
        write = system_tokens if index == 0 else 0
        read = 0 if index == 0 else system_tokens
        usd = (
            user_tokens * PRICES_PER_MTOK["input"]
            + write * PRICES_PER_MTOK["cache_write_5m"]
            + read * PRICES_PER_MTOK["cache_read"]
            + output_tokens * PRICES_PER_MTOK["output"]
        ) / 1_000_000
        include = not crossed and spent_under + usd <= budget
        if not include:
            crossed = True
        calls.append({
            "user_tokens": user_tokens,
            "articles": articles,
            "assumed_output_tokens": output_tokens,
            "cache_write_tokens": write,
            "cache_read_tokens": read,
            "estimated_usd": usd,
            "included_under_budget": include,
        })
        fresh_input += user_tokens
        cache_write += write
        cache_read += read
        assumed_output += output_tokens
        spent_all += usd
        articles_all += articles
        if include:
            spent_under += usd
            articles_under += articles
    input_only = (
        fresh_input * PRICES_PER_MTOK["input"]
        + cache_write * PRICES_PER_MTOK["cache_write_5m"]
        + cache_read * PRICES_PER_MTOK["cache_read"]
    ) / 1_000_000
    return {
        "calls": calls,
        "system_tokens": system_tokens,
        "fresh_input_tokens": fresh_input,
        "cache_write_5m_tokens": cache_write,
        "cache_read_tokens": cache_read,
        "input_tokens_counted": fresh_input + cache_write,
        "assumed_output_tokens": assumed_output,
        "articles": articles_all,
        "articles_under_budget": articles_under,
        "estimated_usd": spent_all,
        "estimated_usd_under_budget": spent_under,
        "input_only_estimated_usd": input_only,
        "budget_usd": budget,
        "estimate_exceeds_budget": spent_all > budget,
    }
