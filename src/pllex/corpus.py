"""Turn downloaded acts into JSONL unit files and a small committed sample."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from pllex.parse_html import parse_html
from pllex.parse_pdf import parse_pdf
from pllex.paths import CORPUS, RAW, SAMPLE


def parse_manifest() -> dict:
    manifest = json.loads((RAW / "manifest.json").read_text(encoding="utf-8"))
    CORPUS.mkdir(parents=True, exist_ok=True)
    summary = {"acts": [], "errors": []}
    for act in manifest.get("acts") or []:
        eli = act["eli"]
        directory = RAW / eli.replace("/", "_")
        try:
            if act["source_kind"] == "html":
                markup = (directory / "source.html").read_text(encoding="utf-8", errors="replace")
                units = parse_html(markup, eli)
            else:
                units = parse_pdf(str(directory / "source.pdf"), eli)
        except Exception as exc:
            summary["errors"].append({"eli": eli, "error": str(exc)})
            print(f"parse failed {eli}: {exc}", flush=True)
            continue
        path = CORPUS / f"{eli.replace('/', '_')}.jsonl"
        with path.open("w", encoding="utf-8") as handle:
            for unit in units:
                handle.write(json.dumps(unit, ensure_ascii=False, separators=(",", ":")) + "\n")
        kinds = Counter(unit["kind"] for unit in units)
        record = {
            "eli": eli,
            "title": act.get("title"),
            "source_label": act.get("source_label"),
            "tekst_jednolity_eli": act.get("tekst_jednolity_eli"),
            "units": len(units),
            "kinds": dict(kinds),
            "repealed": sum(1 for unit in units if unit.get("repealed")),
        }
        summary["acts"].append(record)
        print(f"parsed {eli} units={len(units)} arts={kinds.get('art', 0)}", flush=True)
    (CORPUS / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    write_sample()
    return summary


def write_sample() -> None:
    """Commit a few units, not the corpus."""
    SAMPLE.mkdir(parents=True, exist_ok=True)
    picks = [
        ("DU_1997_483.jsonl", "constitution-sample.jsonl", 12),
        ("DU_1974_141.jsonl", "kodeks-pracy-sample.jsonl", 18),
    ]
    for source_name, dest_name, limit in picks:
        source = CORPUS / source_name
        if not source.exists():
            continue
        lines = source.read_text(encoding="utf-8").splitlines()
        # Prefer the first articles over the preamble noise.
        chosen = []
        for line in lines:
            unit = json.loads(line)
            if unit["kind"] in {"art", "ust", "par", "pkt", "lit"} or len(chosen) < 2:
                chosen.append(line)
            if len(chosen) >= limit:
                break
        (SAMPLE / dest_name).write_text("\n".join(chosen) + "\n", encoding="utf-8")
