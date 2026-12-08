"""List Dziennik Ustaw acts and decide which are in force.

``/acts/search?inForce=1`` is the API's own filter, but the edge filter
rejects every ``/acts/search`` URL from this environment. The year index
``/acts/{publisher}/{year}`` is allowed, and each item carries ``status``.
Acts are treated as in force when that status is ``obowiązujący`` or
``akt posiada tekst jednolity``. ``akt objęty tekstem jednolitym`` is a
publication that has been absorbed into a later uniform text, so it is
counted separately and not treated as a current statute.
"""

from __future__ import annotations

import json
import time
from collections import Counter
from pathlib import Path

from pllex.client import EliClient
from pllex.paths import DATA

IN_FORCE_STATUSES = {
    "obowiązujący",
    "akt posiada tekst jednolity",
}

PUBLISHERS_DEFAULT = ("DU",)

# GET /eli/acts/DU on 8 December 2026. The same URL is often rejected by the
# edge filter, so the year walk below is the reproducible listing path.
DU_YEARS_OBSERVED = [
    1918, 1919, 1920, 1921, 1922, 1923, 1924, 1925, 1926, 1927, 1928, 1929,
    1930, 1931, 1932, 1933, 1934, 1935, 1936, 1937, 1938, 1939,
    1944, 1945, 1946, 1947, 1948, 1949, 1950, 1951, 1952, 1953, 1954, 1955,
    1956, 1957, 1958, 1959, 1960, 1961, 1962, 1963, 1964, 1965, 1966, 1967,
    1968, 1969, 1970, 1971, 1972, 1973, 1974, 1975, 1976, 1977, 1978, 1979,
    1980, 1981, 1982, 1983, 1984, 1985, 1986, 1987, 1988, 1989, 1990, 1991,
    1992, 1993, 1994, 1995, 1996, 1997, 1998, 1999, 2000, 2001, 2002, 2003,
    2004, 2005, 2006, 2007, 2008, 2009, 2010, 2011, 2012, 2013, 2014, 2015,
    2016, 2017, 2018, 2019, 2020, 2021, 2022, 2023, 2024, 2025, 2026,
]


def is_amendment(title: str) -> bool:
    text = title.casefold()
    return "o zmianie" in text or "zmieniając" in text


def is_code(title: str) -> bool:
    return "kodeks" in title.casefold()


def is_constitution(title: str) -> bool:
    text = title.casefold()
    return "konstytucja rzeczypospolitej" in text


def list_year(client: EliClient, publisher: str, year: int) -> list[dict]:
    payload = client.get_json(f"/acts/{publisher}/{year}")
    items = payload.get("items") or []
    total = payload.get("totalCount", payload.get("count", len(items)))
    if isinstance(total, int) and total > len(items):
        # The year endpoint has historically returned the whole year. If a
        # response is ever paged, record the gap instead of silently dropping it.
        for item in items:
            item["_list_truncated"] = True
            item["_totalCount"] = total
    return items


def publisher_years(client: EliClient, publisher: str) -> tuple[list[int], str]:
    """Year list from ``/acts/{publisher}``, or the observed DU list if that URL is rejected."""
    try:
        info = client.get_json(f"/acts/{publisher}")
        years = list(info.get("years") or [])
        if years:
            return years, "api"
    except Exception as exc:
        print(f"publisher index {publisher} failed ({exc}); using the year list observed on 2026-12-08", flush=True)
    if publisher == "DU":
        return list(DU_YEARS_OBSERVED), "observed-2026-12-08"
    raise RuntimeError(f"no year list for {publisher}")


def build_catalog(client: EliClient, publisher: str = "DU", years: list[int] | None = None) -> dict:
    """Download every year index and write ``data/catalog-{publisher}.jsonl``."""
    from pllex.client import EliError

    year_source = "argument"
    if years is None:
        years, year_source = publisher_years(client, publisher)
    rows: list[dict] = []
    failed_years: list[dict] = []
    consecutive_failures = 0
    for year in years:
        print(f"catalog {publisher}/{year}", flush=True)
        try:
            items = list_year(client, publisher, year)
            consecutive_failures = 0
        except (EliError, OSError, ValueError) as exc:
            consecutive_failures += 1
            failed_years.append({"year": year, "error": str(exc)[:240]})
            print(f"catalog {publisher}/{year} failed: {exc}", flush=True)
            # Repeated rejections mean the edge filter is throttling. Pause
            # before the next year instead of walking the rest of the list
            # into the same block.
            if consecutive_failures >= 3:
                rest = [y for y in years if y > year]
                for skipped in rest:
                    failed_years.append({"year": skipped, "error": "not attempted after repeated rejections"})
                print(
                    f"stopping the year walk at {year}: the edge filter rejected three indexes in a row. "
                    f"{len(rest)} later years were not requested.",
                    flush=True,
                )
                break
            continue
        for item in items:
            item = dict(item)
            item["publisher"] = item.get("publisher") or publisher
            item["year"] = item.get("year") or year
            rows.append(item)
    out = DATA / f"catalog-{publisher.lower()}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
    summary = summarise(rows, publisher)
    summary["year_source"] = year_source
    summary["years_requested"] = len(years)
    summary["years_failed"] = failed_years
    (DATA / f"catalog-{publisher.lower()}-summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
    return summary


def load_catalog(publisher: str = "DU") -> list[dict]:
    path = DATA / f"catalog-{publisher.lower()}.jsonl"
    rows = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def summarise(rows: list[dict], publisher: str) -> dict:
    status = Counter((row.get("status") or "") for row in rows)
    types = Counter((row.get("type") or "") for row in rows)
    in_force = [row for row in rows if row.get("status") in IN_FORCE_STATUSES]
    in_force_types = Counter((row.get("type") or "") for row in in_force)
    statutes = [row for row in in_force if row.get("type") == "Ustawa"]
    regulations = [row for row in in_force if row.get("type") == "Rozporządzenie"]
    base_statutes = [row for row in statutes if not is_amendment(row.get("title") or "")]
    codes = [row for row in base_statutes if is_code(row.get("title") or "")]
    constitutions = [row for row in base_statutes if is_constitution(row.get("title") or "")]
    return {
        "publisher": publisher,
        "acts": len(rows),
        "status": dict(status.most_common()),
        "types": dict(types.most_common(30)),
        "in_force_statuses": sorted(IN_FORCE_STATUSES),
        "in_force": len(in_force),
        "in_force_types": dict(in_force_types.most_common()),
        "in_force_statutes": len(statutes),
        "in_force_statutes_not_amendments": len(base_statutes),
        "in_force_amendments": len(statutes) - len(base_statutes),
        "in_force_codes": [
            {"eli": row.get("ELI"), "address": row.get("address"), "title": row.get("title"), "year": row.get("year"), "pos": row.get("pos")}
            for row in codes
        ],
        "in_force_constitutions": [
            {"eli": row.get("ELI"), "address": row.get("address"), "title": row.get("title"), "year": row.get("year"), "pos": row.get("pos")}
            for row in constitutions
        ],
        "in_force_regulations": len(regulations),
        "note": (
            "in_force is a status proxy. The API query inForce=1 is rejected by the "
            "edge filter, so obowiązujący and akt posiada tekst jednolity are counted "
            "and akt objęty tekstem jednolitym is not."
        ),
    }


def eli_of(row: dict) -> str:
    if row.get("ELI"):
        return row["ELI"]
    return f"{row.get('publisher')}/{row.get('year')}/{row.get('pos')}"
