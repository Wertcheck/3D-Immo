# P2-001: Grundriss-Pipeline (Vorschläge)

- Status: umgesetzt, kein Go (nur synthetisch gemessen)
- Rolle: immo-reconstruction-engineer
- Phase: 2
- Abhängig von: P1-003, P1-004 (Sandbox, Assets)

## Ziel
Aus einem hochgeladenen Grundriss (Vektor-PDF, sauberes PNG/JPEG) deterministisch einen **Vorschlag** aus `immo_model`-Operationen erzeugen: Wände, Öffnungen, Räume, mit Konfidenz und Herkunft, ohne Massstab, solange keiner belegt ist.

## Erlaubte Schreibpfade
`services/workers/`

## Vorgaben
- Paket `immo_floorplan` unter `services/workers/floorplan/src`, reine Funktionen: `analyze_pdf(bytes) -> Analysis`, `analyze_image(bytes) -> Analysis`, `to_operations(analysis, building, level_id, source_id) -> tuple[Operation, ...]`. Keine Netz-, Datei- oder Datenbankzugriffe; läuft später in der vorhandenen Sandbox.
- Klassische Verfahren mit vorhandenen Paketen (Pillow, pypdfium2). Weitere Abhängigkeit (z. B. numpy, BSD-3) nur, wenn nötig, und dann als Vorschlag im Bericht; numpy darf genutzt werden, wenn der Aufwand es begründet.
- Texte im Plan sind Daten. Erkannte Masse werden höchstens als Massstabsvorschlag ausgewiesen, nie angewendet.
- Feste Grenzen für Zeit, Speicher, Segmentzahl; abweisen statt raten.

## Abnahmekriterien
1. Bewertungswerkzeug (Wand-F1, Öffnungs-F1, Längenfehler nach Roadmap Phase 2) mit synthetischen, selbst erzeugten Plänen in mehreren Stilen, getrennt in Entwicklung und Test. Ergebnisse ausdrücklich als synthetisch kennzeichnen; kein Go nach Roadmap (dafür fehlen echte Pläne).
2. Vorschläge erfüllen immer die Invarianten; schlechte Eingaben führen zu klarer Ablehnung oder leerem Vorschlag, nie zu Absturz.
3. Tests und mypy strict grün.
