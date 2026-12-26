# Bericht P4-004 (2026-12-25, laufend)

## Plattform (Autor: immo-platform-engineer)
- **Umgesetzt:** Variantenverlauf mit Rückgängig, Wiederherstellen und Umbenennen; Analyse abbrechen; Teilübernahme ohne Öffnungen oder Räume; `Idempotency-Key`; JWKS-Rotation; Lockdatei mit Prüfsummen; Lint, Lizenzprüfung, Importgrenzen- und Vertragstest; Security N-1, N-2, N-4. N-3: Beispielkonfiguration `infra/web/nginx.conf.example`, **ungetestet**.
- **Geprüft vom Lead im zusammengeführten Stand:** API, `infra/ci` und `tests` zusammen 584 bestanden; mypy 63 Dateien, Secret-Scan, Fundament und Lizenzprüfung ohne Befund.
- **Offen:** Der CI-Workflow lief nie auf GitHub; Identity-Provider offen (Q-09); keine Suche nach bekannten Schwachstellen.

## Web (Autor: immo-web-engineer, Zahlen laut Autor)
- H-1, H-2 und die Konfidenzanzeige behoben, ebenso M-1 bis M-8 und die niedrigen Befunde; 14 Abläufe am alten Stand rot, jetzt grün.
- vitest 276 bestanden, 6 übersprungen; E2E Testserver 74 bestanden; echte API 35 (Desktop) und 31 (Handygrösse) bestanden.
- Gemeinsame Referenz: 80 Pläne und 139 Katalogstücke, `apps/web/tools/reference.py --check`.
- P2-003 in der Oberfläche: Rückfragen und Hinweise zu früher Gelöschtem, Folgen vor dem Entfernen, Rückgängig nach dem Neuladen; vitest jetzt 359 bestanden, E2E Testserver 86, echte API 68. Die Konfliktabläufe laufen nur am Testserver.
- **Grenzen:** Bildrate (NFR-02) und Screenreader ungeprüft; Abbruch der Erkennung nur am Testserver geprüft.

## Security-Prüfung Plattform und Web (2026-12-25, modellintern, nur lesend): kein Veto
Frühere N-1, N-2, N-4 behoben, N-3 nur als ungetestete Vorlage. Das begrenzte Veto zu H-1 war nicht Gegenstand und gilt weiter. Neu: M-1 (mittel) wartende Änderungen werden nach dem Abmelden unter der nächsten Person gespeichert; L-1 Erneuerung hebt Abmelden auf; L-2 Kalibrieren verlängert das Zeitlimit für beliebige Operationen; L-3 Schlüsselrückzug wirkt bis zu 24 h verspätet; L-4 Idempotenzschlüssel ohne Mengengrenze; L-5 nginx-Beispiel ohne ablehnenden Standardserver. Behebung beauftragt.
Behoben laut Autoren (2026-12-25): M-1, L-1 (Web: vitest 365, E2E Testserver 90 bestanden); L-2 bis L-5 (API-Suite 542 bestanden; `CalibrateScale` nur noch als einzige Operation, eigene Rechenplätze). nginx-Vorlage weiter ungetestet. Nachprüfung ausstehend.

## Gebäudemodell (Autor: immo-geometry-engineer)
- `DeleteLevel` mit ausdrücklicher Bestätigung für Bestätigtes; Entscheidung in ADR-0014.
- Übernahme beschleunigt: 121 Knoten/30 Löschungen 14,5 s auf 2,1 bis 3,6 s; 336/50 von 122,7 s (unter Last) auf 15,2 bis 21,0 s. 720 Zufallsläufe alt gegen neu identisch (laut Autor).
- **Grenze:** Nach Löschen einer kalibrierten Etage und Kalibrieren einer neuen im Mittel 5,8 Rückfragen je Lauf (synthetisch).

## Zusammengeführter Stand, geprüft vom Lead (2026-12-25)
building-model 894, geometry/interior/floorplan 254, API/infra/Guard 598 bestanden; vitest 365 bestanden, 6 übersprungen; mypy 65 Dateien, ruff, Lizenzen, Secret-Scan, Fundament und Browser-Referenz ohne Befund. Neu durch die ganze API getestet: Etage verwerfen und denselben Plan erneut übernehmen. Getrennte Nachprüfungen (Security, Architektur, QA) laufen.

## Architektur-Nachprüfung (2026-12-25, modellintern, nur lesend): PASS WITH FINDINGS
0 kritisch, 0 hoch, 4 mittel, 10 niedrig; H1 der ersten Prüfung behoben. Vom Lead danach behoben: Testserver angeglichen, Modellvertrag, Nachträge zu ADR 0001, 0005, 0006, 0007, 0014, Q-13, README, Roadmap. **Offen:** Browservertrag läuft nicht in der CI; Tischbeine im Export; GLB-Nachbearbeitung in der API (`designing.py`) sollte ein Parameter von `building_glb` werden; Annahme der ADRs durch den Nutzer.

## QA-Abnahme (2026-12-25, getrennt, modellintern): PASS WITH FINDINGS
Stand vor P2-004. 0 kritisch, 0 hoch, 2 mittel, 7 niedrig; H-1, H-2 und M-1 bis M-8 der vorigen QA behoben.
- pytest 1746, vitest mit Testserver 371, E2E echte API 72 (22 übersprungen), E2E Testserver 90 (4 übersprungen) bestanden.
- p95 an der Referenzwohnung: laden 12 ms, Operation 26 ms, Liste 9 ms, Varianten-Operation 96 ms (ein Rechner, kein Lasttest).
- **N-1 (mittel):** Teilen einer Wand beim Zeichnen gilt als Löschung und führt zu falschen Rückfragen; Behebung mit `SplitWall` (P2-004). **N-2 (mittel):** erste Rückfrage nach "Zum Grundriss" schliesst sich selbst. N-3 bis N-9 niedrig. Behebung beauftragt.
- Nicht geprüft: Bildrate auf echter Grafikkarte, Screenreader, Touchgerät, andere Browser, echte Grundrisse.

### Nachtrag 2026-12-26: Behebung der QA-Befunde
N-1 bis N-9 vom immo-web-engineer behoben; N-1 bis N-8 mit am alten Stand rotem E2E-Ablauf, N-9 nur per Sichtprüfung. Eigene Zahlen des Agenten: vitest 448 (6 übersprungen, mit Testserver bestanden), E2E Testserver 110 (4 übersprungen), E2E echte API 86 (28 übersprungen).
Grenzen: ungültige, nicht bestätigte Eingaben gehen bei Browser-Zurück weiter ohne Meldung verloren; Gebäude, die vor `SplitWall` gezeichnet wurden, behalten alte Löschvermerke. Keine erneute getrennte QA dieser Behebung.

### Schlussprüfung (2026-12-26, vom Lead ausgeführt, modellintern)
pytest 1873 und 307 Untertests; mypy 68 Dateien; ruff, Lizenzen, Secret-Scan, Fundament, Referenzabgleich ohne Befund; vitest 448 (6 übersprungen); E2E Testserver 110 (4 übersprungen), E2E echte API 86 (28 übersprungen), kein 500 im Protokoll; Produktions-Build ok. Keine unabhängige Freigabe, keine Produktionsfreigabe.

### Nachtrag 2026-12-26 (P4-005)
Die Angabe, die 6 übersprungenen vitest-Fälle hätten "mit Testserver bestanden", gilt nicht verlässlich: `rules.test.ts` war in 5 von 16 Läufen rot. Siehe `work/items/P4-005-release-pruefung/report.md`.
