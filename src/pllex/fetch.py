"""Choose and download a consolidated text for selected acts.

Preference order, recorded on each act:

1. Sejm's maintained consolidated PDF (``texts[].type == "U"``, usually
   ``*Lj.pdf``). For older acts ``text.html`` is the original promulgation,
   not the text in force. The Kodeks pracy HTML still says the code serves
   "umacnianiu socjalistycznych stosunków pracy".
2. An official tekst jednolity PDF (``type == "T"``).
3. HTML (``text.html``) when no consolidated PDF is published.
4. The original PDF (``type == "O"``).
"""

from __future__ import annotations

import json
from pathlib import Path

from pllex.catalog import eli_of, is_amendment, is_code, is_constitution, load_catalog
from pllex.client import EliClient
from pllex.paths import API_ROOT, RAW

SOURCE_RANK = ("U", "T", "H", "O")


def fetch_detail(client: EliClient, address: str) -> dict:
    return client.get_json(f"/acts/{address}")


def choose_source(detail: dict) -> dict | None:
    texts = detail.get("texts") or []
    by_type = {}
    for item in texts:
        by_type.setdefault(item.get("type"), item.get("fileName"))
    publisher = detail["publisher"]
    year = detail["year"]
    pos = detail["pos"]
    eli = detail.get("ELI") or f"{publisher}/{year}/{pos}"
    tj = None
    refs = detail.get("references") or {}
    for key, value in refs.items():
        if "jednolitym" in key.casefold() and isinstance(value, list) and value:
            tj = value[0].get("id")
            break
    order = []
    if "U" in by_type:
        order.append(("pdf", "U", by_type["U"], "ujednolicony"))
    if "T" in by_type:
        order.append(("pdf", "T", by_type["T"], "tekst-jednolity"))
    if detail.get("textHTML") and "H" in by_type:
        order.append(("html", "H", by_type["H"], "html"))
    if "O" in by_type:
        order.append(("pdf", "O", by_type["O"], "original-pdf"))
    if not order:
        return None
    kind, type_code, file_name, label = order[0]
    if kind == "html":
        url = f"{API_ROOT}/acts/{publisher}/{year}/{pos}/text.html"
    else:
        url = f"{API_ROOT}/acts/{publisher}/{year}/{pos}/text/{type_code}/{file_name}"
    return {
        "eli": eli,
        "address": detail.get("address"),
        "title": detail.get("title"),
        "type": detail.get("type"),
        "status": detail.get("status"),
        "inForce": detail.get("inForce"),
        "announcementDate": detail.get("announcementDate"),
        "changeDate": detail.get("changeDate"),
        "displayAddress": detail.get("displayAddress"),
        "source_kind": kind,
        "source_type": type_code,
        "source_file": file_name,
        "source_label": label,
        "source_url": url,
        "tekst_jednolity_eli": tj,
        "publisher": publisher,
        "year": year,
        "pos": pos,
    }


def act_dir(eli: str) -> Path:
    return RAW / eli.replace("/", "_")


