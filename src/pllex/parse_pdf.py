"""Parse a Sejm consolidated PDF into a unit hierarchy.

``pdftotext -bbox-layout`` exposes each word's box. Body text in these
consolidations is about 13pt. Footnotes and the running header are smaller,
and article superscripts such as ``18[3a]`` are a separate short word sitting
on the same line. Footnotes are dropped. Superscripts are spliced back onto
the token they belong to, so ``Art. 18[3a]`` survives as one heading.
"""

from __future__ import annotations

import html
import re
import subprocess
from dataclasses import dataclass

WORD_RE = re.compile(
    r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">(.*?)</word>',
    re.S,
)
PAGE_RE = re.compile(r'<page\b([^>]*)>(.*?)</page>', re.S)
ATTR_RE = re.compile(r'(\w+)="([\d.]+)"')

# Body vs footnote was measured on the Kodeks pracy ujednolicony PDF:
# body ~13.3pt, footnotes ~11pt, superscripts ~8.9pt, the header ~10pt.
BODY_MIN_H = 12.0
SUPER_MAX_H = 10.2


@dataclass
class Word:
    x0: float
    y0: float
    x1: float
    y1: float
    text: str

    @property
    def height(self) -> float:
        return self.y1 - self.y0


def pdf_to_bbox_html(path: str) -> str:
    completed = subprocess.run(
        ["pdftotext", "-bbox-layout", "-enc", "UTF-8", path, "-"],
        check=True,
        capture_output=True,
    )
    return completed.stdout.decode("utf-8", "replace")


def html_to_pages(markup: str) -> list[tuple[float, list[Word]]]:
    pages: list[tuple[float, list[Word]]] = []
    for match in PAGE_RE.finditer(markup):
        attrs = dict(ATTR_RE.findall(match.group(1)))
        height = float(attrs.get("height", "842"))
        words: list[Word] = []
        for word in WORD_RE.finditer(match.group(2)):
            text = html.unescape(word.group(5))
            text = text.replace("\xa0", " ").strip()
            if not text:
                continue
            words.append(
                Word(
                    float(word.group(1)),
                    float(word.group(2)),
                    float(word.group(3)),
                    float(word.group(4)),
                    text,
                )
            )
        pages.append((height, words))
    return pages


def _looks_like_superscript(text: str) -> bool:
    return text.startswith("[") or re.fullmatch(r"\d{1,2}[a-z]?", text) is not None


def _join_with_ends(tokens: list[tuple[float, float, str]]) -> str:
    if not tokens:
        return ""
    out = tokens[0][2]
    prev_x1 = tokens[0][1]
    for x0, x1, text in tokens[1:]:
        gap = x0 - prev_x1
        if text.startswith("[") or text[:1] in ".,;:)]":
            out += text
        elif out.endswith("(") or out.endswith("["):
            out += text
        elif gap < 1.8:
            out += text
        else:
            out += " " + text
        prev_x1 = x1
    return re.sub(r"\s+", " ", out).strip()


def words_to_lines(words: list[Word], page_height: float = 842.0) -> list[str]:
    body = [word for word in words if word.height >= BODY_MIN_H and 58 <= word.y0 <= page_height - 28]
    supers = [word for word in words if word.height <= SUPER_MAX_H and word.y0 >= 58]
    body.sort(key=lambda word: (word.y0, word.x0))
    lines: list[list[Word]] = []
    for word in body:
        if lines and abs(word.y0 - lines[-1][0].y0) <= 3.2:
            lines[-1].append(word)
        else:
            lines.append([word])
    # Attach a superscript to the body line it sits on. Footnote markers such
    # as "1)" are not superscripts and stay out of the text.
    supers = [word for word in supers if _looks_like_superscript(word.text)]
    for sup in supers:
        best = None
        best_dy = 9.0
        for line in lines:
            dy = abs(sup.y0 - line[0].y0)
            if dy < best_dy and line[0].x0 - 5 <= sup.x0 <= line[-1].x1 + 30:
                best = line
                best_dy = dy
        if best is not None:
            best.append(sup)
    rendered = []
    for line in lines:
        line.sort(key=lambda word: word.x0)
        text = _join_with_ends([(word.x0, word.x1, word.text) for word in line])
        if not text or text.startswith("©") or re.fullmatch(r"s\.\s*\d+/\d+", text):
            continue
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            continue
        rendered.append(text)
    return rendered


