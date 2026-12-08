"""Repository paths. The full corpus lives in data/ and is gitignored."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
CACHE = DATA / "cache"
RAW = DATA / "raw"
CORPUS = DATA / "corpus"
GRAPH = DATA / "graph"
FORMAL = DATA / "formalize"
SAMPLE = ROOT / "sample"
LEAN = ROOT / "lean"

API_ROOT = "https://api.sejm.gov.pl/eli"


def ensure_dirs() -> None:
    for path in (CACHE, RAW, CORPUS, GRAPH, FORMAL, SAMPLE):
        path.mkdir(parents=True, exist_ok=True)