def download_act(client: EliClient, row: dict) -> dict:
    address = row["address"]
    detail = fetch_detail(client, address)
    chosen = choose_source(detail)
    if chosen is None:
        raise RuntimeError(f"no text for {address} {row.get('title')}")
    destination = act_dir(chosen["eli"])
    destination.mkdir(parents=True, exist_ok=True)
    (destination / "detail.json").write_text(json.dumps(detail, ensure_ascii=False), encoding="utf-8")
    blob = client.get_bytes(chosen["source_url"])
    suffix = ".html" if chosen["source_kind"] == "html" else ".pdf"
    (destination / f"source{suffix}").write_bytes(blob)
    (destination / "source.json").write_text(json.dumps(chosen, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"fetched {chosen['eli']} {chosen['source_label']} {len(blob)} bytes", flush=True)
    return chosen


def select_pilot(rows: list[dict]) -> list[dict]:
    """Constitution, codes in force, and a stratified sample of other acts.

    The sample is deterministic: non-amendment statutes that are not codes,
    sorted by year and position, taken at fixed percentiles, plus the same
    for regulations. It is a sample, not the whole journal.
    """
    selected: list[dict] = []
    seen: set[str] = set()

    def add(row: dict) -> None:
        eli = eli_of(row)
        if eli in seen or not row.get("address"):
            return
        seen.add(eli)
        selected.append(row)

    for row in rows:
        title = row.get("title") or ""
        if row.get("type") != "Ustawa":
            continue
        if is_amendment(title):
            continue
        if is_constitution(title) or is_code(title):
            add(row)

    others = [
        row
        for row in rows
        if row.get("type") == "Ustawa"
        and not is_amendment(row.get("title") or "")
        and not is_code(row.get("title") or "")
        and not is_constitution(row.get("title") or "")
        and eli_of(row) not in seen
    ]
    others.sort(key=lambda row: (row.get("year") or 0, row.get("pos") or 0, eli_of(row)))
    for row in _percentiles(others, (0.05, 0.15, 0.25, 0.35, 0.5, 0.65, 0.75, 0.9)):
        add(row)

    regulations = [row for row in rows if row.get("type") == "Rozporządzenie"]
    regulations.sort(key=lambda row: (row.get("year") or 0, row.get("pos") or 0, eli_of(row)))
    for row in _percentiles(regulations, (0.1, 0.3, 0.5, 0.7, 0.9)):
        add(row)
    return selected


def _percentiles(rows: list[dict], points: tuple[float, ...]) -> list[dict]:
    if not rows:
        return []
    picked = []
    for point in points:
        index = min(len(rows) - 1, max(0, int(round(point * (len(rows) - 1)))))
        picked.append(rows[index])
    return picked


# Addresses confirmed against /acts/{address}, or the standard WDU encoding of
# a journal position (year + 3-digit number + 4-digit position). Used when the
# year index for 1990 and later is rejected and these acts would otherwise be missed.
PRIORITY_ADDRESSES = [
    "WDU19970780483",  # Konstytucja
    "WDU19740240141",  # Kodeks pracy
    "WDU19640160093",  # Kodeks cywilny
    "WDU19640430296",  # Kodeks postępowania cywilnego
    "WDU19640090059",  # Kodeks rodzinny i opiekuńczy
    "WDU19710120114",  # Kodeks wykroczeń
    "WDU19600300168",  # Kodeks postępowania administracyjnego
    "WDU19970880553",  # Kodeks karny
    "WDU19970890555",  # Kodeks postępowania karnego
    "WDU19970900557",  # Kodeks karny wykonawczy
    "WDU20000941037",  # Kodeks spółek handlowych
]


def fetch_selected(client: EliClient, publisher: str = "DU") -> list[dict]:
    rows = load_catalog(publisher)
    # Catalog rows are every act. Keep the in-force status proxy here so a
    # repealed code is not downloaded as if it were current.
    from pllex.catalog import IN_FORCE_STATUSES

    rows = [row for row in rows if row.get("status") in IN_FORCE_STATUSES]
    chosen_rows = select_pilot(rows)
    manifest = []
    errors = []
    seen_addresses = {row.get("address") for row in chosen_rows}
    for address in PRIORITY_ADDRESSES:
        if address in seen_addresses:
            continue
        try:
            detail = fetch_detail(client, address)
        except Exception as exc:
            errors.append({"address": address, "error": str(exc)})
            print(f"priority address {address} failed: {exc}", flush=True)
            continue
        if detail.get("status") not in IN_FORCE_STATUSES and detail.get("inForce") != "IN_FORCE":
            errors.append({"address": address, "title": detail.get("title"), "error": f"not in force ({detail.get('status')})"})
            continue
        chosen_rows.insert(0, detail)
        seen_addresses.add(address)
    for row in chosen_rows:
        try:
            manifest.append(download_act(client, row))
        except Exception as exc:  # one bad act should not abort the corpus
            errors.append({"eli": eli_of(row), "title": row.get("title"), "error": str(exc)})
            print(f"fetch failed {eli_of(row)}: {exc}", flush=True)
    payload = {"acts": manifest, "errors": errors}
    (RAW / "manifest.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest
