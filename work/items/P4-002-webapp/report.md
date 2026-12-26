# Bericht P4-002 (2026-12-25)

Umgesetzt (Autor: immo-web-engineer): Verwaltung, 2D-Editor, 3D-Ansicht und Rundgang, Einrichtung, Exporte, Freigaben, öffentliche Ansicht. Geprüft: `tsc`, 72 Unit-Tests, E2E 19 bestanden gegen die echte API (3 übersprungen), 21 gegen den Testserver, Desktop und 360 px.
- Bildrate nur in Software gemessen (11 bis 33 B/s); NFR-02 ist hier verfehlt und auf einem Laptop mit Grafik offen.
- Kein Anmeldeanbieter (Q-09); kein Test mit echtem Screenreader oder Touchgerät.
- Offen: Stühle unter Tischen zeichnen, Freigabetitel, Hinweis auf beendete Freigaben, gekürzte Öffnungen.

## Nachtrag (2026-12-25)
Umgesetzt: Stühle unter Tischen, eigene Freigabetitel, Hinweise auf beendete Links, Öffnungen wie in `packages/geometry` (1500 Zufallspläne ohne Abweichung, laut Autor), Grundriss-Erkennung mit bewusster Übernahme. Geprüft durch den Autor: 101 Unit-Tests, E2E 33 gegen den Testserver, 25 gegen die echte API; die Erkennung bisher nur gegen den Testserver. Getrennte QA: ausstehend.

## Getrennte QA (2026-12-25, modellintern): Gate verweigert
Der Kernweg läuft vollständig gegen die echte API (E2E 25 bestanden, 9 übersprungen); vitest mit Testserver 101 bestanden. 2 hohe Befunde: stiller Verlust ungespeicherter Änderungen beim Verlassen (H-1), Selbstkonflikte bei schneller Bedienung der Einrichtung (H-2). Dazu 8 mittlere und mehrere niedrige. Behebung in P4-004.