def pdf_to_lines(path: str) -> list[str]:
    markup = pdf_to_bbox_html(path)
    lines: list[str] = []
    for height, page in html_to_pages(markup):
        lines.extend(words_to_lines(page, page_height=height))
    return lines


# --- hierarchy -----------------------------------------------------------

HEADING = {
    "czesc": re.compile(r"^(?:CZĘŚĆ|CZESC)\s+(\S+)\b\s*(.*)$", re.I),
    "ksiega": re.compile(r"^(?:KSIĘGA|KSIEGA)\s+(\S+)\b\s*(.*)$", re.I),
    "tytul": re.compile(r"^(?:TYTUŁ|TYTUL)\s+(\S+)\b\s*(.*)$", re.I),
    "dzial": re.compile(r"^(?:DZIAŁ|DZIAL)\s+(\S+)\b\s*(.*)$", re.I),
    "rozdzial": re.compile(r"^Rozdział\s+(\S+)\b\s*(.*)$"),
    "oddzial": re.compile(r"^Oddział\s+(\S+)\b\s*(.*)$"),
}
ART_RE = re.compile(
    r"^Art\.\s*(\d+)\s*(?:\[([0-9]+[a-z]*)\])?\.?\s*(.*)$"
)
PAR_RE = re.compile(r"^§\s*(\d+)\s*(?:\[([0-9]+[a-z]*)\])?\.?\s*(.*)$")
UST_RE = re.compile(r"^(\d+[a-z]?)\.\s+(\S.*)$")
PKT_RE = re.compile(r"^(\d+[a-z]?)\)\s*(.*)$")
LIT_RE = re.compile(r"^([a-z])\)\s*(.*)$")
TIR_RE = re.compile(r"^[–—-]\s+(\S.*)$")
REPEALED_RANGE = re.compile(
    r"art\.\s*(\d+)(?:\[([0-9]+[a-z]*)\])?\s*[–-]\s*(?:art\.\s*)?(\d+)(?:\[([0-9]+[a-z]*)\])?",
    re.I,
)

LEVELS = ["czesc", "ksiega", "tytul", "dzial", "rozdzial", "oddzial", "art", "ust", "par", "pkt", "lit", "tir"]
RESET_FROM = {
    "czesc": "czesc",
    "ksiega": "ksiega",
    "tytul": "tytul",
    "dzial": "dzial",
    "rozdzial": "rozdzial",
    "oddzial": "oddzial",
    "art": "art",
    "ust": "ust",
    "par": "par",
    "pkt": "pkt",
    "lit": "lit",
    "tir": "tir",
}


def norm_num(base: str, superscript: str | None) -> str:
    if superscript:
        return f"{base}^{superscript}"
    return base


def _repealed(text: str) -> bool:
    compact = re.sub(r"\s+", " ", text).strip().casefold()
    return compact in {"(uchylony)", "(uchylona)", "(uchylone)", "uchylony", "uchylona"} or compact.startswith("(uchyl")


