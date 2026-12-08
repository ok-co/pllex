"""Import a checkout of https://github.com/lexifina/poland-law.

Lexifina keeps one Markdown file per article (``art-018-3a.md``) or, for
regulations, per paragraph (``par-001.md``). Headings above the article are
the division and chapter the article sits in. Superscripts are Unicode
(``18³ᵃ``, ``§ 1¹``). The tooling and history of that repository are CC0;
the words are the official text.

This module does not reimplement Lexifina's vulnerability detectors
(lapsed time limits, repeal gaps, same-day conflicts, and the rest in
``vulnerabilities/`` and in global-law). It only turns the article files
into the unit records the reference graph and the Lean pilot already use.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from pllex.parse_pdf import lines_to_units
from pllex.paths import CORPUS, DATA, SAMPLE

SKIP_DIRS = {
    ".git",
    "data",
    "tools",
    "vulnerabilities",
    "visualisations",
    "monitoring",
    "img",
}

_SUP = {
    "⁰": "0", "¹": "1", "²": "2", "³": "3", "⁴": "4",
    "⁵": "5", "⁶": "6", "⁷": "7", "⁸": "8", "⁹": "9",
    "ᵃ": "a", "ᵇ": "b", "ᶜ": "c", "ᵈ": "d", "ᵉ": "e", "ᶠ": "f",
    "ᵍ": "g", "ʰ": "h", "ⁱ": "i", "ʲ": "j", "ᵏ": "k", "ˡ": "l",
    "ᵐ": "m", "ⁿ": "n", "ᵒ": "o", "ᵖ": "p", "ʳ": "r", "ˢ": "s",
    "ᵗ": "t", "ᵘ": "u", "ᵛ": "v", "ʷ": "w", "ˣ": "x", "ʸ": "y", "ᶻ": "z",
}
_SUP_CHARS = "".join(_SUP)
_SUP_RE = re.compile(rf"(?<=\d)([{re.escape(_SUP_CHARS)}]+)")

_MONTHS = {
    "stycznia": 1, "lutego": 2, "marca": 3, "kwietnia": 4, "maja": 5,
    "czerwca": 6, "lipca": 7, "sierpnia": 8, "września": 9, "wrzesnia": 9,
    "października": 10, "pazdziernika": 10, "listopada": 11, "grudnia": 12,
}


def decode_superscripts(text: str) -> str:
    """Turn ``18³ᵃ`` and ``§ 1¹`` into the ``18[3a]`` form the unit parser expects."""
    return _SUP_RE.sub(lambda match: "[" + "".join(_SUP[ch] for ch in match.group(0)) + "]", text)


def markdown_to_lines(text: str) -> list[str]:
    lines = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("<!--"):
            continue
        line = re.sub(r"^#{1,6}\s+", "", line)
        line = re.sub(r"^[-*]\s+", "", line)
        line = decode_superscripts(line)
        if line:
            lines.append(line)
    return lines


def _file_sort(name: str) -> tuple:
    match = re.match(r"(art|par|preambula)-(\d+)(?:-([0-9a-z]+))?", name)
    if not match:
        return (9, 0, name)
    kind_order = {"preambula": 0, "art": 1, "par": 1}[match.group(1)]
    return (kind_order, int(match.group(2)), match.group(3) or "")


def read_act_meta(readme: str, folder: str) -> dict:
    title = ""
    for line in readme.splitlines():
        if line.startswith("# "):
            title = line[2:].strip()
            break
    official = None
    found = re.search(r"acts/(DU/\d+/\d+)", readme)
    if found:
        official = found.group(1)
    announced = None
    dated = re.search(r"z dnia (\d{1,2})\s+(\w+)\s+(\d{4})", title, re.I)
    if dated:
        month = _MONTHS.get(dated.group(2).casefold())
        if month:
            announced = f"{int(dated.group(3)):04d}-{month:02d}-{int(dated.group(1)):02d}"
    unified = None
    as_of = None
    stamp = re.search(
        r"Tekst jednolity:\s*(.+?)\s*\((\d{4}-\d{2}-\d{2})\),\s*stan na\s*(\d{4}-\d{2}-\d{2})",
        readme,
    )
    if stamp:
        unified = stamp.group(1).strip()
        as_of = stamp.group(3)
    return {
        "id": folder,
        "ELI": folder,
        "official_eli": official,
        "title": title,
        "status": "obowiązujący",
        "announcementDate": announced,
        "unified_text": unified,
        "text_as_of": as_of,
        "type": folder.split("/", 1)[0],
    }


def parse_act(directory: Path, folder: str) -> list[dict]:
    names = [
        name
        for name in os.listdir(directory)
        if name.startswith(("art-", "par-", "preambula")) and name.endswith(".md")
    ]
    names.sort(key=_file_sort)
    lines: list[str] = []
    for name in names:
        lines.extend(markdown_to_lines((directory / name).read_text(encoding="utf-8")))
    units = lines_to_units(lines, folder)
    division = ""
    chapter = ""
    for unit in units:
        if unit["kind"] == "dzial":
            division = f"{unit.get('heading', '')} {unit.get('title', '')}".strip()
            chapter = ""
        elif unit["kind"] == "rozdzial":
            chapter = f"{unit.get('heading', '')} {unit.get('title', '')}".strip()
        elif unit["kind"] == "art":
            unit["division"] = division
            unit["chapter"] = chapter
    return units


def iter_acts(root: Path):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [name for name in dirnames if name not in SKIP_DIRS and not name.startswith(".")]
        if not any(name.startswith(("art-", "par-")) and name.endswith(".md") for name in filenames):
            continue
        folder = os.path.relpath(dirpath, root)
        if folder.count(os.sep) != 2:
            continue
        yield folder, Path(dirpath)


def import_corpus(root: Path, only: str | None = None) -> dict:
    """Write one JSONL of units per act and ``data/lexifina-acts.jsonl``."""
    root = root.resolve()
    if not (root / "data" / "paths.json").exists() and not (root / "ustawa").exists():
        raise SystemExit(f"{root} does not look like a poland-law checkout")
    CORPUS.mkdir(parents=True, exist_ok=True)
    acts = []
    unit_counts = {"acts": 0, "units": 0, "articles": 0, "paragraphs": 0}
    for folder, directory in iter_acts(root):
        if only and not folder.startswith(only):
            continue
        readme_path = directory / "README.md"
        readme = readme_path.read_text(encoding="utf-8") if readme_path.exists() else ""
        meta = read_act_meta(readme, folder)
        units = parse_act(directory, folder)
        out = CORPUS / f"{folder.replace('/', '_')}.jsonl"
        with out.open("w", encoding="utf-8") as handle:
            for unit in units:
                handle.write(json.dumps(unit, ensure_ascii=False, separators=(",", ":")) + "\n")
        meta["units"] = len(units)
        meta["articles"] = sum(1 for unit in units if unit["kind"] == "art")
        meta["paragraphs"] = sum(1 for unit in units if unit["kind"] == "par")
        acts.append(meta)
        unit_counts["acts"] += 1
        unit_counts["units"] += len(units)
        unit_counts["articles"] += meta["articles"]
        unit_counts["paragraphs"] += meta["paragraphs"]
        if unit_counts["acts"] % 250 == 0:
            print(f"imported {unit_counts['acts']} acts, {unit_counts['articles']} articles", flush=True)
    catalog_path = DATA / "lexifina-acts.jsonl"
    with catalog_path.open("w", encoding="utf-8") as handle:
        for meta in acts:
            handle.write(json.dumps(meta, ensure_ascii=False, separators=(",", ":")) + "\n")
    summary = {"root": str(root), "source": "https://github.com/lexifina/poland-law", "licence": "CC0 tooling and history; Polish normative texts are not copyrighted", **unit_counts}
    if any(meta["id"] == "ustawa/1974/141" for meta in acts):
        from pllex.versions import write_version

        summary["kodeks_pracy_version"] = write_version(root)
    (DATA / "import-summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_samples()
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
    return summary


def _write_samples() -> None:
    SAMPLE.mkdir(parents=True, exist_ok=True)
    picks = [
        ("ustawa_1974_141.jsonl", "kodeks-pracy-sample.jsonl"),
        ("konstytucja_1997_483.jsonl", "constitution-sample.jsonl"),
    ]
    for source_name, dest_name in picks:
        source = CORPUS / source_name
        if not source.exists():
            continue
        chosen = []
        for line in source.read_text(encoding="utf-8").splitlines():
            unit = json.loads(line)
            if unit["kind"] in {"art", "par", "ust", "pkt", "lit"} or len(chosen) < 2:
                chosen.append(line)
            if len(chosen) >= 16:
                break
        (SAMPLE / dest_name).write_text("\n".join(chosen) + "\n", encoding="utf-8")
