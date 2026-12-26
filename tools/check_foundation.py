#!/usr/bin/env python3
"""Consistency and isolation checks for the project foundation. Standard library only."""
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLAUDE = ROOT / ".claude"
errors: list[str] = []


def check(condition: bool, message: str) -> None:
    if not condition:
        errors.append(message)


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def section(text: str, title: str) -> str:
    match = re.search(rf"^## {title}\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    return match.group(1) if match else ""


def frontmatter(path: Path) -> str:
    match = re.match(r"---\n(.*?)\n---\n", read(path), re.S)
    check(bool(match), f"{path}: frontmatter fehlt")
    return match.group(1) if match else ""


agents = {p.stem: p for p in sorted((CLAUDE / "agents").glob("*.md"))}
skills = {p.parent.name: p for p in sorted((CLAUDE / "skills").glob("*/SKILL.md"))}
check(bool(agents) and bool(skills), "keine Agenten oder Skills gefunden")

for name, path in {**agents, **skills}.items():
    head = frontmatter(path)
    check(name.startswith("immo-"), f"{name}: Präfix immo- fehlt")
    check(f"name: {name}\n" in head + "\n", f"{name}: name passt nicht zum Pfad")
    check("description:" in head, f"{name}: description fehlt")

agent_skills: dict[str, set[str]] = {}
for name, path in agents.items():
    text = read(path)
    used = set(re.findall(r"`(immo-[a-z0-9-]+)`", section(text, "Skills")))
    agent_skills[name] = used
    for skill in used:
        check(skill in skills, f"{name}: unbekannter Skill {skill}")
    for title in ("Rolle", "Aufgaben", "Abgrenzung", "Entscheidungsbefugnisse", "Skills", "Schnittstellen",
                  "Qualitätsanforderungen", "Berichtspflichten", "Eskalation"):
        check(bool(section(text, title).strip()), f"{name}: Abschnitt {title} fehlt")

for name, path in skills.items():
    text = read(path)
    listed = set(re.findall(r"^- (immo-[a-z-]+)$", section(text, "Zugeordnete Agenten"), re.M))
    actual = {agent for agent, used in agent_skills.items() if name in used}
    check(listed == actual and bool(actual), f"{name}: Agentenzuordnung weicht ab: {sorted(listed ^ actual)}")
    for title in ("Zweck", "Eingaben", "Arbeitsanweisungen", "Ergebnisse", "Qualitätskriterien",
                  "Abhängigkeiten", "Grenzen"):
        check(bool(section(text, title).strip()), f"{name}: Abschnitt {title} fehlt")

for name, path in skills.items():
    for dependency in re.findall(r"^- (immo-[a-z0-9-]+)$", section(read(path), "Abhängigkeiten"), re.M):
        for agent, used in agent_skills.items():
            check(name not in used or dependency in used, f"{agent}: {name} braucht {dependency}")

READ_ONLY_TOOLS = {"Read", "Grep", "Glob", "Skill"}
for name in ("immo-architecture-reviewer", "immo-security-reviewer"):
    head = frontmatter(agents[name]) if name in agents else ""
    # Genau eine einzeilige tools-Zeile im Frontmatter; ohne sie erbt ein Agent alle Werkzeuge.
    keys = re.findall(r"""^["']?tools["']?[ \t]*:""", head, re.MULTILINE)
    line = re.search(r"^tools: (.+)$(?!\n[ \t])", head, re.MULTILINE)
    check(len(keys) == 1 and bool(line) and {t.strip() for t in line.group(1).split(",")} <= READ_ONLY_TOOLS,
          f"{name}: muss nur lesend sein (tools-Zeile nur mit {', '.join(sorted(READ_ONLY_TOOLS))})")

def linked_path(file: Path, prefix: str = "") -> Path | None:
    """Pfad aus einer Git-Verweisdatei (regulär, kein Symlink), relativ zu ihrem Ordner aufgelöst."""
    if file.is_symlink() or not file.is_file():
        return None
    try:
        text = read(file).rstrip("\r\n")
        return (file.parent / text.removeprefix(prefix)).resolve() if text.startswith(prefix) else None
    except (OSError, ValueError):
        return None


def registered_worktree(folder: Path, registry: Path) -> bool:
    """Git führt den Ordner unter registry und verweist von dort auf dessen .git zurück."""
    dotgit = folder / ".git"
    entry = linked_path(dotgit, "gitdir: ")
    return (not folder.is_symlink() and entry is not None and entry.is_dir() and entry.parent == registry
            and linked_path(entry / "gitdir") == dotgit.resolve())


# Registrierte Worktrees dieses Repositories sind eigene Arbeitsstände; ihr Inhalt wird hier nicht geprüft.
# In einem Worktree ist .git eine Datei; das gemeinsame Git-Verzeichnis nennt dann dessen Datei commondir.
git_dir = ROOT / ".git" if (ROOT / ".git").is_dir() else linked_path(ROOT / ".git", "gitdir: ")
worktrees = []
if git_dir is not None:
    registry = (linked_path(git_dir / "commondir") or git_dir.resolve()) / "worktrees"
    worktrees = [p for p in (CLAUDE / "worktrees").glob("*") if registered_worktree(p, registry)]
files = [p for p in ROOT.rglob("*") if not {".git", "node_modules"} & set(p.relative_to(ROOT).parts)
         and not any(w in p.parents for w in worktrees)]
for path in files:
    check(not path.is_symlink(), f"Symlink nicht erlaubt: {path}")
check(not (CLAUDE / "commands").exists(), ".claude/commands/ nicht erlaubt")
for path in files:
    shown = path.relative_to(ROOT)
    if path.is_file() and path.is_relative_to(CLAUDE / "agents"):
        check(path.parent == CLAUDE / "agents", f"{shown}: Datei in Unterordner von .claude/agents/")
    if path.is_dir() and path.name.lower() == ".claude":
        check(path == CLAUDE, f"{shown}: weiteres Verzeichnis .claude")
    if path.name.lower() == "skill.md":
        check(path.name == "SKILL.md" and path.parent.parent == CLAUDE / "skills"
              and path.parent.name.startswith("immo-"), f"{shown}: Skill außerhalb .claude/skills/immo-*/SKILL.md")
check(not (ROOT / ".gitmodules").exists(), "Submodule nicht erlaubt")
check(not (ROOT / ".mcp.json").exists(), ".mcp.json vorhanden: Isolation neu prüfen")

for path in [*agents.values(), *skills.values(), CLAUDE / "settings.json", CLAUDE / "isolation.json",
             *(CLAUDE / "hooks").glob("*.py"), ROOT / "CLAUDE.md"]:
    check(not re.search(r"(~/|\$HOME\b|/home/|/root/|/opt/|\.\./\.\./)", read(path), re.I),
          f"{path.relative_to(ROOT)}: Verweis auf fremde oder externe Ressource")

for path in (p for p in files if p.suffix == ".md"):
    for target in re.findall(r"\]\(([^)#\s]+)(?:#[^)]*)?\)", read(path)):
        if "://" not in target:
            resolved = (path.parent / target).resolve()
            check(resolved.exists() and resolved.is_relative_to(ROOT),
                  f"{path.relative_to(ROOT)}: toter oder externer Link {target}")

json.loads(read(CLAUDE / "settings.json"))
tests = ROOT / "tests" / "guard" / "test_isolation_guard.py"
result = subprocess.run([sys.executable, "-B", str(tests)], capture_output=True, text=True)
ran = re.search(r"^Ran (\d+) tests?", result.stderr, re.M)
check(result.returncode == 0 and bool(ran) and int(ran.group(1)) > 0,
      f"Guard-Tests fehlgeschlagen (python3 -B {tests.relative_to(ROOT)}):\n{result.stderr[-3000:]}")

for message in errors:
    print("FEHLER:", message)
print(f"{len(agents)} Agenten, {len(skills)} Skills, "
      f"{ran.group(1) if ran else 0} Guard-Tests, {len(errors)} Fehler")
sys.exit(1 if errors else 0)
