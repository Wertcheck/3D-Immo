# ADR-0004: Ganzzahl-Millimeter, Z-up

- Status: Angenommen
- Datum: 2026-12-24

## Kontext

Fließkomma-Toleranzen und unterschiedliche Achsenkonventionen erzeugen schwer auffindbare Fehler.

## Entscheidung

Autorierte Längen als Ganzzahl-Millimeter, rechtshändig, Z-up; Umrechnung nur in Adaptern.

## Alternativen

- Meter als Double: üblich, aber nicht deterministisch vergleichbar
- Y-up wie im Renderer: bindet die Domäne an die Darstellung

## Konsequenzen

Rundung beim Import ist zu dokumentieren.

## Neu bewerten, wenn

Submillimeter-Genauigkeit wird gebraucht.
