# Bericht P4-006: Backup, Wiederherstellung und Datenintegrität (2026-12-26)

- Rolle: Lead; Prüfungen getrennt und nur lesend durch `immo-architecture-reviewer`, `immo-security-reviewer`, `immo-qa-engineer`
- Status: umgesetzt und geprüft, nicht committet
- Ausgangszustand: HEAD `dec1eeb` (Spitze von `origin/ccr-bc837712-gba0od`, Arbeitsbaum ohne eigenen Branch), sauber

Alle Prüfungen sind **modellintern** und keine unabhängige externe Freigabe. Die Prüfrollen lasen Code; Tests liefen beim Lead und bei QA.

## Ursachen
1. Das Löschjournal lag in derselben Datenbank und wurde mit zurückgesetzt.
2. Dateiablage und Datenbank wurden nicht als ein Stand gesichert.
3. Löschvermerke eines Gebäudes standen nur in seiner neuesten Revision.
4. Löschungen von Möbeln, Leuchten, Oberflächen, Etagen und Quellen waren nicht belegt.
5. Beendete Freigaben, entfernte Mitglieder und herabgesetzte Rollen wären zurückgekommen.
6. Es gab kein Verfahren zur Wiederherstellung.

## Umgesetzt
Verfahren, Bedienung und Grenzen: [BACKUP_RESTORE.md](../../../docs/architecture/BACKUP_RESTORE.md), [infra/README.md](../../../infra/README.md#backup-und-wiederherstellung). Entscheidung: [ADR-0017](../../../docs/adr/0017-deletion-journal-and-restore.md), **vorgeschlagen, nicht angenommen**.

- Journal ausserhalb der Datenbank, nur anhängend, verkettet. Eine Löschung gilt erst als bestätigt, wenn sie dort steht.
- Backup: ein verschlüsselter, geprüfter Stand aus Datenbank und Dateien; manuell und zeitgesteuert.
- Wiederherstellung: Trockenlauf als Vorgabe; Laden in eine Zwischendatenbank, Journal anwenden, prüfen, heutigen Stand sichern, umschalten.
- Regel: Jedes Verschwinden eines Teils ist eine Löschung, jede Rückkehr wird vermerkt, das letzte Ereignis zählt.

## Fälle des Auftrags
Jeder Test legt echte Backup-Dateien an und stellt sie in einer eigenen PostgreSQL-Instanz über das Kommandozeilenwerkzeug wieder her (`services/api/tests/test_backup_restore.py`).

| Nr. | Fall | Test (Auswahl) | Ergebnis |
|---|---|---|---|
| 1, 2, 9, 19 | vollständig sichern und herstellen, Originale, Bezug Modell und Einrichtung | `test_complete_backup_and_restore`, `test_fresh_machine` | bestanden |
| 3 | Projekt vorher gelöscht | `test_deleted_before_the_backup` | bestanden |
| 4, 5, 6 | Projekt, Gebäude und anderes danach gelöscht | `test_deleted_after_the_backup_stays_deleted` | bestanden |
| 7 | Bauteil | `test_deleted_model_objects_stay_deleted` | bestanden |
| 8 | Möbel | `test_deleted_furniture_stays_deleted` | bestanden |
| 10, 11, 12, 13 | beschädigt, manipuliert, unverträgliches Schema, unvollständig | `test_damaged_files_are_refused`, `test_wrong_content_is_refused` | bestanden |
| 14 | unterbrochen | `test_interrupted_restore` | bestanden |
| 15 | wiederholt | `test_repeated_restore_is_stable` | bestanden |
| 16, 17 | Änderung und Löschung währenddessen | `test_changes_during_the_backup`, `test_deletion_during_the_backup`, `test_change_during_a_restore_stops_it` | bestanden |
| 18 | einzelnes Projekt | `test_restore_of_a_single_project` | bestanden |
| 20 | keine ungewollte Rückkehr | Undo, Redo, Teilen, Ersetzen, `--revive`, alle Tests mit `lost` (Datenbank verloren) | bestanden |

## Prüfläufe am Endstand (Lead)
| Prüfung | Ergebnis |
|---|---|
| Backup und Wiederherstellung | 93 bestanden |
| API übrige, `infra`, `tests` | 169 und 446 bestanden, 307 Untertests |
| Pakete und Worker | 1258 bestanden |
| Web (vitest) | 448 bestanden, 6 übersprungen |
| mypy, ruff, tsc, Lizenzen, Secret-Scan, Fundament, Browser-Referenz, `git diff --check` | ohne Befund |
| Zufallsfolgen | 77 Folgen, 239 echte Wiederherstellungen, 15 Abbrüche mit Nennung, keine ungenannte Rückkehr |
| QA-Proben, vom Lead wiederholt | 26 bestanden, 1 übersprungen |

Vor der letzten kleinen Änderung (eine Bedingung bei `--revive level:` in `restoring.py`, nur im Werkzeug) gelaufen und danach nicht wiederholt:

| Prüfung | Ergebnis |
|---|---|
| E2E Testserver | 110 bestanden, 4 übersprungen |
| E2E echte API, Backups im laufenden Betrieb | 86 bestanden, 28 übersprungen |
| Danach echte Wiederherstellung und zurück | beide erfolgreich; ein nach dem Backup gelöschtes Gebäude und eine Etage blieben weg; Journal mit 1452 Einträgen unversehrt |
| SIGKILL zu zufälligen Zeiten (5 min) | kein gemischter Stand |

Ein E2E-Test (`befunde2.spec.cjs`, N-1) scheiterte zuvor zeitabhängig, weil sein Selektor zwei gleichlautende Anzeigen traf. Selektor eindeutig gemacht, danach 24 von 24 und der ganze Lauf grün.

## Verlauf der Prüfungen (ursprüngliche Urteile)
| Runde | Architektur | Security | QA |
|---|---|---|---|
| 1 | FAIL (4 hoch) | **Veto** (Mitgliedsschlüssel ohne Organisation) | FAIL (1 hoch) |
| 2 | FAIL (2 hoch) | kein Veto | FAIL (2 hoch) |
| 3 | FAIL (1 hoch) | kein Veto | |
| 4 | FAIL (2 hoch) | | |
| 5 | PASS WITH FINDINGS | | |
| 6 | FAIL (Rückholung, Etageninhalt, Teilen) | kein Veto | |
| 7 | FAIL (gelöschte ID nach Wiederherstellung neu vergeben) | kein Veto | |
| Schluss | **PASS WITH FINDINGS** | **kein Veto** | **PASS WITH FINDINGS** |

Nach Runde 5 fand QA weitere Rückwege. Statt weiterer Einzelfälle gilt seitdem die einfache Regel oben. Alle hohen Befunde sind behoben und mit Tests belegt, die am jeweils früheren Stand fehlschlugen.

Nach den Schlussurteilen behoben: QA-Befund A (Rückkehr nach einem Backup von dazwischen wird jetzt genannt), Architektur T1 bis T3 und U1. U1 hat keine Prüfrolle mehr gegengelesen; belegt durch Test und Zufallsfolgen.

## Offen
- Vor öffentlichem Betrieb: Umfang des Journals je Mandant und Aufwand sehr vieler Teilungen begrenzen (Security F1, F2: niedrig privat, mittel öffentlich).
- Schlüssel, Journal und Backups liegen zunächst auf demselben Rechner. Die Kopie an einen zweiten Ort macht der Betreiber.
- Herkunftseinträge aus früheren Zwischenständen dieser Entwicklung sind nicht lesbar; betrifft nur lokale Entwicklungsdaten.
- Testlücken (überlebende Mutationen ohne bekannte Wirkung): R17, C3, D5, N9.
- Weitere Grenzen: BACKUP_RESTORE.md.

## Nicht geprüft
Echter Stromausfall, volle Festplatte, grosse Datenmengen, Anheben eines Backups mit älterem Schema auf ein künftiges, externe Prüfung, GitHub-CI auf diesem Stand (nicht gepusht).

## Offene Entscheidungen
ADR-0017 annehmen; Commit und Push.
