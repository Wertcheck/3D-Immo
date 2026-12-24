#!/usr/bin/env python3
"""PreToolUse guard: Claude may only call this project's agents and skills plus listed built-ins.

Fails closed: anything that is not positively identified as allowed exits with 2.
Input values are never echoed, so messages cannot carry secrets or paths.
Field names verified with Claude Code 2.1.358: Agent -> tool_input.subagent_type
(absent when omitted), Skill -> tool_input.skill.
"""
import json
import re
import sys
from pathlib import Path

CLAUDE_DIR = Path(__file__).resolve().parent.parent
PROJECT_NAME = re.compile(r"immo-[a-z0-9]+(-[a-z0-9]+)*")
DOC = "docs/agentic/RESOURCE_ISOLATION.md"


def declared_name(path: Path) -> str | None:
    """The name Claude Code registers: taken from the frontmatter, not from the file name."""
    head = re.match(r"---\n(.*?)\n---\n", path.read_text(encoding="utf-8"), re.S)
    lines = re.findall(r"^name[ \t]*:(.*)$", head.group(1), re.M) if head else []
    return lines[0].strip() if len(lines) == 1 else None


def project_names(folder: str) -> set[str]:
    """Regular, non-symlinked immo- definitions whose declared name matches their location."""
    base = CLAUDE_DIR / folder
    if base.is_symlink():
        return set()
    if folder == "agents":
        entries = [(path, path.stem) for path in base.glob("immo-*.md")]
    else:
        entries = [(path, path.parent.name) for path in base.glob("immo-*/SKILL.md")]
    return {
        name for path, name in entries
        if PROJECT_NAME.fullmatch(name) and not path.is_symlink() and not path.parent.is_symlink()
        and declared_name(path) == name
    }


def builtin_names(key: str) -> set[str]:
    path = CLAUDE_DIR / "isolation.json"
    if path.is_symlink():
        raise ValueError("symlink")
    config = json.loads(path.read_text(encoding="utf-8"))
    names = config[key]
    if not isinstance(names, list) or not all(isinstance(n, str) and n for n in names):
        raise ValueError(key)
    return set(names)


def decide(event: object) -> str | None:
    """Return the reason for blocking, or None to leave the decision to the normal permission flow."""
    if not isinstance(event, dict):
        return "Ereignisdaten sind kein Objekt."
    tool = event.get("tool_name")
    args = event.get("tool_input")
    if tool not in ("Agent", "Task", "Skill"):
        return "Werkzeugname fehlt oder ist für diesen Guard unbekannt."
    if not isinstance(args, dict):
        return "Werkzeugdaten fehlen oder sind ungültig."

    if tool == "Skill":
        kind, field, key, folder = "Skill", "skill", "builtinSkills", "skills"
    else:
        kind, field, key, folder = "Agent", "subagent_type", "builtinAgents", "agents"
        if "isolation" in args and args["isolation"] != "worktree":
            return "Agenten außerhalb dieser Sitzung (isolation) sind nicht freigegeben."

    name = args.get(field)
    if not isinstance(name, str) or not name:
        return f"{kind}-Identität fehlt: '{field}' muss ausdrücklich angegeben werden."
    allowed = project_names(folder) | builtin_names(key)
    if name in allowed:
        return None
    return f"{kind} ist für 3D-Immo nicht freigegeben. Zulässig: {', '.join(sorted(allowed))}."


def main() -> int:
    try:
        reason = decide(json.load(sys.stdin))
    except Exception as error:  # type only: messages of OSError and JSON errors can contain paths or input
        reason = f"Guard konnte nicht entscheiden ({type(error).__name__})."
    if reason:
        print(f"immo_isolation_guard: {reason} Siehe {DOC}.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
