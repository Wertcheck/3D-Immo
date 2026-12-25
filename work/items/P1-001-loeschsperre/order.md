# P1-001: Löschsperre unabhängig von der Geschosszuordnung

- Status: in-review
- Rolle: immo-lead-architect (Umsetzung im Pfad von immo-geometry-engineer)
- Phase: 1
- Abhängig von: Phase-1-Stand `packages/building-model`, `services/api` (uncommittet)

## Ziel
Eine Rekonstruktion darf manuell gelöschte Elemente nicht erneut vorschlagen oder wiederherstellen, nur weil sie einem falschen, fehlenden oder nicht als parallel erkannten Geschoss zugeordnet wurden.

## Ausgangszustand
Branch `ccr-bc837712-gba0od`, HEAD `781934a`, 45 uncommittete Dateien.

## Erlaubte Schreibpfade
`packages/building-model/`, `docs/architecture/BUILDING_MODEL.md`, `work/items/P1-001-loeschsperre/`.

## Nicht-Ziele
Fertigstellung von Phase 1, neue Architektur, Commit, Push, Builds, Installationen, Releases.

## Abnahmekriterien
1. Ursache dokumentiert; Sperre greift bei falscher, fehlender und geänderter Geschosszuordnung.
2. Tests für die neun beauftragten Fälle, gegen den alten Code rot, wo sie die Lücke betreffen.
3. Gesamte Testsuite und Typprüfung erfolgreich.
4. Architektur- und Security-Prüfung (modellintern) ohne kritische oder hohe Befunde.
