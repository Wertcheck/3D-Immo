# ADR-0016: Geometrieableitung im Browser zusätzlich zum Server

- Status: Vorgeschlagen
- Datum: 2026-12-25

## Kontext

Editor und 3D-Ansicht brauchen Umrisse, Flächen und Netze ohne Rundreise zum Server; Exporte und Freigaben entstehen auf dem Server. Die Ableitungsregeln gibt es daher zweimal: `packages/geometry` (Python) und `apps/web/src/model` (TypeScript).

## Entscheidung

Beide Fassungen bleiben. Massgeblich ist Python; der Browser zeigt nur an und prüft vor, das Building Model entscheidet auf dem Server. Gemeinsame, aus Python erzeugte Referenzdateien werden in beiden Testläufen geprüft.

## Alternativen

- Nur Server: jede Mausbewegung bräuchte eine Anfrage
- Python im Browser (WebAssembly): grosse Auslieferung, langsamer Start

## Konsequenzen

Regeländerungen betreffen zwei Stellen; die Referenzdateien machen Abweichungen sichtbar.

## Neu bewerten, wenn

Eine dritte Fassung (native Apps) entsteht; dann gemeinsame Bibliothek prüfen.
