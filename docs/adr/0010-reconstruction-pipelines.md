# ADR-0010: Austauschbare Rekonstruktionspipelines; Verfahren offen

- Status: Offen (Evaluierung)
- Datum: 2026-12-24

## Kontext

Genauigkeit auf Innenräumen und Lizenzen der Kandidaten sind ungeklärt.

## Entscheidung

Gemeinsamer Pipeline-Vertrag jetzt; Auswahl von Verfahren und Gewichten erst nach Benchmark in Phase 0.

## Alternativen

- Jetzt auf COLMAP festlegen: bekannt, aber schwach bei texturarmen Räumen und wenigen Bildern
- Jetzt auf ein Feed-forward-Modell festlegen: Maßgenauigkeit unbelegt, Lizenzlage je Gewicht
- Externer Rekonstruktionsdienst: schnell, Datenschutz und Kosten offen

## Konsequenzen

Phase 0 braucht Testdaten mit Ground Truth und eine GPU.

## Neu bewerten, wenn

Benchmarkbericht liegt vor.
