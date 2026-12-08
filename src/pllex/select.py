"""Choose the Kodeks pracy chapters formalised in this pilot."""

from __future__ import annotations

import unicodedata


def _fold(text: str) -> str:
    text = (text or "").casefold().replace("ł", "l")
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def article_blocks(units: list[dict]) -> list[dict]:
    """Group each article with the descendant units that follow it."""
    blocks: list[dict] = []
    current: dict | None = None
    division = ""
    chapter = ""
    for unit in units:
        if unit["kind"] == "dzial":
            division = f"{unit.get('heading', '')} {unit.get('title', '')}".strip()
            chapter = ""
            current = None
        elif unit["kind"] == "rozdzial":
            chapter = f"{unit.get('heading', '')} {unit.get('title', '')}".strip()
            current = None
        elif unit["kind"] == "oddzial":
            if current is not None:
                current = None
        elif unit["kind"] == "art":
            current = {
                "unit": unit,
                "children": [],
                "division": unit.get("division") or division,
                "chapter": unit.get("chapter") or chapter,
            }
            blocks.append(current)
        elif current is not None and unit["id"].startswith(current["unit"]["id"] + "/"):
            current["children"].append(unit)
        else:
            current = None
    return blocks


def in_pilot(block: dict) -> bool:
    division = _fold(block["division"])
    chapter = _fold(block["chapter"])
    if "czas pracy" in division:
        return True
    if "stosunek pracy" in division and "umowa o prace" in chapter:
        return True
    # Art. 22 and its neighbours define the employment relationship that the
    # contract chapter applies. They sit in the general chapter of the same division.
    if "stosunek pracy" in division and "przepisy ogolne" in chapter:
        number = block["unit"]["n"]
        base = number.split("^", 1)[0]
        return base.isdigit() and base in {"22", "23", "24"}
    return False


def pilot_articles(units: list[dict]) -> list[dict]:
    chosen = []
    for block in article_blocks(units):
        if not in_pilot(block):
            continue
        text = block["unit"].get("text") or ""
        if block["unit"].get("repealed") and len(text) < 40:
            continue
        chosen.append(block)
    return chosen


def block_text(block: dict) -> str:
    parts = []
    own = (block["unit"].get("text") or "").strip()
    if own:
        parts.append(own)
    for child in block["children"]:
        heading = child.get("heading") or ""
        body = (child.get("text") or "").strip()
        line = f"{heading} {body}".strip()
        if line:
            parts.append(line)
    return "\n".join(parts)
