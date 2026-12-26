#!/usr/bin/env python3
"""Prüft gesperrte Pakete gegen docs/architecture/LICENSE_REGISTER.md. Nur Standardbibliothek.

- Python (`requirements.lock`, installiert): Was ausgeliefert wird und jede direkte Abhängigkeit braucht einen Eintrag;
  übrige Entwicklungspakete nur, wenn ihre Lizenz nicht freizügig ist.
- npm (`package-lock.json`): Eintrag nötig, wenn die Lizenz nicht freizügig ist.
Gelesen werden die Angaben der Pakete selbst; das ersetzt keine Prüfung der Lizenztexte.
"""

from __future__ import annotations

import json
import re
import sys
import tomllib
from importlib.metadata import PackageNotFoundError, metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FREE = ("MIT", "BSD", "0BSD", "Apache", "PSF", "ISC")
BLOCKED = ("verboten", "nur Forschung", "ungeklärt", "vermeiden")
PROJECT = "immo"


def normal(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def register(text: str) -> dict[str, tuple[str, str]]:
    """Name -> (Zeile, Status). Namen sind alle Wörter der ersten Spalte."""
    found = {}
    for line in text.splitlines():
        cells = [cell.strip() for cell in line.strip("| ").split("|")]
        if line.startswith("|") and len(cells) >= 5:
            for word in re.findall(r"@?[\w./-]+", cells[0]):
                found[normal(word)] = (line, cells[2])
    return found


def identifiers(expression: str | None, *other: str) -> set[str]:
    if expression:
        return set(re.findall(r"[\w.+-]+", expression)) - {"AND", "OR", "WITH"}
    return set(re.findall(r"[A-Z]*(?:GPL|MIT|BSD|Apache|MPL|PSF)[\w-]*", " ".join(other)))


def problem(name: str, licenses: set[str], known: dict[str, tuple[str, str]], must_be_listed: bool) -> str | None:
    line, status = known.get(name, ("", ""))
    if status.startswith(BLOCKED):
        return f"{name}: im Register als '{status}'"
    if must_be_listed and not line:
        return f"{name}: kein Eintrag im Lizenzregister ({', '.join(sorted(licenses)) or 'ohne Lizenzangabe'})"
    if not licenses:
        return f"{name}: ohne erkennbare Lizenzangabe"
    unclear = {i for i in licenses if not i.startswith(FREE) and i not in line}
    return f"{name}: Lizenz {', '.join(sorted(unclear))} nicht durch das Register gedeckt" if unclear else None


def locked(text: str) -> dict[str, tuple[str, set[str]]]:
    """Name -> (Version, wer es verlangt), aus den `# via`-Angaben von pip-compile."""
    found: dict[str, tuple[str, set[str]]] = {}
    name = ""
    for line in text.splitlines():
        if pin := re.match(r"([\w.-]+)==(\S+)", line):
            name = normal(pin[1])
            found[name] = (pin[2], set())
        elif name and (via := re.match(r"\s+#\s+(?:via\s+)?([\w.-]+)", line)) and via[1] != "via":
            found[name][1].add(normal(via[1]))
    return found


def shipped(lock: dict[str, tuple[str, set[str]]], direct: set[str]) -> set[str]:
    found = set(direct)
    while more := {name for name, (_, parents) in lock.items() if parents & found} - found:
        found |= more
    return found


def python_problems(known: dict[str, tuple[str, str]]) -> list[str]:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    pins = {normal(n): v for n, v in (p.split("==") for p in
            [*project["dependencies"], *project["optional-dependencies"]["dev"]])}
    lock = locked((ROOT / "requirements.lock").read_text(encoding="utf-8"))
    found = [f"{name}: pyproject.toml und requirements.lock weichen ab" for name, version in pins.items()
             if lock.get(name, ("",))[0] != version]
    found += [f"{name}: direkt gesperrt, aber nicht in pyproject.toml" for name, (_, parents) in lock.items()
              if PROJECT in parents and name not in pins]
    needed = shipped(lock, {normal(p.split("==")[0]) for p in project["dependencies"]}) | set(pins)
    for name in lock:
        try:
            meta = metadata(name)
        except PackageNotFoundError:
            found.append(f"{name}: nicht installiert, Lizenz nicht prüfbar")
            continue
        classifiers = [c for c in meta.get_all("Classifier") or [] if c.startswith("License")]
        licenses = identifiers(meta.get("License-Expression"), (meta.get("License") or "")[:200], *classifiers)
        found.append(problem(name, licenses, known, name in needed) or "")
    return found


def npm_problems(known: dict[str, tuple[str, str]], lock: str) -> list[str]:
    found = []
    for path, entry in json.loads(lock)["packages"].items():
        if not path:
            continue
        name = normal(path.rpartition("node_modules/")[2])
        # Binärpakete je Plattform stehen unter dem Namen ihres Hauptpakets
        listed = name if name in known else next((k for k in known if len(k) > 3 and name.startswith(k + "-")), name)
        found.append(problem(listed, identifiers(entry.get("license")), known, False) or "")
    return found


def main() -> int:
    known = register((ROOT / "docs/architecture/LICENSE_REGISTER.md").read_text(encoding="utf-8"))
    found = python_problems(known) + npm_problems(
        known, (ROOT / "apps/web/package-lock.json").read_text(encoding="utf-8"))
    found = sorted({text for text in found if text})
    print("\n".join(found) or "Lizenzen durch das Register gedeckt")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
