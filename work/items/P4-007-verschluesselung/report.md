# Bericht P4-007: Verschlüsselung der Datenbank und Dateiablage (2026-12-27)

- Rolle: Lead; Prüfungen getrennt durch `immo-architecture-reviewer`, `immo-security-reviewer` (nur lesend) und `immo-qa-engineer`
- Status: umgesetzt und geprüft, nicht committet, nichts gepusht
- Ausgangszustand: Arbeitsbaum `.claude/worktrees/p4-002` ohne eigenen Branch, HEAD `241291c` (Spitze von `origin/ccr-bc837712-gba0od`), sauber

Alle Prüfungen sind **modellintern** und keine unabhängige externe Sicherheitsprüfung.

## Umgesetzt
Schutzumfang, Bedrohungsmodell, Schlüssel, Umstellung und Grenzen: [ENCRYPTION.md](../../../docs/architecture/ENCRYPTION.md). Entscheidung mit Alternativen: [ADR-0018](../../../docs/adr/0018-encryption-at-rest.md), **vorgeschlagen, nicht angenommen**.

- Alle Inhalte in PostgreSQL und jede Datei der Ablage sind mit AES-256-GCM verschlüsselt, bevor sie die Anwendung verlassen.
- Schlüsselbund mit Passphrase und Wiederherstellungscode; Wechsel von Passphrase, Datenschlüssel und Backup-Schlüssel.
- Kein Start ohne passenden Schlüssel, mit unverschlüsseltem Bestand oder während einer unfertigen Umstellung.
- Umstellung alter Bestände nur mit Kennung des angezeigten Stands, durch Neuaufbau, Vergleich und Klartextsuche.
- Backup-Format, Löschjournal und ältere Backups gelten unverändert weiter.

**Metadaten** (IDs, Zeiten, Beziehungen, Rollen, Grössen, Indizes darüber) verschlüsselt die Anwendung nicht. Diesen Teil des Auftrags erfüllt nur ein **verschlüsselter Datenträger** (BitLocker, LUKS), den der Betreiber einschaltet.

**Echte Daten wurden nicht umgestellt.** Geprüft wurde an Testbeständen, darunter solche, die die vorige Programmversion selbst angelegt hatte.

## Punkte des Auftrags
Tests in `services/api/tests/test_encryption.py` gegen eine eigene PostgreSQL-Instanz, echte Dateien und Prozesse; Backup-Fälle zusätzlich in `test_backup_restore.py`.

| Nr. | Punkt | Test (Auswahl) | Ergebnis |
|---|---|---|---|
| 1, 2, 3, 15 | nichts Lesbares in Datenbankdateien, Transaktionsprotokoll, Protokollen, Ablage, Vorschauen, Zwischendateien | `test_nothing_readable_on_disk` mit Gegenprobe, `test_every_content_column_is_sealed` | bestanden |
| 4, 5, 16 | Schlüssel fehlt, ist falsch oder beschädigt | `test_missing_or_wrong_key_stops_every_program`, `test_unencrypted_file_or_field_is_never_accepted`, `test_every_connection_checks_the_key` | bestanden |
| 6, 7 | Veränderung, Beschädigung | `test_damage_is_detected_not_served`, `test_file_format_edges` | bestanden |
| 8 | Schlüsselwechsel, auch unterbrochen und gleichzeitig | `test_rotation_…`, `test_parallel_key_commands_never_lose_a_key` | bestanden |
| 9, 10 | Umstellung, Abbruch an jeder Stelle, Fortsetzung | `test_conversion_…`, `test_interrupted_conversion_…`, `test_switch_continues_…`, `test_reset_after_…` | bestanden |
| 11, 13 | Backup, Wiederherstellung, Löschschutz | `test_backup_restore.py`, `test_backup_helps_when_the_stock_is_unreadable` | bestanden |
| 12 | neuer Rechner | `test_restore_on_a_new_machine` | bestanden |
| 14 | Upload, Vorschau, Bearbeitung, Download, Löschen | API-Tests, Browserlauf gegen die echte, verschlüsselte API | bestanden |

