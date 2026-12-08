"""Render formalised rules as Lean 4 source that imports the hand-written schema."""

from __future__ import annotations

ACTORS = {
    "employer": "Actor.employer",
    "employee": "Actor.employee",
    "young_employee": "Actor.youngEmployee",
    "pregnant_employee": "Actor.pregnantEmployee",
    "employee_parent": "Actor.employeeParent",
    "trade_union": "Actor.tradeUnion",
    "labour_inspector": "Actor.labourInspector",
    "establishment": "Actor.establishment",
    "minister": "Actor.minister",
    "court": "Actor.court",
}
DEONTICS = {"obligation", "prohibition", "permission", "definition", "empowerment", "declaration"}


def lean_string(text: str) -> str:
    cleaned = (text or "").replace("\r", " ").replace("\n", " ")
    cleaned = cleaned.replace("\\", "\\\\").replace("\"", "\\\"")
    return f"\"{cleaned}\""


def render_actor(actor) -> str:
    name = actor if isinstance(actor, str) else (actor or {}).get("name") or "other"
    if name.startswith("other:"):
        return f"(Actor.other {lean_string(name.split(':', 1)[1].strip() or 'other')})"
    if name in ACTORS:
        return ACTORS[name]
    return f"(Actor.other {lean_string(name)})"


def render_deontic(name: str) -> str:
    if name not in DEONTICS:
        name = "declaration"
    return f"Deontic.{name}"


def render_rule(rule: dict) -> str:
    conditions = ", ".join(
        "{ key := "
        + lean_string(cond.get("key") or "")
        + ", text := "
        + lean_string(cond.get("text") or "")
        + " }"
        for cond in rule.get("conditions") or []
        if isinstance(cond, dict)
    )
    exceptions = ", ".join(lean_string(item) for item in rule.get("exceptions") or [] if isinstance(item, str))
    deadlines = ", ".join(
        "{ text := " + lean_string(item if isinstance(item, str) else item.get("text", "")) + " }"
        for item in rule.get("deadlines") or []
    )
    citations = []
    for item in rule.get("citations") or []:
        if isinstance(item, str):
            raw, target = item, None
        elif isinstance(item, dict):
            raw, target = item.get("raw") or "", item.get("target")
        else:
            continue
        target_lean = f"some {lean_string(target)}" if target else "none"
        citations.append("{ raw := " + lean_string(raw) + ", target := " + target_lean + " }")
    actors = ", ".join(render_actor(actor) for actor in rule.get("actors") or [])
    return "\n".join(
        [
            "  {",
            f"    id := {lean_string(rule.get('id') or '')},",
            f"    unit := {lean_string(rule.get('unit') or '')},",
            f"    article := {lean_string(rule.get('article') or '')},",
            f"    deontic := {render_deontic(rule.get('deontic') or '')},",
            f"    actors := [{actors}],",
            f"    action := {lean_string(rule.get('action') or '')},",
            f"    conditions := [{conditions}],",
            f"    exceptions := [{exceptions}],",
            f"    deadlines := [{deadlines}],",
            f"    citations := [{', '.join(citations)}],",
            f"    source := {lean_string(rule.get('source') or '')}",
            "  }",
        ]
    )


def render_module(rules: list[dict], module: str = "PlLex.Generated.Kp") -> str:
    body = ",\n".join(render_rule(rule) for rule in rules)
    return (
        "import PlLex.Basic\n\n"
        "namespace PlLex\n\n"
        "/-- Rules formalised from the Kodeks pracy pilot. Generated. -/\n"
        "def kpRules : List Rule := [\n"
        f"{body}\n"
        "]\n\n"
        "end PlLex\n"
    )
