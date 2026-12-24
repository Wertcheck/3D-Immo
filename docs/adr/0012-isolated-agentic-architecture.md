# ADR-0012: Eigenständige Agenten- und Skill-Architektur

- Status: Angenommen
- Datum: 2026-12-24

## Kontext

Das Projekt darf keine operativen Ressourcen anderer Projekte nutzen.

## Entscheidung

Eigene Agenten und Skills mit Präfix `immo-`, eigene Übergabeformate im Repository, ein Guard-Hook mit Allowlist, Prüfskript für die Konsistenz.

## Alternativen

- Gemeinsame Agentenbibliothek: weniger Pflege, aber Abhängigkeit
- Nur Textregeln: nicht durchsetzbar
- Keine Projektagenten: keine getrennten Prüfrollen

## Konsequenzen

Regeln müssen mit Claude-Code-Versionen nachgeprüft werden.

## Neu bewerten, wenn

Claude Code bietet harte Projektisolation an oder ändert Ladepräzedenzen.
