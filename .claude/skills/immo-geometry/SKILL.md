---
name: immo-geometry
description: '2D/3D-Geometrie: Toleranzen, Topologie, Raumableitung, Meshing. Laden bei Geometriealgorithmen oder Geometriefehlern.'
---

# immo-geometry

## Zweck

Robuste, deterministische Geometrie.

## Eingaben

- Modellausschnitt, Fehlerfall oder Algorithmusziel

## Arbeitsanweisungen

1. Toleranzen zentral definieren (Startwert: Knotenfang 5 mm, Winkel 0,5 Grad); keine verstreuten Epsilon.
2. Exakte Ganzzahl-Prädikate für Orientierung und Schnitt, Fließkomma nur für abgeleitete Werte.
3. Räume aus dem planaren Wandgraphen ableiten; T-Stöße, offene Züge, Inseln und Nullflächen als Testfälle führen.
4. Bibliotheken vor Eigenbau prüfen (z. B. Shapely/GEOS, Clipper2) und Lizenz prüfen.
5. Property-basierte Tests für Invarianten; jeden Fehlerfall als Fixture festhalten.

## Ergebnisse

- Algorithmus mit Testfällen und dokumentierten Grenzen

## Qualitätskriterien

- Gleiche Eingabe ergibt gleiche Ausgabe
- Degenerierte Eingaben werden abgewiesen statt still repariert

## Zugeordnete Agenten

- immo-geometry-engineer

## Abhängigkeiten

- immo-building-model
- immo-dependency-license

## Grenzen

- Keine Bildanalyse, kein Rendering
