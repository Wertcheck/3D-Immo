# Bericht P4-005 (2026-12-26)

Alle Prüfungen modellintern, getrennt vom Umsetzer. **Keine unabhängige externe Prüfung, keine Produktionsfreigabe.**

## Gegenstand
Basis `cc6036c` = Remote-Stand von `ccr-bc837712-gba0od`. 271 Dateien, per Prüfsumme über alle drei Prüfungen unverändert.

## Ergebnisse
| Prüfung | Ergebnis |
|---|---|
| Architektur | PASS WITH FINDINGS: 0 kritisch, 0 hoch, 4 mittel, 8 niedrig |
| Security | kein Veto gegen Commit; **Veto gegen Produktivbetrieb** (2 hoch); 6 mittel, 9 niedrig |
| QA | PASS WITH FINDINGS: 0 kritisch, 0 hoch, 3 mittel, 5 niedrig |

QA-Läufe am 2026-12-26: pytest 1873 (API 560, Building Model 1004, übrige 309) und 307 Teiltests; vitest 448 (6 übersprungen); E2E Testserver 110 (4 übersprungen); E2E echte API 86 (28 übersprungen); tsc, mypy, ruff, Lizenzen, Secret-Scan, Fundament, Referenzabgleich, `git diff --check` ohne Befund. Browsertests mit vorhandenem Testbuild (kein Build erlaubt). **Rot:** `rules.test.ts` mit `IMMO_STUB` in 5 von 16 Läufen; die CI überspringt ihn.

## Hoch: sperrt den Produktivbetrieb
- **P-1:** Nach dem Einspielen eines Backups sind gelöschte Daten wieder da, das Löschjournal liegt in derselben Datenbank. Kontolöschung und Auditfristen fehlen.
- **P-2:** Kein Anmeldeanbieter, keine Verschlüsselung at rest, keine Backups, kein Secret-Store, keine Überwachung, keine externe Prüfung.

## Mittel
1. Über 10 MB Konfliktständen ist ein Gebäude dauerhaft eingeschränkt (Übernahme, Kalibrieren, `DeleteLevel`, `SplitWall`); Lösen hilft nicht. Hochgerechnet 58 Übernahmen mit je 94 Konflikten. Auflage vor `IMMO_FLOORPLAN_PROPOSALS` ausserhalb der Entwicklung.
2. Nach 1000 Revisionen ist jede Änderung samt Undo gesperrt; die App rät unpassend zum Löschen.
3. Wandfarben verschwinden nach `SplitWall` aus der Darstellung, obwohl die App "Nichts geht dabei verloren" sagt; der verwaiste Eintrag ist in der App nicht entfernbar.
4. Testlücke: eingefrorene Löschvermerke beim Teilen (Produkt richtig, Mutation unerkannt).
5. Mitgliedschaft ohne Zustimmung und ohne Selbstaustritt.
6. Verfügbarkeit: Rechenplätze für alle Mandanten gemeinsam, kein Kontingent je Organisation.
7. Audit wächst durch Linkabrufe ohne Frist.
8. Gelöschte Inhalte (z. B. Raumnamen) bleiben in Revisionen, bis das Gebäude gelöscht wird.
9. Neun vorgeschlagene ADRs sind vor ihrer Annahme umgesetzt. Ein Commit gilt nicht als Annahme.
10. ADR-0014 bis 0016 standen in `TECHNOLOGY_DECISIONS.md` unter "Angenommen": berichtigt.

## Bekannte Schwachstellen (Abfrage 2026-12-26)
npm: 112 Pakete ohne Meldung. PyPI: 38 Pakete, ein Treffer, Pillow 13.0.0 (neueste) CVE-2026-137940, nur `ImageMath`. Weder unser Code noch andere Python-Module von Pillow verwenden es: nicht betroffen. Vom Lead geklärt, nicht erneut durch Security. Keine automatische Suche in der CI.

## Mutationen
40 Mutationen, 29 erkannt, 11 überlebt: 4 davon weitgehend gleichwertig, 1 echte Lücke (Nr. 4), 6 kleinere Lücken (Schwellen in `covers_more`, 1-mm-Toleranz, Material beim Teilen, mehrere Etagen, Zeilensperre). Prozentabdeckung nicht gemessen.

## Nicht ausgeführt
Mindestens 100 echte Grundrisse, GPU-Leistung (NFR-02), Screenreader, echte Touchgeräte, Firefox und Safari, Lasttest, GitHub-CI samt Browsertests, externe Security-Prüfung, nginx-Vorlage, Produktions-Build (verboten). Die Wanderkennung ist nicht produktionsreif.

## Während der Prüfung geändert (nur Dokumentation)
`docs/architecture/{TECHNOLOGY_DECISIONS,SYSTEM_ARCHITECTURE,RECONSTRUCTION_ARCHITECTURE,BUILDING_MODEL}.md`, `docs/process/QA_STRATEGY.md`, `services/api/README.md`, Nachträge in den Berichten P2-004 und P4-004, dieser Ordner. Kein Produktcode, kein Test, keine ADR.

