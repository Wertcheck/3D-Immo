#!/usr/bin/env python3
"""Sucht bekannte Geheimnismuster in allen versionierten Dateien. Nur Standardbibliothek.

Meldet Datei und Zeile, nie den Fund selbst. Mustersuche: findet keine beliebigen Passwörter und nicht die Historie.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATTERNS = {
    "privater Schlüssel": r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----",
    "AWS": r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b",
    "GitHub": r"\b(?:gh[opusr]_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{60})",
    "GitLab": r"\bglpat-[A-Za-z0-9_-]{20}",
    "Anthropic/OpenAI": r"\bsk-[A-Za-z0-9_-]{20}",
    "Google": r"\bAIza[A-Za-z0-9_-]{35}",
    "Slack": r"\bxox[abeoprs]-[A-Za-z0-9-]{10}",
    "Stripe": r"\b[rs]k_live_[A-Za-z0-9]{16}",
    "JWT": r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10}",
    "Passwort in URL": r"\b[a-z][a-z0-9+]*://[^\s/:@'\"{}<>$]+:[^\s/@'\"{}<>$]+@",
    "zugewiesenes Geheimnis":
        r"(?i)(?:password|passwd|passwort|secret|api_?key|access_?token)[\"']?\s*[:=]\s*[\"'][A-Za-z0-9+/=_-]{16,}[\"']",
}
#: Attrappe der Guard-Tests; nur genau diese Zeichenkette
KNOWN_FAKES = ("sk-FAKE-SECRET-" + "7f3a9c1e",)
FORBIDDEN_NAMES = re.compile(r"(^|/)(\.env(\..*)?|id_(rsa|ed25519|ecdsa)|.*\.(p12|pfx|jks))$")


def findings(name: str, text: str) -> list[str]:
    found = [f"{name}: Datei darf nicht versioniert werden"] if FORBIDDEN_NAMES.search(name) else []
    for fake in KNOWN_FAKES:
        text = text.replace(fake, "")
    for number, line in enumerate(text.splitlines(), 1):
        found += [f"{name}:{number}: {kind}" for kind, pattern in PATTERNS.items() if re.search(pattern, line)]
    return found


def main() -> int:
    names = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=ROOT,
                           check=True, capture_output=True, text=True).stdout.split("\0")
    found: list[str] = []
    for name in filter(None, names):
        path = ROOT / name
        if path.is_file() and not path.is_symlink():
            found += findings(name, path.read_text(encoding="utf-8", errors="replace"))
    print("\n".join(found) or "Keine Geheimnismuster gefunden")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