## Prüfläufe am Endstand (Lead)
| Prüfung | Ergebnis |
|---|---|
| Verschlüsselung | 45 bestanden |
| Backup und Wiederherstellung | 93 bestanden |
| API übrige | 560 bestanden |
| `infra`, `tests`, Pakete, Worker | 1313 bestanden, 307 Untertests (pytest zusammen 2011, keiner übersprungen) |
| Web (vitest) | 448 bestanden, 6 übersprungen (brauchen den Testserver) |
| mypy (76 Dateien), ruff, tsc, Lizenzen, Secret-Scan, Browser-Referenz, `git diff --check`, Fundament | ohne Befund |
| E2E echte API, verschlüsselter Bestand | 86 bestanden, 28 übersprungen (nur am Testserver, nur Desktop oder nur Handygrösse); kein 500; danach `status --full` ohne Befund, Klartextsuche in 1451 Dateien ohne Treffer |

Ein erster E2E-Lauf scheiterte in 13 Tests am Aufruf (Variable für das Planbild fehlte), nicht am Programm.

Kosten, gemessen: Modell von 5 MB 7 ms verschlüsseln und 5 ms entschlüsseln, Datei von 50 MB 70 ms schreiben, Entsperren 0,3 s.

## Verlauf der Prüfungen (ursprüngliche Urteile)
| Runde | Architektur | Security | QA |
|---|---|---|---|
| 1 | **FAIL** (2 hoch) | **Veto** (2 hoch) | PASS WITH FINDINGS |
| 2 | PASS WITH FINDINGS (4 niedrig) | kein Veto (1 mittel, 3 niedrig) | |
| Schluss | | **kein Veto** (1 mittel, 1 niedrig; Behebung bestätigt) | **PASS WITH FINDINGS** (2 niedrig) |

QA zusätzlich mit eigenen Proben: 28 echte SIGKILL-Abbrüche bei Umstellung und Schlüsselwechsel am Endstand (89 am ersten Stand), kein Verlust, kein Mischzustand; acht eingebaute Fehler, die die ersten Tests nicht bemerkten, werden jetzt alle erkannt.

Hohe Befunde der ersten Runde, alle behoben und getestet: Gleichzeitige Schlüsselbefehle konnten einen Datenschlüssel verlieren; eine neue Passphrase machte frühere Kopien des Schlüsselbunds nicht wertlos; ein beschädigter Wert im heutigen Bestand blockierte die Wiederherstellung.

Die zwei niedrigen Schlussbefunde der QA (Aufräumen nach einer mit älterem Schlüsselbund abgebrochenen Wiederherstellung) sind behoben; Reproduktion der QA und eigener Test bestehen. Beim Gegenlesen fand Security darin einen mittleren Befund (mit einem früheren Backup-Schlüssel und Schreibzugriff auf das Backup-Ziel liess sich das Löschen einer Datenbank auslösen); behoben und getestet. Danach lief pytest noch einmal vollständig; der Browserlauf und vitest liegen vor diesen Änderungen, die nur das Backup-Werkzeug betreffen.

Nach dem Architektururteil behoben und dort nicht noch einmal gegengelesen: dessen vier niedrige Befunde und die Korrekturen zur zweiten Security-Runde. Security hat diese gelesen, Änderungen an Meldungstexten, Doku und zwei Tests danach nicht mehr.

## Offen
- Datenträgerverschlüsselung einschalten und prüfen; ohne sie bleiben Metadaten und Reste gelöschter Dateien lesbar.
- Unter Windows (WSL 2) nie gelaufen. Vor echter Nutzung dort Einrichtung, Backup und Wiederherstellung einmal durchspielen.
- Schlüsselbund, Journal und Backups an einen zweiten Ort kopieren; macht der Betreiber.
- Vertauschte Felder und veränderte Metadaten in der Datenbank werden nicht erkannt.
- Das Dateiformat setzt geprüfte Bausteine zusammen, wurde aber nicht extern geprüft.
- Niedrig (Security): Wer einen früheren Backup-Schlüssel kennt und ins Backup-Ziel schreibt, kann beiseitegelegte Datenbanken (`_restore_`, `_before_`) löschen lassen und das Verbindungslimit verstellen.
- Niedrig (Security, Bibliotheksverhalten vermutet): Ein sehr langer Upload neben einer Wiederherstellung kann übersehen werden, scheitert dann und ist zu wiederholen.
- Weitere Grenzen: ENCRYPTION.md.
## Nicht geprüft
Stromausfall, volle Festplatte, grosse Bestände, Windows und WSL 2, BitLocker, externe Prüfung, GitHub-CI auf diesem Stand (nicht gepusht). E2E gegen den Testserver nicht wiederholt: Die Web-App ist unverändert, und der Testserver benutzt die Verschlüsselung nicht.

## Offene Entscheidungen
ADR-0018 annehmen; Commit und Push; Umstellung vorhandener echter Bestände.
