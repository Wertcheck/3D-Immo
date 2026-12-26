# ADR-0015: Einfrieren und Migration der Modellschemas

- Status: Vorgeschlagen
- Datum: 2026-12-25

## Kontext

`schemaVersion` steht auf `1.0`, das Schema wächst aber noch (`Sighting.edges`, Grund `on_edge`). Gespeicherte Revisionen müssen lesbar bleiben.

## Entscheidung

Bis zum ersten Betrieb mit echten Daten sind nur **additive** Änderungen mit Standardwert erlaubt; die Version bleibt `1.0`. Mit dem ersten echten Datenbestand wird `1.0` eingefroren: Additive Änderungen erhöhen die Nebenversion, alle anderen die Hauptversion mit Migrationsfunktion und Test an gespeicherten Beispielen. Gleiches gilt für das Schema der Einrichtungsvarianten.

## Alternativen

- Version bei jeder Änderung erhöhen: genauer, erzeugt vor dem Betrieb Versionen ohne Daten

## Konsequenzen

Vermerke ohne die neuen Felder haben schwächeren Schutz (kein Kantenvergleich); im Betrieb gibt es solche Daten nicht.

## Neu bewerten, wenn

Erste echte Kundendaten gespeichert werden.
