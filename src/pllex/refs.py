"""Extract and resolve cross-references without a language model.

A reference is resolved when the cited act is in the parsed corpus and the
cited unit exists. A reference to a unit that is missing, or that the
consolidation marks as repealed, is dangling. A reference whose act is not in
the corpus is unresolved, which is a coverage gap rather than a dangling
citation. Bare ``§`` / ``ust.`` / ``pkt`` / ``lit.`` are read relative to the
unit that contains them.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

from pllex.catalog import IN_FORCE_STATUSES, is_amendment, load_catalog
from pllex.paths import CORPUS, DATA, GRAPH

MONTHS = {
    "stycznia": 1,
    "lutego": 2,
    "marca": 3,
    "kwietnia": 4,
    "maja": 5,
    "czerwca": 6,
    "lipca": 7,
    "sierpnia": 8,
    "września": 9,
    "wrzesnia": 9,
    "października": 10,
    "pazdziernika": 10,
    "listopada": 11,
    "grudnia": 12,
}

# Longer phrases first so "kodeks karny wykonawczy" wins over "kodeks karny".
CODE_PHRASES: list[tuple[str, tuple[str, ...]]] = [
    ("kodeks postępowania cywilnego", ("kodeksu postępowania cywilnego", "kodeksie postępowania cywilnego", "k.p.c.")),
    ("kodeks postępowania karnego", ("kodeksu postępowania karnego", "kodeksie postępowania karnego", "k.p.k.")),
    ("kodeks postępowania administracyjnego", ("kodeksu postępowania administracyjnego", "k.p.a.")),
    ("kodeks karny wykonawczy", ("kodeksu karnego wykonawczego", "k.k.w.")),
    ("kodeks spółek handlowych", ("kodeksu spółek handlowych", "k.s.h.")),
    ("kodeks rodzinny i opiekuńczy", ("kodeksu rodzinnego i opiekuńczego", "k.r.o.")),
    ("kodeks wykroczeń", ("kodeksu wykroczeń", "k.w.")),
    ("kodeks cywilny", ("kodeksu cywilnego", "kodeksie cywilnym", "kodeksem cywilnym", "k.c.")),
    ("kodeks karny", ("kodeksu karnego", "kodeksie karnym", "k.k.")),
    ("kodeks pracy", ("kodeksu pracy", "kodeksie pracy", "k.p.")),
    ("konstytucja rzeczypospolitej", ("konstytucji rzeczypospolitej", "konstytucji", "konstytucję")),
]

STOP = {
    "z", "dnia", "r", "o", "w", "i", "oraz", "ustawa", "ustawy", "ustawie",
    "rozporządzenie", "rozporządzenia", "art", "nr", "poz", "dz", "u",
}

ART_RE = re.compile(
    r"art\.?\s*(\d+)\s*(?:\[\s*([0-9]+[a-z]*)\s*\]|\^\s*([0-9]+[a-z]*))?"
    r"(?P<tail>(?:\s*(?:,|i|oraz|oraz\s+w|albo)\s*(?:§|ust\.?|pkt|lit\.?)\s*\d+[a-z]*"
    r"(?:\s*(?:\[\s*[0-9]+[a-z]*\s*\]|\^\s*[0-9]+[a-z]*))?)*"
    r"(?:\s*(?:§|ust\.?|pkt|lit\.?)\s*\d+[a-z]*(?:\s*(?:\[\s*[0-9]+[a-z]*\s*\]|\^\s*[0-9]+[a-z]*))?)*"
    r"(?:\s*[–\-]\s*(?:§\s*)?\d+[a-z]*)?)",
    re.I,
)
BARE_PAR_RE = re.compile(
    r"§\s*(\d+)\s*(?:\[\s*([0-9]+[a-z]*)\s*\]|\^\s*([0-9]+[a-z]*))?"
    r"(?:\s*[–\-]\s*(\d+)\s*(?:\[\s*([0-9]+[a-z]*)\s*\]|\^\s*([0-9]+[a-z]*))?)?",
)
BARE_UST_RE = re.compile(r"\bust\.?\s*(\d+[a-z]?)(?:\s*[–\-]\s*(\d+[a-z]?))?", re.I)
BARE_PKT_RE = re.compile(r"\bpkt\s*(\d+[a-z]?)(?:\s*(?:,|i|oraz)\s*(\d+[a-z]?))?", re.I)
BARE_LIT_RE = re.compile(r"\blit\.?\s*([a-z])\b", re.I)
DATE_ACT_RE = re.compile(
    r"\b(ustawy|ustawie|rozporządzenia|rozporządzeniu|konstytucji)\s+z\s+dnia\s+"
    r"(\d{1,2})\s+([A-Za-zĄĆĘŁŃÓŚŹŻąćęłńóśźż]+)\s+(\d{4})\s*r\.?",
    re.I,
)
RANGE_ART_RE = re.compile(
    r"art\.?\s*(\d+)\s*(?:\[\s*([0-9]+[a-z]*)\s*\])?\s*[–\-]\s*(?:art\.?\s*)?(\d+)\s*(?:\[\s*([0-9]+[a-z]*)\s*\])?",
    re.I,
)
EU_RE = re.compile(
    r"\b(dyrektyw|rozporządzeni\w*\s+(?:WE|UE|Rady|Parlamentu|Komisji)|traktatu|konwencji\s+nr)\b",
    re.I,
)

NUM_TAIL_PAR = re.compile(
    r"(?:§)\s*(\d+)\s*(?:\[\s*([0-9]+[a-z]*)\s*\]|\^\s*([0-9]+[a-z]*))?",
    re.I,
)
NUM_TAIL_UST = re.compile(r"ust\.?\s*(\d+[a-z]?)", re.I)
NUM_TAIL_PKT = re.compile(r"pkt\s*(\d+[a-z]?)", re.I)
NUM_TAIL_LIT = re.compile(r"lit\.?\s*([a-z])\b", re.I)


def norm_num(base: str, superscript: str | None) -> str:
    return f"{base}^{superscript}" if superscript else str(base)


def fold(text: str) -> str:
    text = text.casefold().replace("ł", "l")
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def tokens(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", fold(text))
    return [word for word in words if word not in STOP and len(word) > 1]


def _overlaps(span: tuple[int, int], spans: list[tuple[int, int]]) -> bool:
    start, end = span
    return any(not (end <= left or start >= right) for left, right in spans)


class CorpusIndex:
    def __init__(self, acts: dict[str, list[dict]], catalog: list[dict] | None = None):
        self.acts = acts
        # (eli, art, par, ust, pkt, lit) -> unit. None means "not this specific".
        self.by_slot: dict[tuple, dict] = {}
        self.article: dict[tuple[str, str], dict] = {}
        self.repealed: set[tuple] = set()
        for eli, units in acts.items():
            for unit in units:
                slot = _slot(eli, unit)
                if slot is None:
                    continue
                self.by_slot[slot] = unit
                if unit["kind"] == "art":
                    self.article[(eli, unit["n"])] = unit
                if unit.get("repealed"):
                    self.repealed.add(slot)
        self.alias_to_eli: list[tuple[str, str]] = []
        self.surfaces: list[tuple[str, str]] = []
        self.by_date: dict[str, list[dict]] = defaultdict(list)
        self._build_aliases(catalog or [])

    def _build_aliases(self, catalog: list[dict]) -> None:
        in_force = [row for row in catalog if row.get("status") in IN_FORCE_STATUSES and not is_amendment(row.get("title") or "")]
        # Prefer an act we actually parsed when several titles match.
        parsed = set(self.acts)
        for phrase, aliases in CODE_PHRASES:
            folded = fold(phrase)
            matches = []
            for row in in_force:
                title = fold(row.get("title") or "")
                eli = row.get("ELI") or ""
                if re.search(rf"(?<![a-z]){re.escape(folded)}(?![a-z])", title):
                    matches.append((0 if eli in parsed else 1, -len(folded), eli, row))
            if not matches:
                continue
            # Longest contained phrase already selected by iteration order; if a
            # title matches a longer phrase too, the later shorter phrase must not steal it.
            matches = [item for item in matches if _best_phrase(item[3].get("title") or "") == phrase]
            if not matches:
                continue
            matches.sort()
            eli = matches[0][2]
            for alias in (phrase, *aliases):
                self.alias_to_eli.append((fold(alias), eli))
                self.surfaces.append((alias, eli))
        self.alias_to_eli.sort(key=lambda item: len(item[0]), reverse=True)
        self.surfaces.sort(key=lambda item: len(item[0]), reverse=True)
        for row in catalog:
            date = (row.get("announcementDate") or "")[:10]
            if date:
                self.by_date[date].append(row)

    def resolve_act_phrase(self, window: str) -> tuple[str | None, str]:
        folded = fold(window)
        if EU_RE.search(window):
            return None, "external_instrument"
        for alias, eli in self.alias_to_eli:
            if re.search(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", folded):
                return eli, "alias"
        match = DATE_ACT_RE.search(window)
        if not match:
            return None, "no_act_designator"
        day = int(match.group(2))
        month_name = fold(match.group(3))
        month = MONTHS.get(month_name)
        year = int(match.group(4))
        if not month:
            return None, "bad_date"
        date = f"{year:04d}-{month:02d}-{day:02d}"
        candidates = self.by_date.get(date) or []
        kind = match.group(1).casefold()
        if kind.startswith("ustaw"):
            candidates = [row for row in candidates if row.get("type") == "Ustawa"]
        elif kind.startswith("rozpor"):
            candidates = [row for row in candidates if row.get("type") == "Rozporządzenie"]
        if not candidates:
            return None, "act_not_in_catalog"
        if len(candidates) == 1:
            return candidates[0].get("ELI"), "date"
        fragment = window[match.end(): match.end() + 180]
        scored = []
        frag_tokens = tokens(fragment)[:12]
        for row in candidates:
            title_tokens = set(tokens(row.get("title") or ""))
            if not frag_tokens:
                score = 0.0
            else:
                score = sum(1 for token in frag_tokens if token in title_tokens) / len(frag_tokens)
            scored.append((score, row.get("ELI")))
        scored.sort(reverse=True)
        if scored[0][0] >= 0.34 and (len(scored) == 1 or scored[0][0] - scored[1][0] >= 0.15):
            return scored[0][1], "date_title"
        return None, "ambiguous_act"


def _best_phrase(title: str) -> str | None:
    folded = fold(title)
    best = None
    for phrase, _aliases in CODE_PHRASES:
        needle = fold(phrase)
        if re.search(rf"(?<![a-z]){re.escape(needle)}(?![a-z])", folded):
            if best is None or len(needle) > len(fold(best)):
                best = phrase
    return best


def _slot(eli: str, unit: dict) -> tuple | None:
    if unit["kind"] not in {"art", "par", "ust", "pkt", "lit", "tir"}:
        return None
    art = par = ust = pkt = lit = None
    # Reconstruct from the id path, which is authoritative.
    path = unit["id"].split("/", 3)[-1] if unit["id"].startswith("pl:") else ""
    # id is pl:DU/1974/141/art/22/par/1^1/pkt/1
    body = unit["id"][len("pl:") + len(eli) + 1 :] if unit["id"].startswith(f"pl:{eli}/") else ""
    parts = body.split("/")
    values = {}
    for index in range(0, len(parts) - 1, 2):
        values[parts[index]] = parts[index + 1]
    if "art" not in values and unit["kind"] != "art":
        return None
    return (
        eli,
        values.get("art") or (unit["n"] if unit["kind"] == "art" else None),
        values.get("par"),
        values.get("ust"),
        values.get("pkt"),
        values.get("lit"),
    )


def _context_slot(unit: dict) -> dict[str, str | None]:
    eli = unit["eli"]
    body = unit["id"][len(f"pl:{eli}/") :]
    parts = body.split("/")
    values: dict[str, str | None] = {"art": None, "par": None, "ust": None, "pkt": None, "lit": None}
    for index in range(0, len(parts) - 1, 2):
        if parts[index] in values:
            values[parts[index]] = parts[index + 1]
    return values


def extract_unit_refs(unit: dict, index: CorpusIndex) -> list[dict]:
    text = unit.get("text") or ""
    if not text or unit.get("kind") in {"preamble"} and len(text) < 40:
        pass
    refs: list[dict] = []
    consumed: list[tuple[int, int]] = []
    context = _context_slot(unit)

    for match in ART_RE.finditer(text):
        raw = match.group(0)
        window = text[match.end(): match.end() + 320]
        # The designator belongs to this citation, not to the next "art." in the sentence.
        next_art = re.search(r"\bart\.", window, re.I)
        if next_art:
            window = window[: next_art.start()]
        back = text[max(0, match.start() - 180): match.start()]
        designator_window = window if _has_designator(window) or EU_RE.search(window) else (window + " " + back)
        eli, how = index.resolve_act_phrase(designator_window)
        if how == "no_act_designator":
            eli = unit["eli"]
            how = "intra"
        base = norm_num(match.group(1), match.group(2) or match.group(3))
        targets = _expand_articles(text, match, base)
        tail = match.group("tail") or ""
        qualifiers = _qualifiers(tail)
        for article in targets:
            refs.append(_finish(unit, raw, eli, how, article, qualifiers, index))
        consumed.append(match.span())
        if how not in {"intra", "relative", "no_act_designator"}:
            for surface, _surface_eli in index.surfaces:
                found = re.search(re.escape(surface), window, re.I)
                if found:
                    consumed.append((match.end() + found.start(), match.end() + found.end()))
                    break

    for match in BARE_PAR_RE.finditer(text):
        if _overlaps(match.span(), consumed):
            continue
        if context["art"] is None:
            continue
        start = norm_num(match.group(1), match.group(2) or match.group(3))
        end = norm_num(match.group(4), match.group(5) or match.group(6)) if match.group(4) else None
        numbers = _expand_plain(start, end)
        for number in numbers:
            qualifiers = {"par": number, "ust": None, "pkt": None, "lit": None}
            refs.append(_finish(unit, match.group(0), unit["eli"], "relative", context["art"], qualifiers, index))
        consumed.append(match.span())

    for regex, key in ((BARE_UST_RE, "ust"), (BARE_PKT_RE, "pkt"), (BARE_LIT_RE, "lit")):
        for match in regex.finditer(text):
            if _overlaps(match.span(), consumed):
                continue
            if context["art"] is None:
                continue
            qualifiers = {"par": context["par"], "ust": context["ust"], "pkt": context["pkt"], "lit": context["lit"]}
            if key == "ust":
                qualifiers["par"] = None
            if key in {"pkt", "lit"} and qualifiers["par"] is None and qualifiers["ust"] is None:
                pass
            qualifiers[key] = match.group(1)
            if key == "pkt":
                qualifiers["lit"] = None
            if key == "lit":
                pass
            refs.append(_finish(unit, match.group(0), unit["eli"], "relative", context["art"], qualifiers, index))
            consumed.append(match.span())

    for surface, surface_eli in index.surfaces:
        pattern = re.compile(
            rf"(?<![A-Za-zĄĆĘŁŃÓŚŹŻąćęłńóśźż0-9]){re.escape(surface)}(?![A-Za-zĄĆĘŁŃÓŚŹŻąćęłńóśźż0-9])",
            re.I,
        )
        for found in pattern.finditer(text):
            if _overlaps(found.span(), consumed):
                continue
            refs.append(_finish(unit, found.group(0), surface_eli, "act_mention", None, _empty_qualifiers(), index))
            consumed.append(found.span())
    return refs


def _has_designator(window: str) -> bool:
    if DATE_ACT_RE.search(window):
        return True
    folded = fold(window)
    for phrase, aliases in CODE_PHRASES:
        for alias in (phrase, *aliases):
            if re.search(rf"(?<![a-z0-9]){re.escape(fold(alias))}(?![a-z0-9])", folded):
                return True
    return False


def _empty_qualifiers() -> dict:
    return {"par": None, "ust": None, "pkt": None, "lit": None}


def _qualifiers(tail: str) -> dict:
    qualifiers = _empty_qualifiers()
    match = NUM_TAIL_PAR.search(tail)
    if match:
        qualifiers["par"] = norm_num(match.group(1), match.group(2) or match.group(3))
    match = NUM_TAIL_UST.search(tail)
    if match:
        qualifiers["ust"] = match.group(1)
    match = NUM_TAIL_PKT.search(tail)
    if match:
        qualifiers["pkt"] = match.group(1)
    match = NUM_TAIL_LIT.search(tail)
    if match:
        qualifiers["lit"] = match.group(1)
    return qualifiers


def _expand_plain(start: str, end: str | None) -> list[str]:
    if not end or "^" in start or "^" in end:
        return [start]
    if start.isdigit() and end.isdigit() and 0 < int(end) - int(start) <= 15:
        return [str(number) for number in range(int(start), int(end) + 1)]
    return [start]


def _expand_articles(text: str, match: re.Match, first: str) -> list[str]:
    slice_ = text[match.start(): match.end() + 24]
    range_match = RANGE_ART_RE.match(slice_)
    if not range_match:
        return [first]
    left = norm_num(range_match.group(1), range_match.group(2))
    right = norm_num(range_match.group(3), range_match.group(4))
    if range_match.group(2) and range_match.group(4) and range_match.group(1) == range_match.group(3):
        if range_match.group(2).isdigit() and range_match.group(4).isdigit():
            lo, hi = int(range_match.group(2)), int(range_match.group(4))
            if 0 < hi - lo <= 15:
                return [norm_num(range_match.group(1), str(number)) for number in range(lo, hi + 1)]
    if left.isdigit() and right.isdigit() and 0 < int(right) - int(left) <= 15:
        return [str(number) for number in range(int(left), int(right) + 1)]
    return [first]


def _finish(unit, raw, eli, how, article, qualifiers, index: CorpusIndex) -> dict:
    record = {
        "source_id": unit["id"],
        "source_eli": unit["eli"],
        "raw": re.sub(r"\s+", " ", raw).strip(),
        "target_eli": eli,
        "how": how,
        "article": article,
        "par": qualifiers.get("par"),
        "ust": qualifiers.get("ust"),
        "pkt": qualifiers.get("pkt"),
        "lit": qualifiers.get("lit"),
        "target_id": None,
        "status": "unresolved",
        "reason": how,
    }
    if how == "external_instrument":
        record["status"] = "unresolved"
        record["reason"] = "external_instrument"
        return record
    if not eli:
        record["reason"] = how
        return record
    if eli not in index.acts:
        record["status"] = "unresolved"
        record["reason"] = "text_not_in_corpus" if how != "act_mention" else "text_not_in_corpus"
        if article is None and how == "act_mention":
            record["reason"] = "act_mention_not_in_corpus"
        return record
    if article is None:
        record["target_id"] = f"pl:{eli}"
        record["status"] = "resolved"
        record["reason"] = "act"
        return record
    target = _lookup(index, eli, article, qualifiers)
    if target is None:
        # A bare "§" or "pkt" is read against the article that contains it. Missing
        # there is usually a citation of some other article's subdivision, not
        # evidence the local article lacks that unit.
        if how == "relative":
            record["status"] = "unresolved"
            record["reason"] = "relative_not_in_this_unit"
            return record
        record["status"] = "dangling"
        record["reason"] = "missing_unit"
        return record
    record["target_id"] = target["id"]
    slot = _slot(eli, target)
    if target.get("repealed") or (slot in index.repealed):
        record["status"] = "dangling"
        record["reason"] = "repealed_unit"
        return record
    record["status"] = "resolved"
    record["reason"] = how
    return record


def _lookup(index: CorpusIndex, eli: str, article: str, qualifiers: dict) -> dict | None:
    """Find the most specific unit that exists, and None if a requested child is missing."""
    if (eli, article) not in index.article and (eli, article, None, None, None, None) not in index.by_slot:
        # article itself may only exist as a parent key
        if not any(key[0] == eli and key[1] == article for key in index.by_slot):
            return None
    wanted = (
        eli,
        article,
        qualifiers.get("par"),
        qualifiers.get("ust"),
        qualifiers.get("pkt"),
        qualifiers.get("lit"),
    )
    if wanted in index.by_slot:
        return index.by_slot[wanted]
    # Citation of the whole article.
    if qualifiers.get("par") is None and qualifiers.get("ust") is None and qualifiers.get("pkt") is None and qualifiers.get("lit") is None:
        return index.article.get((eli, article)) or index.by_slot.get((eli, article, None, None, None, None))
    # § requested but the consolidation uses ustępy with the same number, or the reverse.
    if qualifiers.get("par") and not qualifiers.get("ust"):
        swapped = (eli, article, None, qualifiers["par"], qualifiers.get("pkt"), qualifiers.get("lit"))
        if swapped in index.by_slot:
            return index.by_slot[swapped]
    if qualifiers.get("ust") and not qualifiers.get("par"):
        swapped = (eli, article, qualifiers["ust"], None, qualifiers.get("pkt"), qualifiers.get("lit"))
        if swapped in index.by_slot:
            return index.by_slot[swapped]
    # pkt directly under the article, with no paragraph in the id.
    if qualifiers.get("pkt") and wanted not in index.by_slot:
        loose = (eli, article, qualifiers.get("par"), qualifiers.get("ust"), qualifiers.get("pkt"), None)
        if qualifiers.get("lit") and loose in index.by_slot:
            return None
        direct = (eli, article, None, None, qualifiers.get("pkt"), qualifiers.get("lit"))
        if direct in index.by_slot:
            return index.by_slot[direct]
    return None


def load_act_catalog() -> list[dict]:
    """Lexifina act index if the importer has run, otherwise the Sejm year catalog."""
    path = DATA / "lexifina-acts.jsonl"
    if path.exists():
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    try:
        return load_catalog("DU")
    except FileNotFoundError:
        return []


def load_corpus() -> dict[str, list[dict]]:
    acts: dict[str, list[dict]] = {}
    if not CORPUS.exists():
        return acts
    for path in sorted(CORPUS.glob("*.jsonl")):
        units = []
        eli = None
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            unit = json.loads(line)
            eli = unit.get("eli") or eli
            units.append(unit)
        if eli:
            acts[eli] = units
    return acts


def build_graph() -> dict:
    acts = load_corpus()
    catalog = load_act_catalog()
    index = CorpusIndex(acts, catalog)
    GRAPH.mkdir(parents=True, exist_ok=True)
    out_path = GRAPH / "references.jsonl"
    counts = Counter()
    reasons = Counter()
    patterns = Counter()
    dangling = []
    total_units = Counter()
    with out_path.open("w", encoding="utf-8") as handle:
        for eli, units in acts.items():
            for unit in units:
                total_units[unit["kind"]] += 1
                if not unit.get("text"):
                    continue
                for ref in extract_unit_refs(unit, index):
                    counts[ref["status"]] += 1
                    reasons[ref["reason"]] += 1
                    if ref["status"] != "resolved":
                        patterns[_pattern(ref)] += 1
                    if ref["status"] == "dangling" and len(dangling) < 40:
                        dangling.append(ref)
                    handle.write(json.dumps(ref, ensure_ascii=False, separators=(",", ":")) + "\n")
    total = sum(counts.values())
    summary = {
        "acts_parsed": len(acts),
        "units": dict(total_units),
        "units_total": sum(total_units.values()),
        "references": total,
        "by_status": dict(counts),
        "resolved_share": (counts["resolved"] / total) if total else None,
        "reasons": dict(reasons.most_common()),
        "top_unresolved_patterns": [
            {"pattern": pattern, "count": count}
            for pattern, count in patterns.most_common(25)
            if not pattern.startswith("resolved")
        ],
        "dangling_examples": dangling[:25],
        "dangling_note": (
            "Dangling means the cited act is in the parsed corpus and the cited unit "
            "is missing or marked repealed. Some of these are parser errors."
        ),
    }
    (GRAPH / "stats.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


def _pattern(ref: dict) -> str:
    if ref["reason"] in {"text_not_in_corpus", "act_mention_not_in_corpus", "act_not_in_catalog"}:
        raw = fold(ref["raw"])
        raw = re.sub(r"\d+", "N", raw)
        raw = re.sub(r"\s+", " ", raw)[:90]
        return f"{ref['reason']}: {raw}"
    return ref["reason"] or ref["status"]
