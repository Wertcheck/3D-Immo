# P4-001: Abgeleitete Geometrie und Exporte

- Status: umgesetzt, QA-Befunde behoben
- Rolle: immo-geometry-engineer
- Phase: 4 (Grundlage für 2D- und 3D-Ansicht)
- Abhängig von: P1-003

## Ziel
`immo_geometry` laut `contract.md`.

## Erlaubte Schreibpfade
`packages/geometry/`

## Abnahmekriterien
1. Wände mit Tür- und Fensterausschnitten; Mesh je Wand geschlossen, keine negativen Dreiecke; Wandstärke berücksichtigt, Ecken ohne Lücken (dokumentierte Näherung erlaubt).
2. GLB wird in einem Test strukturell gelesen (Header, Accessor-Grenzen, Metermassstab); SVG ist wohlgeformt, Schadnamen maskiert; PDF beginnt/endet gültig und nennt den Hinweis.
3. Unkalibriert: GLB gesperrt, Plan ohne Masse.
4. Keine Fremdabhängigkeit ausser den vorhandenen.
