"""Command line for the three stages."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from pllex.client import EliClient
from pllex.paths import LEAN, ensure_dirs


def _import(args) -> int:
    from pllex.lexifina import import_corpus

    root = Path(args.root) if args.root else _default_poland_law()
    import_corpus(root, only=args.only)
    return 0


def _default_poland_law():
    from os import environ

    if environ.get("POLAND_LAW_ROOT"):
        return Path(environ["POLAND_LAW_ROOT"])
    candidates = [
        Path("/agent/repos/poland-law"),
        LEAN.parent.parent / "poland-law",
        Path.cwd() / "poland-law",
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    raise SystemExit("pass --root pointing at a checkout of https://github.com/lexifina/poland-law")


def _catalog(args) -> int:
    from pllex.catalog import build_catalog

    ensure_dirs()
    client = EliClient(min_interval=args.interval, timeout=45)
    build_catalog(client, publisher=args.publisher)
    print(f"network={client.network_requests} cache_hits={client.cache_hits}")
    return 0


def _fetch(args) -> int:
    from pllex.fetch import fetch_selected

    ensure_dirs()
    client = EliClient(min_interval=args.interval)
    fetch_selected(client, publisher=args.publisher)
    print(f"network={client.network_requests} cache_hits={client.cache_hits}")
    return 0


def _parse(_args) -> int:
    from pllex.corpus import parse_manifest

    ensure_dirs()
    summary = parse_manifest()
    print(json.dumps({"acts": len(summary["acts"]), "errors": summary["errors"]}, ensure_ascii=False))
    return 0


def _versions(args) -> int:
    from pllex.versions import write_version

    root = Path(args.root) if args.root else _default_poland_law()
    record = write_version(root, args.folder)
    print(json.dumps(record, ensure_ascii=False, indent=2))
    return 0


def _refs(_args) -> int:
    from pllex.refs import build_graph

    summary = build_graph()
    printable = {key: summary[key] for key in ("acts_parsed", "units_total", "references", "by_status", "resolved_share")}
    print(json.dumps(printable, ensure_ascii=False, indent=2))
    return 0


def _formalize(args) -> int:
    from pllex.formalize import formalize

    summary = formalize(budget=args.budget)
    print(json.dumps({key: summary[key] for key in ("spent_usd", "articles_formalised", "rules", "pilot_articles_available")}, ensure_ascii=False, indent=2))
    return 0


def _pilot(args) -> int:
    if args.act != "kodeks-pracy":
        raise SystemExit("This phase wires one act: kodeks-pracy (DU/1974/141).")
    if args.dry_run:
        from pllex.formalize import write_dry_run

        summary = write_dry_run(budget=args.budget)
        # The call list is long; keep the summary readable.
        summary["calls"] = len(summary["calls"])
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0
    return _formalize(args)


def _check(_args) -> int:
    from pllex.consistency import find_conflicts, find_exception_cycles
    from pllex.paths import FORMAL

    rules = json.loads((FORMAL / "rules.json").read_text(encoding="utf-8"))
    report = {"conflicts": find_conflicts(rules), "exception_cycles": find_exception_cycles(rules), "rules": len(rules)}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def _lean(_args) -> int:
    completed = subprocess.run(["lake", "build"], cwd=LEAN)
    return completed.returncode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pllex")
    sub = parser.add_subparsers(dest="command", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--interval", type=float, default=0.8, help="minimum seconds between ELI requests")

    imported = sub.add_parser("import", help="import a lexifina/poland-law checkout")
    imported.add_argument("--root", default=None, help="path to the poland-law clone")
    imported.add_argument("--only", default=None, help="only acts whose folder starts with this prefix")
    imported.set_defaults(func=_import)

    catalog = sub.add_parser("catalog", parents=[common], help="list Dziennik Ustaw acts (legacy ELI client)")
    catalog.add_argument("--publisher", default="DU")
    catalog.set_defaults(func=_catalog)

    fetch = sub.add_parser("fetch", parents=[common], help="download the pilot consolidated texts")
    fetch.add_argument("--publisher", default="DU")
    fetch.set_defaults(func=_fetch)

    parse = sub.add_parser("parse", help="parse downloaded texts into JSONL")
    parse.set_defaults(func=_parse)

    versions = sub.add_parser("versions", help="README stamp and commit trailers for one act")
    versions.add_argument("--root", default=None)
    versions.add_argument("--folder", default="ustawa/1974/141")
    versions.set_defaults(func=_versions)

    refs = sub.add_parser("refs", help="extract and resolve cross-references")
    refs.set_defaults(func=_refs)

    formal = sub.add_parser("formalize", help="formalise the Kodeks pracy pilot with Claude")
    formal.add_argument("--budget", type=float, default=10.0)
    formal.set_defaults(func=_formalize)

    pilot = sub.add_parser("pilot", help="Kodeks pracy formalisation, or a dry-run cost estimate")
    pilot.add_argument("--act", default="kodeks-pracy")
    pilot.add_argument("--budget", type=float, default=10.0)
    pilot.add_argument("--dry-run", action="store_true", help="count input tokens and estimate cost; do not call the API")
    pilot.set_defaults(func=_pilot)

    check = sub.add_parser("check", help="run the consistency checks")
    check.set_defaults(func=_check)

    lean = sub.add_parser("lean", help="compile the Lean project")
    lean.set_defaults(func=_lean)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
