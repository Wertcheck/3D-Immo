---
name: immo-web-3d
description: 'React/TypeScript und Three.js: Editorzustand, Rendering-Budget, responsive Bedienung. Laden bei Arbeit in apps/web/.'
---

# immo-web-3d

## Zweck

Editierbarer, flüssiger Editor ohne zweite Geometriewahrheit.

## Eingaben

- UI-Anforderung, API-Vertrag, Referenzszene

## Arbeitsanweisungen

1. Szene ist Ableitung des Modells: Bearbeitung erzeugt Modelloperationen, nie direkte Mesh-Änderung als Wahrheit.
2. Server-, Editor- und Ansichtszustand trennen; Undo/Redo über Operationen.
3. Budget: Draw Calls und Dreiecke messen, Instancing, LOD, Ressourcen explizit freigeben, Rendern bei Bedarf.
4. 2D-Plan als eigene Ansicht auf dasselbe Modell. Konfidenz und Unsicherheit sichtbar machen, nicht nur per Farbe.
5. Ab 360 px Breite prüfen; Touch-Ziele und Tastaturbedienung für 2D und Formulare.

## Ergebnisse

- Komponente mit Tests; Screenshot und Messwerte bei Darstellungsänderungen

## Qualitätskriterien

- NFR-02 auf Referenzszene gemessen, sobald vorhanden
- Keine Speicherlecks beim Szenenwechsel

## Zugeordnete Agenten

- immo-web-engineer

## Abhängigkeiten

- immo-building-model

## Grenzen

- Keine Backend-Logik, keine Platzierungsregeln im Client als alleinige Prüfung
