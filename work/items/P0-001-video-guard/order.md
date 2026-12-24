# P0-001: Video-Eingabeweg und Härtung der Isolation

- Status: done (Nutzerfreigabe zum Commit; offene Punkte im Abschlussvermerk)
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
- [x] QA: PASS (Guard)
- [x] Architektur-Review: PASS WITH FINDINGS (modellintern)
- [x] Security-Review: PASS WITH FINDINGS, kein Veto (modellintern; Pflicht: ja, Uploads und Konfiguration)

## Abschlussvermerk (2026-12-24)
Gesamtstatus **PASS WITH FINDINGS**. Commit und Push nach ausdrücklicher Nutzerfreigabe: `da6ce56` auf `ccr-bc837712-gba0od`.

Offen aus diesem Auftrag (Details in den Prüfberichten):
- Architektur, niedrig: A-04, A-07, A-08, N-01, N-02.
- Security, niedrig: N-2 (vermuteter Worktree-Fehlalarm), Restpunkt zu S-5.
- Risiko aus S-3: Die Netzfreigabe der Cloud-Umgebung enthält projektfremd wirkende Hosts.
- NOT VERIFIED: Rückfragen und Hook in interaktiver oder `auto`-Sitzung, `timeout`/`onFailure`, fehlendes `python3` innerhalb von Claude Code, Start aus Unterverzeichnis, Änderung von `CLAUDE.md`, Windows.
- Beide Prüfungen waren modellintern und **nicht unabhängig**.

Durch P0-002 erledigt: A-02 und Security-N-1.
