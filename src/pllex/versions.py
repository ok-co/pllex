"""Act version from a Lexifina checkout.

The working tree's README carries the unified-text citation and the date the
text is current to. A commit that is one in-force version, the way Lexifina
writes them, also has trailers:

    In-force: 2026-07-08
    Latest-amendment: DU/2026/473
    Affecting: Kodeks pracy art. 129

A depth-1 clone has only the tip commit, which is often a later editorial
commit and does not carry those trailers. ``git log`` then cannot say which
amending act last touched an article. Deepen the clone (``git fetch --deepen``)
before expecting per-article amending acts.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from pllex.paths import DATA


def _git(root: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", "-C", str(root), *args],
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode != 0:
        return ""
    return completed.stdout


def parse_version_message(message: str) -> dict:
    fields: dict[str, str | list[str]] = {"affecting": []}
    affecting: list[str] = []
    for line in message.splitlines():
        if line.startswith("In-force:"):
            fields["in_force"] = line.split(":", 1)[1].strip()
        elif line.startswith("Latest-amendment:"):
            fields["latest_amendment"] = line.split(":", 1)[1].strip()
        elif line.startswith("Unified-text:"):
            fields["unified_text_commit"] = line.split(":", 1)[1].strip()
        elif line.startswith("Affecting:"):
            affecting.append(line.split(":", 1)[1].strip())
        elif line.startswith("Not-included:"):
            fields.setdefault("not_included", [])
            fields["not_included"].append(line.split(":", 1)[1].strip())
    fields["affecting"] = affecting
    fields["has_amendment_trailer"] = bool(fields.get("latest_amendment"))
    return fields


def version_for(root: Path, folder: str) -> dict:
    """README stamp, plus git trailers when the history that is present has them."""
    readme_path = root / folder / "README.md"
    readme = readme_path.read_text(encoding="utf-8") if readme_path.exists() else ""
    from pllex.lexifina import read_act_meta

    meta = read_act_meta(readme, folder)
    shallow = _git(root, "rev-parse", "--is-shallow-repository").strip() == "true"
    message = _git(root, "log", "-1", "--format=%B", "--", folder)
    parsed = parse_version_message(message)
    return {
        "folder": folder,
        "official_eli": meta.get("official_eli"),
        "title": meta.get("title"),
        "unified_text": meta.get("unified_text"),
        "text_as_of": meta.get("text_as_of"),
        "shallow_clone": shallow,
        "git": parsed,
        "note": (
            "Per-article amending acts are in the commit trailers. A shallow clone "
            "usually does not contain the consolidation commit, so git.latest_amendment "
            "is empty until the clone is deepened."
            if shallow and not parsed.get("has_amendment_trailer")
            else "Version trailers were read from the latest commit that touches this folder."
        ),
    }


def write_version(root: Path, folder: str = "ustawa/1974/141") -> dict:
    record = version_for(root, folder)
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / "kp-version.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    return record
