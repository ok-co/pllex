"""Parse Sejm ``text.html`` into the same records the PDF parser emits.

Each ``div.unit.unit_*`` opens a unit immediately, so children inherit its id
path. Direct text is the text that arrives while that unit is the innermost
frame; nested units keep their own text.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser

from pllex.parse_pdf import Builder, norm_num

CLASS_KIND = {
    "part": "czesc",
    "book": "ksiega",
    "titl": "tytul",
    "bran": "dzial",
    "chpt": "rozdzial",
    "schp": "oddzial",
    "arti": "art",
    "para": "par",
    "pass": "ust",
    "pint": "pkt",
    "lett": "lit",
    "tire": "tir",
    "tiret": "tir",
}

HEADING_SPLIT = re.compile(
    r"^(?P<label>Dział|Rozdział|Oddział|CZĘŚĆ|Część|KSIĘGA|Księga|TYTUŁ|Tytuł|DZIAŁ)\s+(?P<num>\S+)\s*(?P<title>.*)$"
)


def heading_parts(kind: str, heading: str) -> tuple[str, str, str]:
    """Return number, display heading, and title."""
    text = re.sub(r"\s+", " ", heading).strip()
    if kind == "art":
        match = re.search(r"(\d+)\s*(?:\[([0-9]+[a-z]*)\])?", text)
        number = norm_num(match.group(1), match.group(2)) if match else "1"
        return number, text or f"Art. {number}.", ""
    if kind in {"par", "ust"}:
        if re.match(r"(?i)ust", text):
            match = re.search(r"(\d+[a-z]?)", text)
            number = match.group(1) if match else "1"
            return number, text, ""
        match = re.search(r"(\d+)\s*(?:\[([0-9]+[a-z]*)\])?", text)
        number = norm_num(match.group(1), match.group(2)) if match else "1"
        return number, text or f"§ {number}.", ""
    if kind == "pkt":
        match = re.search(r"(\d+[a-z]?)", text)
        number = match.group(1) if match else "1"
        return number, text or f"{number})", ""
    if kind == "lit":
        match = re.search(r"([a-z])", text, re.I)
        number = match.group(1).lower() if match else "a"
        return number, text or f"{number})", ""
    if kind == "tir":
        return "1", text or "–", ""
    match = HEADING_SPLIT.match(text)
    if match:
        number = match.group("num").strip(".")
        title = match.group("title").strip(" -")
        return number, f"{match.group('label')} {number}", title
    tokens = text.split()
    number = tokens[-1].strip(".") if tokens else "1"
    return number, text, ""


class ActHTMLParser(HTMLParser):
    def __init__(self, eli: str):
        super().__init__(convert_charrefs=True)
        self.builder = Builder(eli)
        self.depth = 0
        self.skip = 0
        self.frames: list[dict] = []

    def handle_starttag(self, tag, attrs):
        attr = {key.lower(): (value or "") for key, value in attrs}
        if tag in {"script", "style"}:
            self.skip += 1
        if tag != "div":
            if self.frames and tag in {"h2", "h3", "h4"}:
                self.frames[-1]["in_heading"] = True
            return
        self.depth += 1
        classes = attr.get("class", "").split()
        token = ""
        for item in classes:
            if item.startswith("unit_") and item != "unit_inner":
                token = item.split("_", 1)[1]
                break
        kind = CLASS_KIND.get(token)
        if not kind or "unit" not in classes:
            return
        frame = {
            "kind": kind,
            "depth": self.depth,
            "in_heading": False,
            "heading": "",
            "unit": None,
            "opened": False,
            "source_id": attr.get("id", ""),
        }
        self.frames.append(frame)

    def handle_endtag(self, tag):
        if tag in {"script", "style"} and self.skip:
            self.skip -= 1
        if self.frames and tag in {"h2", "h3", "h4"}:
            self.frames[-1]["in_heading"] = False
            self._open_if_ready(self.frames[-1])
        if tag == "div" and self.depth:
            closing = [frame for frame in self.frames if frame["depth"] == self.depth]
            if closing:
                self.frames.pop()
            self.depth -= 1

    def handle_data(self, data):
        if self.skip or not data or not data.strip() or not self.frames:
            return
        frame = self.frames[-1]
        if frame["in_heading"]:
            frame["heading"] += data
            return
        self._open_if_ready(frame)
        if frame["unit"] is not None and not frame["unit"].get("title"):
            # Structural units may carry the title as the first short text.
            text = re.sub(r"\s+", " ", data).strip()
            if frame["kind"] in {"czesc", "ksiega", "tytul", "dzial", "rozdzial", "oddzial"} and len(text) < 180:
                if not frame["unit"]["title"]:
                    frame["unit"]["title"] = text
                    return
            frame["unit"]["text"] = (frame["unit"]["text"] + " " + text).strip()

    def _open_if_ready(self, frame: dict) -> None:
        if frame["opened"]:
            return
        if frame["in_heading"]:
            return
        heading = re.sub(r"\s+", " ", frame["heading"]).strip()
        if frame["kind"] == "czesc" and "treść ustawy" in heading.casefold():
            frame["opened"] = True
            frame["unit"] = None
            return
        kind = frame["kind"]
        if kind == "par" and re.match(r"(?i)^ust", heading):
            kind = "ust"
            frame["kind"] = kind
        number, display, title = heading_parts(kind, heading)
        unit = self.builder.add(kind, number, display or heading, "")
        unit["title"] = title
        unit["source_id"] = frame["source_id"]
        frame["unit"] = unit
        frame["opened"] = True

    def close(self):
        super().close()
        for unit in self.builder.units:
            unit["text"] = re.sub(r"\s+", " ", unit["text"]).strip()
            if unit["text"].casefold().startswith("(uchyl"):
                unit["repealed"] = True


def parse_html(markup: str, eli: str) -> list[dict]:
    parser = ActHTMLParser(eli)
    parser.feed(markup)
    parser.close()
    return parser.builder.units