class Builder:
    def __init__(self, eli: str):
        self.eli = eli
        self.units: list[dict] = []
        self.stack: dict[str, dict] = {}
        self.expect_title_for: dict | None = None
        self._seq = 0
        self._tir = 0
        self._ids: set[str] = set()

    def _id_for(self, kind: str, number: str) -> str:
        if kind == "preamble":
            base = f"pl:{self.eli}/preamble/{number}"
        else:
            parts = [f"pl:{self.eli}"]
            for level in LEVELS:
                if level == kind:
                    break
                node = self.stack.get(level)
                if node is not None:
                    parts.append(f"{_slug(level)}/{node['n']}")
            parts.append(f"{_slug(kind)}/{number}")
            base = "/".join(parts)
        candidate = base
        suffix = 2
        while candidate in self._ids:
            candidate = f"{base}~{suffix}"
            suffix += 1
        return candidate

    def _parent(self, kind: str) -> str | None:
        if kind not in LEVELS:
            return f"pl:{self.eli}"
        start = LEVELS.index(kind)
        for level in reversed(LEVELS[:start]):
            node = self.stack.get(level)
            if node is not None:
                return node["id"]
        return f"pl:{self.eli}"

    def _clear_from(self, kind: str) -> None:
        start = LEVELS.index(kind)
        for level in LEVELS[start:]:
            self.stack.pop(level, None)

    def add(self, kind: str, number: str, heading: str, text: str, repealed: bool = False) -> dict:
        if kind == "tir":
            self._tir += 1
            number = str(self._tir)
        else:
            self._tir = 0
        if kind in LEVELS:
            self._clear_from(kind)
        self._seq += 1
        unit = {
            "id": self._id_for(kind, number),
            "eli": self.eli,
            "kind": kind,
            "n": number,
            "parent": self._parent(kind),
            "heading": heading.strip(),
            "title": "",
            "text": _clean(text),
            "repealed": repealed or _repealed(text),
            "order": self._seq,
        }
        self.units.append(unit)
        self._ids.add(unit["id"])
        if kind in LEVELS:
            self.stack[kind] = unit
        if kind in {"czesc", "ksiega", "tytul", "dzial", "rozdzial", "oddzial"}:
            self.expect_title_for = unit
        else:
            self.expect_title_for = None
        return unit

    def append(self, text: str) -> None:
        text = _clean(text)
        if not text:
            return
        # Deepest open unit receives continuation lines.
        for level in reversed(LEVELS):
            node = self.stack.get(level)
            if node is not None:
                node["text"] = (node["text"] + " " + text).strip() if node["text"] else text
                if _repealed(node["text"]):
                    node["repealed"] = True
                return
        # Text before the first heading is a preamble.
        self.add("preamble", "1", "Preambuła", text)

    def note_repealed_range(self, text: str) -> None:
        match = REPEALED_RANGE.search(text)
        if not match:
            return
        base_a, sup_a, base_b, sup_b = match.group(1), match.group(2), match.group(3), match.group(4)
        if sup_a and sup_b and base_a == base_b and sup_a.isdigit() and sup_b.isdigit():
            numbers = [norm_num(base_a, str(i)) for i in range(int(sup_a), int(sup_b) + 1)]
        elif not sup_a and not sup_b and base_a.isdigit() and base_b.isdigit() and int(base_b) - int(base_a) <= 40:
            numbers = [str(i) for i in range(int(base_a), int(base_b) + 1)]
        else:
            numbers = [norm_num(base_a, sup_a)]
        saved = dict(self.stack)
        for number in numbers:
            if any(unit["kind"] == "art" and unit["n"] == number for unit in self.units):
                for unit in self.units:
                    if unit["kind"] == "art" and unit["n"] == number:
                        unit["repealed"] = True
                continue
            self.stack = dict(saved)
            # Keep the chapter that owned the note; drop article-level state.
            for level in ("art", "ust", "par", "pkt", "lit", "tir"):
                self.stack.pop(level, None)
            unit = self.add("art", number, f"Art. {number.replace('^', '[') if False else number}.", "(uchylony)", repealed=True)
            unit["heading"] = f"Art. {number.replace('^', '')}." if "^" not in number else _heading_art(number)
            unit["text"] = "(uchylony)"
            unit["repealed"] = True
        self.stack = saved


def _heading_art(number: str) -> str:
    if "^" in number:
        base, sup = number.split("^", 1)
        return f"Art. {base}[{sup}]."
    return f"Art. {number}."


