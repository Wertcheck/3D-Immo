# P0-001: Video-Eingabeweg und Härtung der Isolation

- Status: in-review
- Rolle: immo-lead-architect (Umsetzung Doku und `.claude/`), immo-qa-engineer (Tests)
- Phase: 0
- Abhängig von: P0-000

## Ziel
Fünf Befundgruppen der Abschlussprüfung vom 2026-12-24 beheben: fehlende Video-Anforderungen, Fail-open im Guard, unvollständiger Konfigurationsschutz, fehlender Aktivierungsnachweis, unvollständig abgeschlossene Prüfung.

## Ausgangszustand
Branch `ccr-bc837712-gba0od`, kein Commit, kein Upstream, Remote ohne Refs, leere Diffs, 82 ungetrackte und 0 ignorierte Dateien. Abbild davon außerhalb des Repositories für den Diff.

## Erlaubte Schreibpfade
`docs/`, `.claude/`, `work/`, `CLAUDE.md`, `README.md`, `tools/`, `tests/`, `research/README.md`

## Nicht-Ziele
Kein Produktcode, keine Installation, kein Build, kein Commit oder Push, keine globalen Einstellungen.

## Abnahmekriterien
1. Video ist in Vision, Anforderungen, Architektur, Security und Roadmap enthalten; eigener Phase-0-Benchmark mit Metriken und als solche gekennzeichneten Zielwerten.
2. Guard blockiert fehlende, leere, unbekannte und manipulierte Identitäten sowie ungültige Eingaben (Exit 2), ohne Eingabewerte auszugeben.
3. Konfigurationsschutz nutzt nur Regelformen, die Claude Code auswertet.
4. Hook-Verhalten in frischer Sitzung belegt oder als NOT VERIFIED gekennzeichnet.
5. Tests ausgeführt; Architektur- und Security-Prüfung durch getrennte, nur lesende Instanzen.

## Prüfungen
- [ ] QA
- [ ] Architektur-Review
- [ ] Security-Review (Pflicht: ja, Uploads und Konfiguration)
