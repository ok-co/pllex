"""Formalise selected Kodeks pracy articles with Claude.

The call uses the Messages API, a cached system prompt, and several articles
per request. Every response's token counts are appended to
``data/formalize/calls.jsonl``. Spending stops at ``BUDGET_USD`` before the
next request would be likely to cross it. The Anthropic Batch API is not used:
it is cheaper, but it is asynchronous and this stage has to compile the Lean
before it can report.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path

from pllex.consistency import find_conflicts, find_exception_cycles
from pllex.lean_render import render_module
from pllex.paths import CORPUS, FORMAL, LEAN
from pllex.pricing import ASSUMED_OUTPUT_TOKENS_PER_ARTICLE, MODEL, SOURCE, estimate_cached_run, usage_cost
from pllex.select import block_text, pilot_articles
from pllex.tokens import COUNTER, count_tokens

BUDGET_USD = 10.0
API_URL = "https://api.anthropic.com/v1/messages"
BATCH_SIZE = 3

SYSTEM = """You formalise articles of the Polish Labour Code (Kodeks pracy) into JSON.

Return only a JSON array, with no markdown. One element per input article, in the same order:

{
  "unit": "<the unit id you were given>",
  "article": "<the article number you were given>",
  "rules": [
    {
      "deontic": "obligation | prohibition | permission | definition | empowerment | declaration",
      "actors": ["employer"],
      "action": "one English clause naming the conduct",
      "conditions": [{"key": "snake_case", "text": "the condition, in Polish, close to the statute"}],
      "exceptions": ["art. 25 § 3"],
      "deadlines": ["7 days"],
      "citations": ["art. 29 § 1"],
      "source": "a Polish quotation of at most 240 characters from this article"
    }
  ]
}

Actor values: employer, employee, young_employee, pregnant_employee, employee_parent, trade_union, labour_inspector, establishment, minister, court. For anyone else use "other:<short English name>".

