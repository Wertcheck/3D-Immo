# P1-003: Stille Rückkehr gelöschter Elemente schliessen

- Status: umgesetzt, QA-Befunde behoben
- Rolle: immo-geometry-engineer
- Phase: 1
- Abhängig von: P1-002 (Commit cc6036c)

## Ziel
Die drei in P1-002 (Nachtrag 2026-12-25) belegten Lücken schliessen und die letzte Korrektur mit Tests absichern.

## Erlaubte Schreibpfade
`packages/building-model/`. Danach im selben Auftrag P4-001: `packages/geometry/`.

## Nicht-Ziele
Neue Identitätsstrategie, API. Dokumente unter `docs/` und `work/` schreibt der Lead (Textvorschläge im Bericht).

## Abnahmekriterien
1. Freistehendes auf anderer Etage bis 2 m versetzt, Typwechsel mit Versatz bis 2 m, und eine Fläche, die als Wand oder Öffnung auf einer ihrer Kanten erscheint (gleiche Stelle und versetzter/gedrehter Lauf), werden Konflikte. Tests vor der Korrektur rot.
2. Kein pauschaler Konflikt: Fehlalarme mit den vorhandenen Messungen (P1-002-Bericht: 16 von 1036, höchstens 6 je Grundriss) vorher und nachher gemessen; Verschlechterung begründet.
3. Die zehn überlebenden Mutationen aus dem P1-002-Nachtrag werden von Tests bemerkt.
4. L-Formen: echte Aussenkanten gelten als passende Länge. Spiegelung und geteilte Wand als Grenze in Tests festgehalten.
5. Ganze Suite, mypy strict und `IMMO_PROPERTY_EXAMPLES=10000` grün.