Nicht berichtigt: ADR-0005 nennt JSONB, gespeichert wird `text` (ADRs durften nicht umformuliert werden); API-Text "Originals ohne Metadaten" in `assets.py` stimmt für PDF nicht (Codeänderung).

## Nachtrag 2026-12-26: Private-First und Neueinstufung
Der Projektinhaber hat die private Nutzung als aktuelles Ziel festgelegt und die Sicherung auf dem Entwicklungsbranch freigegeben. Die Ergebnisse oben bleiben unverändert. Anforderungen A (privat) und B (öffentlich): `docs/process/DEVELOPMENT_ROADMAP.md`, Private-First-Strategie. Die Neueinstufung stammt vom Lead nach Vorgabe des Projektinhabers, nicht aus einer neuen Security-Prüfung; das Veto gegen den Produktivbetrieb bleibt bestehen.

### P-01: weiter hoch, gilt auch privat, offen
Aus dem Code hergeleitet, nicht mit einem echten Backup nachgestellt (es gibt kein Backup-Verfahren).
- **Löschen heute:** `deletion.py` entfernt Projekt, Gebäude, Datei oder Organisation samt abhängigen Zeilen (Revisionen, Varianten, Hinweise, Freigaben) und danach die Dateien; Misslungenes holt der Aufräumlauf nach. Im laufenden System ist das dauerhaft. Es bleiben Audit und Journal mit IDs und Zeitpunkten.
- **Warum Gelöschtes wiederkehrt:** `deletion_journal`, `object_deletions` und `share_ends` liegen in derselben Datenbank. Ein älteres Backup bringt die Zeilen zurück und nimmt zugleich den Beleg der Löschung weg. Dasselbe gilt für widerrufene Freigaben (bis zu ihrem Ablauf) und entzogene Rechte.
- **Dateien:** Die Ablage liegt ausserhalb der Datenbank. Getrennt gesicherte Stände passen nicht zusammen: Verweise ohne Datei oder Dateien ohne Verweis.
- **Nicht betroffen:** Löschvermerke einzelner Bauteile stehen im Modell jeder Revision; Undo und Wiederherstellen einer Revision legen eine neue an und verlieren keine gesperrten IDs. Ein Backup setzt das Gebäude samt Vermerken gemeinsam zurück.
- **Dauerhaft löschen** heisst deshalb: im System löschen **und** alle Backups von vorher ablaufen lassen oder vernichten. Gelöschte Bauteile und Raumnamen bleiben in alten Revisionen, bis das Gebäude gelöscht wird.
- **Vorschlag:** gemeinsames, verschlüsseltes Backup von Datenbank, Ablage und Schlüsseln; Journal zusätzlich fortlaufend an getrenntem Ort; Wiederherstellung nur als Ablauf mit Anwenden des Journals, Beenden aller Freigaben, Abgleich der Dateien und Protokoll; Aufbewahrungsfrist; Probe als Test.
- Kontolöschung: zurückgestellt, bis Konten anderer Personen verwaltet werden.

### P-02: aufgeteilt
| Maßnahme | Privat | Stand |
|---|---|---|
| Lokale Anmeldung | erforderlich, sofern die Umgebung nicht anderweitig geschützt ist | offen |
| Verschlüsselung gespeicherter Daten | erforderlich oder zu begründen | offen |
| Backup und Wiederherstellung | erforderlich | offen |
| Secret-Verwaltung | ab externen API-Schlüsseln | derzeit nicht ausgelöst |
| Überwachung | lokale Fehlerprotokollierung genügt | teilweise |
| Öffentlicher Anmeldeanbieter, externe Security-Prüfung, öffentliche Mehrmandantensicherheit | zurückgestellt; vor öffentlichem Betrieb zwingend | offen |

### Vorschläge zu ADRs (keine ADR geändert)
- Neue ADR "Betriebsprofil privat": ein Rechner, lokale Anmeldung, Backup-Verfahren, Verhältnis zu ADR-0005, 0007 und 0009.
- ADR-0007: Dateisystem-Ablage für das private Profil ausdrücklich zulassen; S3 erst vor öffentlichem Betrieb.
- ADR-0009: unverändert behalten; die Mandantentrennung kostet privat wenig und hält die Erweiterung offen.
- ADR-0005: Nachtrag, dass Snapshots als `text` statt JSONB gespeichert werden.

## Nachtrag 2026-12-26: CI und P-01
- Die GitHub-CI lief nach dem Push von `dec1eeb` zum ersten Mal, erfolgreich ([Lauf 51921450631](https://github.com/Wertcheck/3D-Immo/actions/runs/51921450631)). Browsertests sind dort nicht enthalten.
- P-01 wird in [P4-006](../P4-006-backup-restore/order.md) bearbeitet; der Stand oben beschreibt den Zustand davor.