Rules of extraction:
- One rule is one deontic statement. A definition is deontic "definition".
- Do not invent a duty, a permission, or an exception that the article does not state.
- exceptions and citations are citation strings copied from the article, not paraphrases. Use "art. N", "art. N[3a]", "§ N", "§ N[1]", "ust. N", "pkt N".
- condition keys are stable English snake_case. Reuse a key when two articles state the same condition.
- If the article is only "(uchylony)", return an empty rules list.
- Prefer fewer accurate rules over a rule for every clause. Most articles need 1 to 5 rules.
"""


def _load_kp_units() -> list[dict]:
    for name in ("ustawa_1974_141.jsonl", "DU_1974_141.jsonl"):
        path = CORPUS / name
        if path.exists():
            return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    raise SystemExit("missing Kodeks pracy units; run `python -m pllex import` against a poland-law checkout first")


def _spent(calls: list[dict]) -> float:
    return sum(call.get("usd") or 0 for call in calls)


def _load_calls() -> list[dict]:
    path = FORMAL / "calls.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _append_call(record: dict) -> None:
    FORMAL.mkdir(parents=True, exist_ok=True)
    with (FORMAL / "calls.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def _extract_json(text: str):
    start = text.find("[")
    end = text.rfind("]")
    if start >= 0 and end > start:
        try:
            return json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            pass
    # The model sometimes returns one JSON object per article, one per line,
    # instead of a single array. Accept a concatenation of objects.
    decoder = json.JSONDecoder()
    items, pos = [], text.find("{")
    while 0 <= pos < len(text):
        item, pos = decoder.raw_decode(text, pos)
        items.append(item)
        pos = text.find("{", pos)
    if not items:
        raise ValueError("response did not contain a JSON array")
    return items


def _call(api_key: str, user: str, max_tokens: int = 8000) -> dict:
    payload = {
        "model": MODEL,
        "max_tokens": max_tokens,
        "system": [
            {
                "type": "text",
                "text": SYSTEM,
                "cache_control": {"type": "ephemeral"},
            }
        ],
        "messages": [{"role": "user", "content": user}],
    }
    request = urllib.request.Request(
        API_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "content-type": "application/json",
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            body = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        raise RuntimeError(f"Anthropic HTTP {exc.code}: {detail[:800]}") from exc
    text = "".join(block.get("text", "") for block in body.get("content") or [] if block.get("type") == "text")
    return {"text": text, "usage": body.get("usage") or {}, "stop_reason": body.get("stop_reason"), "model": body.get("model")}


def _user_message(blocks: list[dict]) -> str:
    parts = []
    for block in blocks:
        unit = block["unit"]
        parts.append(
            "\n".join(
                [
                    f"unit: {unit['id']}",
                    f"article: {unit['n']}",
                    f"division: {block['division']}",
                    f"chapter: {block['chapter']}",
                    "text:",
                    block_text(block),
                ]
            )
        )
    return "\n\n---\n\n".join(parts)


def _normalise(payload: dict, block: dict, ordinal: int) -> list[dict]:
    rules = []
    for index, rule in enumerate(payload.get("rules") or [], start=1):
        if not isinstance(rule, dict) or not (rule.get("action") or "").strip():
            continue
        actors = rule.get("actors") or []
        if isinstance(actors, str):
            actors = [actors]
        conditions = []
        for cond in rule.get("conditions") or []:
            if isinstance(cond, str):
                conditions.append({"key": re.sub(r"[^a-z0-9]+", "_", cond.casefold()).strip("_") or "condition", "text": cond})
            elif isinstance(cond, dict) and (cond.get("key") or cond.get("text")):
                key = re.sub(r"[^a-z0-9]+", "_", str(cond.get("key") or "condition").casefold()).strip("_")
                conditions.append({"key": key or "condition", "text": str(cond.get("text") or "")})
        rules.append(
            {
                "id": f"kp-{block['unit']['n'].replace('^', '_')}-{ordinal}-{index}",
                "unit": block["unit"]["id"],
                "article": block["unit"]["n"],
                "deontic": rule.get("deontic") or "declaration",
                "actors": actors,
                "action": str(rule.get("action")).strip(),
                "conditions": conditions,
                "exceptions": [str(item) for item in rule.get("exceptions") or [] if isinstance(item, str)],
                "deadlines": [str(item) for item in rule.get("deadlines") or [] if isinstance(item, (str, int, float))],
                "citations": [str(item) for item in rule.get("citations") or [] if isinstance(item, str)],
                "source": str(rule.get("source") or "")[:240],
                "division": block["division"],
                "chapter": block["chapter"],
            }
        )
    return rules


def formalize(budget: float = BUDGET_USD) -> dict:
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        raise SystemExit("ANTHROPIC_API_KEY is not set; formalisation was not run and no API cost was incurred.")
    blocks = pilot_articles(_load_kp_units())
    FORMAL.mkdir(parents=True, exist_ok=True)
    calls = _load_calls()
    spent = _spent(calls)
    done_units = {rule["unit"] for call in calls for rule in _rules_of_call(call)}
    # Rules already saved on disk win over re-reading call payloads.
    saved = FORMAL / "rules.json"
    rules: list[dict] = []
    if saved.exists():
        rules = json.loads(saved.read_text(encoding="utf-8"))
        done_units = {rule["unit"] for rule in rules}
    pending = [block for block in blocks if block["unit"]["id"] not in done_units]
    print(f"pilot articles {len(blocks)} pending {len(pending)} spent ${spent:.4f}", flush=True)
    last_usd_per_article = None
    index = 0
    while index < len(pending):
        if spent >= budget - 0.05:
            print(f"stop: spent ${spent:.4f} reached the ${budget:.2f} budget", flush=True)
            break
        batch = pending[index : index + BATCH_SIZE]
        if last_usd_per_article is not None:
            estimate = last_usd_per_article * len(batch) * 1.35
            if spent + estimate > budget:
                if len(batch) > 1:
                    batch = batch[:1]
                    estimate = last_usd_per_article * 1.35
                if spent + estimate > budget:
                    print(f"stop: next call estimated ${estimate:.4f} would cross ${budget:.2f}", flush=True)
                    break
        user = _user_message(batch)
        print(f"call articles {[b['unit']['n'] for b in batch]}", flush=True)
        result = _call(api_key, user)
        cost = usage_cost(result["usage"])
        record = {
            "model": result.get("model") or MODEL,
            "articles": [block["unit"]["n"] for block in batch],
            "units": [block["unit"]["id"] for block in batch],
            "stop_reason": result["stop_reason"],
            **cost,
        }
        (FORMAL / "prompts").mkdir(parents=True, exist_ok=True)
        prompt_path = FORMAL / "prompts" / f"{len(calls):04d}.json"
        prompt_path.write_text(
            json.dumps({"user": user, "response": result["text"], "usage": result["usage"]}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        parsed = None
        error = None
        try:
            if result["stop_reason"] == "max_tokens":
                raise ValueError("truncated at max_tokens")
            parsed = _extract_json(result["text"])
        except (ValueError, json.JSONDecodeError) as exc:
            error = str(exc)
        record["error"] = error
        _append_call(record)
        calls.append(record)
        spent += cost["usd"]
        print(
            f"  tokens in={cost['input_tokens']} out={cost['output_tokens']} "
            f"cache_read={cost['cache_read_input_tokens']} cache_write={cost['cache_write_5m_tokens']} "
            f"usd={cost['usd']:.4f} total={spent:.4f}",
            flush=True,
        )
        if parsed is None:
            # One repair, still inside the budget. A repair that would cross $10 is skipped.
            if spent < budget - 0.4 and error:
                repair_user = user + f"\n\nThe previous reply was not usable ({error}). Return only the JSON array."
                repair = _call(api_key, repair_user)
                repair_cost = usage_cost(repair["usage"])
                repair_record = {
                    "model": repair.get("model") or MODEL,
                    "articles": record["articles"],
                    "units": record["units"],
                    "stop_reason": repair["stop_reason"],
                    "repair": True,
                    **repair_cost,
                }
                try:
                    parsed = _extract_json(repair["text"]) if repair["stop_reason"] != "max_tokens" else None
                    if parsed is None:
                        repair_record["error"] = "truncated or empty"
                except (ValueError, json.JSONDecodeError) as exc:
                    repair_record["error"] = str(exc)
                _append_call(repair_record)
                calls.append(repair_record)
                spent += repair_cost["usd"]
            if parsed is None:
                index += len(batch)
                last_usd_per_article = cost["usd"] / max(1, len(batch))
                continue
        by_unit = {}
        if isinstance(parsed, list):
            for item in parsed:
                if isinstance(item, dict) and item.get("unit"):
                    by_unit[item["unit"]] = item
        for ordinal, block in enumerate(batch, start=1):
            payload = by_unit.get(block["unit"]["id"]) or (parsed[ordinal - 1] if ordinal - 1 < len(parsed) else {"rules": []})
            if not isinstance(payload, dict):
                payload = {"rules": []}
            rules.extend(_normalise(payload, block, ordinal))
        saved.write_text(json.dumps(rules, ensure_ascii=False, indent=2), encoding="utf-8")
        last_usd_per_article = cost["usd"] / max(1, len(batch))
        index += len(batch)
        if spent >= budget:
            print(f"stop: spent ${spent:.4f}", flush=True)
            break

    lean_path = LEAN / "PlLex" / "Generated" / "Kp.lean"
    lean_path.write_text(render_module(rules), encoding="utf-8")
    conflicts = find_conflicts(rules)
    cycles = find_exception_cycles(rules)
    covered = sorted({rule["unit"] for rule in rules})
    summary = {
        "model": MODEL,
        "budget_usd": budget,
        "spent_usd": round(spent, 6),
        "pilot_articles_available": len(blocks),
        "articles_formalised": len(covered),
        "rules": len(rules),
        "calls": len(calls),
        "tokens": _token_totals(calls),
        "conflicts": conflicts,
        "exception_cycles": cycles,
        "chapters": sorted({(block["division"], block["chapter"]) for block in blocks}),
    }
    (FORMAL / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


def _rules_of_call(call: dict) -> list[dict]:
    return []


def dry_run(budget: float = BUDGET_USD) -> dict:
    """Count the prompts that ``formalize`` would send and estimate the price.

    Does not read ``ANTHROPIC_API_KEY`` and does not call the API. Input tokens
    are counted with tiktoken. Output tokens are a planning assumption.
    """
    blocks = pilot_articles(_load_kp_units())
    batches = [blocks[index: index + BATCH_SIZE] for index in range(0, len(blocks), BATCH_SIZE)]
    system_tokens = count_tokens(SYSTEM)
    priced_batches = []
    for batch in batches:
        user = _user_message(batch)
        priced_batches.append((count_tokens(user), len(batch)))
    priced = estimate_cached_run(system_tokens, priced_batches, budget=budget)
    priced["article_count"] = priced.pop("articles")
    chapters = []
    seen = set()
    for block in blocks:
        key = (block["division"], block["chapter"])
        if key not in seen:
            seen.add(key)
            chapters.append({"division": block["division"], "chapter": block["chapter"]})
    return {
        "act": "kodeks-pracy",
        "eli": "DU/1974/141",
        "model": MODEL,
        "price_source": SOURCE,
        "prices_per_mtok": {
            "input": 2.0,
            "cache_write_5m": 2.5,
            "cache_read": 0.10,
            "output": 10.0,
        },
        "token_counter": COUNTER,
        "token_counter_note": (
            "Input tokens are counted with tiktoken o200k_base. That is not "
            "Anthropic's tokenizer, so the count and the dollars are estimates. "
            "A live run logs the API's own input, output and cache token counts "
            "and stops at the budget using those counts."
        ),
        "assumed_output_tokens_per_article": ASSUMED_OUTPUT_TOKENS_PER_ARTICLE,
        "output_assumption": (
            f"{ASSUMED_OUTPUT_TOKENS_PER_ARTICLE} output tokens per article is a "
            "planning assumption, not a measurement. No API call was made."
        ),
        "cache_assumption": (
            "The system prompt is written to the 5-minute cache on the first call "
            "and read on the later calls. That holds if the calls stay inside the cache window."
        ),
        "batch_size": BATCH_SIZE,
        "articles": [block["unit"]["n"] for block in blocks],
        "chapters": chapters,
        **priced,
    }


def write_dry_run(budget: float = BUDGET_USD) -> dict:
    summary = dry_run(budget=budget)
    FORMAL.mkdir(parents=True, exist_ok=True)
    (FORMAL / "dry-run.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


def _token_totals(calls: list[dict]) -> dict:
    keys = [
        "input_tokens",
        "output_tokens",
        "cache_read_input_tokens",
        "cache_write_5m_tokens",
        "cache_write_1h_tokens",
    ]
    return {key: sum(int(call.get(key) or 0) for call in calls) for key in keys}
