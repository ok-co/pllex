"""Checks over formalised rules.

Two rules conflict when they bind the same actor and the same condition key
and one is an obligation while the other is a prohibition of a similar action.
A cycle in exception citations (article A excepts B and B excepts A) is reported
separately. Both can be artefacts of the formalisation rather than of the statute.
"""

from __future__ import annotations

import re
from collections import defaultdict

GENERIC_KEYS = {"", "always", "general", "none", "other", "default", "true", "applies"}


def _actor_name(actor) -> str:
    if isinstance(actor, str):
        return actor
    if isinstance(actor, dict):
        return actor.get("name") or actor.get("kind") or "other"
    return str(actor)


def _tokens(text: str) -> set[str]:
    return {token for token in re.findall(r"[a-z0-9]+", text.casefold()) if len(token) > 3}


def _similar(left: str, right: str) -> bool:
    a, b = _tokens(left), _tokens(right)
    if not a or not b:
        return False
    overlap = len(a & b) / min(len(a), len(b))
    return overlap >= 0.6


def find_conflicts(rules: list[dict]) -> list[dict]:
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for rule in rules:
        actors = [_actor_name(actor) for actor in rule.get("actors") or []]
        keys = [
            cond.get("key")
            for cond in rule.get("conditions") or []
            if isinstance(cond, dict) and cond.get("key") not in GENERIC_KEYS
        ]
        for actor in actors:
            for key in keys:
                groups[(actor, key)].append(rule)
    found = []
    seen = set()
    for (actor, key), grouped in groups.items():
        obligations = [rule for rule in grouped if rule.get("deontic") == "obligation"]
        prohibitions = [rule for rule in grouped if rule.get("deontic") == "prohibition"]
        for left in obligations:
            for right in prohibitions:
                if not _similar(left.get("action") or "", right.get("action") or ""):
                    continue
                mark = tuple(sorted((left.get("id"), right.get("id"))))
                if mark in seen:
                    continue
                seen.add(mark)
                found.append(
                    {
                        "actor": actor,
                        "condition": key,
                        "obligation": {"id": left.get("id"), "action": left.get("action"), "unit": left.get("unit")},
                        "prohibition": {"id": right.get("id"), "action": right.get("action"), "unit": right.get("unit")},
                    }
                )
    return found


def _article_of(citation: str) -> str | None:
    match = re.search(r"art\.?\s*(\d+)\s*(?:\[([0-9]+[a-z]*)\]|\^([0-9]+[a-z]*))?", citation or "", re.I)
    if not match:
        return None
    sup = match.group(2) or match.group(3)
    return f"{match.group(1)}^{sup}" if sup else match.group(1)


def find_exception_cycles(rules: list[dict]) -> list[list[str]]:
    """Articles whose exception citations form a cycle."""
    graph: dict[str, set[str]] = defaultdict(set)
    for rule in rules:
        source = rule.get("article")
        if not source:
            continue
        for citation in rule.get("exceptions") or []:
            if not isinstance(citation, str):
                continue
            target = _article_of(citation)
            if target and target != source:
                graph[source].add(target)
    cycles = []
    seen = set()

    def walk(node: str, stack: list[str]) -> None:
        if node in stack:
            cycle = stack[stack.index(node):] + [node]
            key = tuple(sorted(cycle))
            if key not in seen and len(cycle) > 2:
                seen.add(key)
                cycles.append(cycle)
            return
        if node in seen_nodes:
            return
        for nxt in graph.get(node, ()):
            walk(nxt, stack + [node])

    seen_nodes: set[str] = set()
    for node in list(graph):
        walk(node, [])
        seen_nodes.add(node)
    return cycles
