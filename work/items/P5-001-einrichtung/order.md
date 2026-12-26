# P5-001: Einrichtungs-Engine

- Status: umgesetzt, QA-Befunde behoben
- Rolle: immo-interior-engineer
- Phase: 5, Grundlage für 6
- Abhängig von: `packages/building-model` (Commit cc6036c)

## Ziel
`immo_interior` laut `../P4-001-ableitungen/contract.md` und `docs/architecture/INTERIOR_DESIGN_ARCHITECTURE.md`.

## Erlaubte Schreibpfade
`packages/interior-engine/`

## Nicht-Ziele
Reale Produkte, Bildgenerierung, Anbindung eines LLM-Anbieters (nur Adapterschnittstelle).

## Abnahmekriterien
1. Mindestens 100 parametrische Katalogobjekte und 50 Materialien (Farbe, Rauheit, Metallanteil; ohne Fremdtexturen), selbst erstellt, Lizenz je Eintrag; generische Preisspannen als Beispielwerte gekennzeichnet.
2. Harte Regeln: Kollision (auch feste Einbauten), innerhalb des Raums, Türschwenkbereich. Weiche: Durchgang 700 mm, Fenster verstellt, Budget. 0 angenommene harte Verstöße in Property-Tests.
3. `locked` bleibt durch Autor `assistant` unberührt; Building-Model-Hash unverändert.
4. Unkalibrierte Etage: Platzierung und Budget gesperrt.
5. `suggest` liefert für übliche Räume (Wohnen, Schlafen, Arbeiten, Essen, Kind, Bad, Küche) nur regelkonforme Vorschläge, auch bei feindlichen Eingabetexten.
6. Rechenaufwand begrenzt (Objekte je Variante, Eckenzahl); mypy strict, Tests grün, keine Fremdabhängigkeit ausser den vorhandenen.
