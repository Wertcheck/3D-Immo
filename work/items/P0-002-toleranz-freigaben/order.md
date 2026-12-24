# P0-002: Video-Toleranz und Quellvideo in Freigaben

- Status: in-review, wartet auf Entscheidung
- Rolle: immo-lead-architect
- Phase: 0
- Abhängig von: P0-001

## Ausgangszustand
Branch `ccr-bc837712-gba0od`, kein Commit, leere Diffs, 90 ungetrackte, 0 ignorierte, 0 gelöschte Dateien.

## Ziel
1. Widersprüchliche Video-Wandtoleranz in der Roadmap (100 mm / 250 mm) beheben.
2. Regeln: Freigabelinks geben das Quellvideo nicht frei; eine Freigabe des Quellvideos ist ein separater, ausdrücklich autorisierter Vorgang.

## Erlaubte Schreibpfade
`docs/`, `work/items/P0-002-toleranz-freigaben/`

## Nicht-Ziele
Keine Produktfunktionen, keine neuen Tests, keine anderen offenen Befunde, keine Änderung an `.claude/`, kein Commit, kein Push.

## Abnahmekriterien
1. Jede Video-Wandtoleranz verweist auf denselben Wert; er ist als Ziel-, nicht als Messwert erkennbar.
2. Anforderungen, Datenschutz, Architektur und Roadmap unterscheiden Original-Upload, bereinigtes Quellvideo, abgeleitete Inhalte und Freigabelink gleichlautend.
3. Indirekte Zugriffswege (Speicherpfade, Metadaten, Exporte) sind ausgeschlossen.
4. Architektur- und Security-Prüfung ohne kritische, hohe oder mittlere Befunde.
