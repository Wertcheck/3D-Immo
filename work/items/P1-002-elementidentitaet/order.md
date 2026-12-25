# P1-002: Elementidentität über Rekonstruktionsläufe

- Status: in-review
- Rolle: immo-lead-architect (Umsetzung im Pfad von immo-geometry-engineer)
- Phase: 1
- Abhängig von: P1-001

## Ziel
Manuelle Löschungen halten auch bei neuer ID, Lage, Etage, Quelle oder Typ, ohne pauschale Typsperre.

## Ausgangszustand
Branch `ccr-bc837712-gba0od`, HEAD `781934a`, 49 uncommittete Dateien.

## Erlaubte Schreibpfade
`packages/building-model/`, `docs/architecture/BUILDING_MODEL.md`, `docs/adr/`, `work/items/P1-002-elementidentitaet/`.

## Nicht-Ziele
Doppelerkennung bestehender Elemente, Vorschlags-API, Pipeline, Commit, Push, Builds, Installationen, Releases.

## Abnahmekriterien
1. Strategie samt Alternativen und Grenzen dokumentiert (ADR-0014).
2. Tests für die 17 beauftragten Fälle; gesamte Suite, Typprüfung, Eigenschaftstests und Leistungsmessung ausgeführt.
3. Architektur- und Security-Prüfung (modellintern, lesend) ohne kritische oder hohe Befunde.