def _slug(kind: str) -> str:
    return {
        "czesc": "czesc",
        "ksiega": "ksiega",
        "tytul": "tytul",
        "dzial": "dzial",
        "rozdzial": "rozdzial",
        "oddzial": "oddzial",
        "art": "art",
        "ust": "ust",
        "par": "par",
        "pkt": "pkt",
        "lit": "lit",
        "tir": "tir",
        "preamble": "preamble",
    }[kind]


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _split_inline(rest: str) -> list[tuple[str, str, str, str]]:
    """Pull a leading § or ustęp off an article line. Returns extra units and leftover text."""
    rest = rest.strip()
    extras: list[tuple[str, str, str, str]] = []
    match = PAR_RE.match(rest)
    if match:
        number = norm_num(match.group(1), match.group(2))
        extras.append(("par", number, f"§ {match.group(1)}" + (f"[{match.group(2)}]" if match.group(2) else "") + ".", match.group(3)))
        return extras
    match = UST_RE.match(rest)
    if match and not match.group(2)[:1].islower():
        extras.append(("ust", match.group(1), f"{match.group(1)}.", match.group(2)))
    return extras


def lines_to_units(lines: list[str], eli: str) -> list[dict]:
    builder = Builder(eli)
    for raw in lines:
        line = _clean(raw)
        if not line:
            continue
        if line.startswith("©") or re.fullmatch(r"s\.\s*\d+/\d+", line) or re.fullmatch(r"\d{4}-\d{2}-\d{2}", line):
            continue

        structural = _match_structural(line)
        if structural is not None and builder.expect_title_for is not None and not (
            False
        ):
            # A new heading means the previous heading had no separate title line.
            if structural[0] != "preamble":
                builder.expect_title_for = None
                structural = _match_structural(line)

        if structural is None and builder.expect_title_for is not None:
            if line.startswith("(zawieraj") or _repealed(line):
                node = builder.expect_title_for
                node["text"] = (node["text"] + " " + line).strip()
                node["repealed"] = True
                builder.note_repealed_range(line)
                builder.expect_title_for = None
                continue
            if len(line) <= 220 and not line.endswith((",", ";")):
                builder.expect_title_for["title"] = line
                builder.expect_title_for = None
                continue
            builder.expect_title_for = None

        if structural is None:
            builder.append(line)
            continue

        kind, number, heading, text = structural
        unit = builder.add(kind, number, heading, "")
        if kind in HEADING and text:
            unit["title"] = text
            unit["heading"] = heading[: heading.rfind(text)].strip() or heading
            text = ""
        if text:
            extras = _split_inline(text) if kind == "art" else []
            if extras:
                for extra_kind, extra_n, extra_heading, extra_text in extras:
                    builder.add(extra_kind, extra_n, extra_heading, extra_text)
            else:
                builder.append(text)
        if "(uchyl" in line.casefold() or (text and _repealed(text)):
            builder.stack[kind]["repealed"] = True
            builder.note_repealed_range(line + " " + (text or ""))
    for unit in builder.units:
        unit["text"] = _clean(unit["text"])
        if _repealed(unit["text"]):
            unit["repealed"] = True
    return builder.units


def _match_structural(line: str) -> tuple[str, str, str, str] | None:
    for kind, pattern in HEADING.items():
        match = pattern.match(line)
        if match:
            return kind, match.group(1).strip("."), line, (match.group(2) or "").strip()
    match = ART_RE.match(line)
    if match:
        number = norm_num(match.group(1), match.group(2))
        heading = _heading_art(number)
        return "art", number, heading, match.group(3)
    match = PAR_RE.match(line)
    if match:
        number = norm_num(match.group(1), match.group(2))
        shown = match.group(1) + (f"[{match.group(2)}]" if match.group(2) else "")
        return "par", number, f"§ {shown}.", match.group(3)
    match = PKT_RE.match(line)
    if match:
        return "pkt", match.group(1), f"{match.group(1)})", match.group(2)
    match = LIT_RE.match(line)
    if match:
        return "lit", match.group(1), f"{match.group(1)})", match.group(2)
    match = TIR_RE.match(line)
    if match:
        return "tir", "1", "–", match.group(1)
    match = UST_RE.match(line)
    if match and not match.group(2)[:1].islower():
        return "ust", match.group(1), f"{match.group(1)}.", match.group(2)
    return None


def parse_pdf(path: str, eli: str) -> list[dict]:
    return lines_to_units(pdf_to_lines(path), eli)
