# Verschlüsselung gespeicherter Daten

Stand 2026-12-27, für die private Nutzung auf einem Rechner. Entscheidung: [ADR-0018](../adr/0018-encryption-at-rest.md), vorgeschlagen. Umsetzung: `services/api/src/immo_api/{sealing,keyring,encryption,storage}.py`, Migration `0008_sealed.sql`. Bedienung: [infra/README.md](../../infra/README.md#verschlüsselung). Prüfstand: `work/items/P4-007-verschluesselung/report.md`.

Grundsatz: **Ohne passenden Schlüssel startet nichts, und nichts wird ersatzweise unverschlüsselt gelesen oder geschrieben.**

## Bedrohungsmodell

| Fall | Schutz |
|---|---|
| Rechner aus, Datenträger gestohlen, Rechner entsorgt | Inhalte unlesbar, solange die Passphrase nicht mit auf dem Datenträger liegt und schwer zu erraten ist. Lesbar bleiben die [Metadaten](#was-im-klartext-bleibt); dagegen hilft nur ein verschlüsselter Datenträger |
| Einzelne Datei der Datenbank, der Ablage, ein Backup oder der Schlüsselbund gelangt nach aussen | Inhalte unlesbar, auch der Schlüsselbund ohne Passphrase. Mit ihm lässt sich die Passphrase ausserhalb des Rechners durchprobieren (scrypt, 128 MiB je Versuch): Ihre Stärke entscheidet |
| Anderer Benutzer desselben Rechners | Dateirechte (nur Besitzer) und Verschlüsselung. Die Entwicklungsumgebung stellt aber **jedem Prozess auf dem Rechner** Tokens aus, solange sie läuft: Er liest dann über die API |
| Laufende Anwendung mit entsperrtem Schlüssel | **Kein Schutz durch Verschlüsselung.** Es gelten Anmeldung, Rollen und Mandantentrennung |
| Kompromittierter Prozess, Administrator, Schadprogramm unter demselben Benutzer | **Kein Schutz.** Schlüssel und Inhalte stehen im Arbeitsspeicher, die Passphrase lässt sich beim Eintippen mitlesen |
| Verändern von Dateien oder Feldern | Wird beim Lesen erkannt (Fehler `storage_damaged`), Dateien auch bei Vertauschung und Kürzung. Eine Datei ohne gültigen Kopf verhindert schon den Start der API ([Beschädigtes](#beschädigtes)). **Nicht erkannt:** vertauschte verschlüsselte Felder innerhalb der Datenbank, veränderte Metadaten wie Rollen, ein als Ganzes zurückgespielter älterer Stand, soweit ihn das Löschjournal nicht aufdeckt |

## Was verschlüsselt ist

| Bestand | Verfahren |
|---|---|
| PostgreSQL: Gebäudemodelle mit allen Revisionen, Einrichtungen mit Verlauf, Analyseergebnisse, Rückfragen, Namen von Organisationen, Projekten, Gebäuden, Dateien, Varianten und Freigaben, Titel, Prüfsumme und technische Angaben der Originale | je Wert AES-256-GCM in der Anwendung. PostgreSQL erhält nur Verschlüsseltes; das gilt damit auch für Transaktionsprotokoll, temporäre Dateien, alte Zeilen und Fehlerprotokolle |
| Kennung einer Person beim Anmeldeanbieter | HMAC-SHA-256 mit eigenem Schlüssel, nicht umkehrbar |
| Dateiablage: Originale, Vorschauen, Dateien von Freigaben, Quarantäne, angefangene Schreibvorgänge | AES-256-GCM in Blöcken von 256 KiB, Schlüssel je Datei abgeleitet und an ihren Namen gebunden |
| Backups | wie bisher in sich verschlüsselt ([BACKUP_RESTORE.md](BACKUP_RESTORE.md)), eigener Schlüssel |
| Schlüsselbund | AES-256-GCM mit zufälligem Hauptschlüssel; dieser ist je einmal mit Passphrase und Wiederherstellungscode verschlüsselt (scrypt) |

Die Datenbank kennt nie einen Schlüssel. Jede `bytea`-Spalte ist ein verschlüsselter Text, und die Umrechnung sitzt in der Datenbankverbindung: Eine einzelne Abfrage kann sie nicht vergessen. Ein Test schreibt fest, welche Textspalten unverschlüsselt sein dürfen.

## Was im Klartext bleibt

- **Datenbank:** IDs, Zeiten, Beziehungen, Rollen, Zustände, Dateityp und Dateigrösse, Länge der Inhalte, Anzahl, Aussteller der Anmeldung, Art der protokollierten Handlung, feste Fehlertexte, Entscheidungen zu Rückfragen, Kennungen von Bauteilen und Etagen (von der Anwendung zufällig vergeben; über die API könnten sie Text enthalten), Prüfsummen mit Schlüssel (HMAC) von Idempotenzschlüsseln und Anfragen, Prüfsummen der zufälligen Freigabe-Tokens.
- **Dateiablage:** Dateinamen (ID der Organisation, Bereich, Zufall), Grösse, Zeit.
- **Löschjournal:** IDs, Art, Zeit und Person als ID, bei Einrichtungen Artikel und Material aus dem Katalog. Es ist gegen Veränderung gesichert, nicht verschlüsselt. Ebenso `history.jsonl` und Kennung und Zeit im Kopf eines Backups.
- **Ausserhalb der Anwendung:** Arbeitsspeicher, Auslagerungsdatei, Ruhezustand; exportierte und heruntergeladene Dateien; Zwischenspeicher des Browsers; Vorschauen anderer Programme. Die Anwendung selbst legt keine temporären Dateien mit Inhalten an; die Sandbox bekommt Uploads über Pipes.
- Schlüssel des Token-Ausstellers in `infra/dev`: Er öffnet keine gespeicherten Daten.

**Deshalb zusätzlich den Datenträger verschlüsseln** (Windows: BitLocker oder Geräteverschlüsselung; Linux: LUKS). Die Anwendung kann das weder herstellen noch zuverlässig prüfen.

## Schlüssel

Alle Schlüssel liegen in einer Datei, dem Schlüsselbund (`IMMO_KEYRING_FILE`, Rechte 0600), ausserhalb von Ablage und Backups.

| Schlüssel | Zweck | Wechsel |
|---|---|---|
| Hauptschlüssel | verschlüsselt den Bund selbst | bei jeder neuen Passphrase und jedem neuen Code |
| Datenschlüssel | Datenbank und Ablage | `rotate` |
| Backup-Schlüssel | neue Backups; frühere bleiben zum Lesen | `rotate-backup-key` |
| Journalschlüssel | Verkettung des Löschjournals | nicht vorgesehen: machte das Journal ungültig |
| Personenschlüssel | Kennungen von Personen | nicht vorgesehen: trennte Personen von ihren Konten |
| Upload-Schlüssel | Signatur der Upload-Adressen | nicht vorgesehen |

- **Entsperren:** Passphrase am Terminal oder über `IMMO_KEYRING_PASSPHRASE_FILE`: eine Pipe oder eine Datei (0600) auf einem **anderen Dateisystem** als der Schlüsselbund, etwa einem USB-Stick. Ob das auch ein anderer Datenträger ist, kann das Programm nicht erkennen: Eine zweite Partition derselben Platte, unter WSL auch `/mnt/c`, wird mitgestohlen. Eine Passphrase in einer Umgebungsvariablen oder auf der Kommandozeile gibt es nicht. Mindestens 12 Zeichen; empfohlen sind sechs oder mehr zufällige Wörter.
- **Wiederherstellungscode** (160 Bit, einmal angezeigt, nur am Terminal): öffnet den Bund ohne Passphrase. Auf Papier, getrennt vom Rechner. Eine neue Passphrase beendet ihn und gibt einen neuen aus.
- **Verlust:** Ohne Schlüsselbund, oder ohne Passphrase und Code, sind Datenbank, Dateien und Backups **endgültig verloren**. Es gibt keine Hintertür. Darum: Kopie des Schlüsselbunds an einem zweiten Ort, nicht bei den Backups. Nach jeder Änderung erneuern.
- **Passphrase oder Code bekannt geworden:** `passphrase`, dann `rotate` und `rotate-backup-key`, in dieser Reihenfolge. Der neue Hauptschlüssel sorgt dafür, dass eine frühere Kopie des Bunds den neuen nicht öffnet. Bereits kopierte Daten und ältere Backups schützt nichts mehr.
- **Gleichzeitige Befehle:** Gespeichert wird nur über genau den Stand, der gelesen wurde. Kam ein anderer Befehl dazwischen, bricht der spätere ohne Änderung ab. Laufende automatische Backups übernehmen einen neuen Backup-Schlüssel selbst; nach einer neuen Passphrase melden sie einen Fehler, bis neu gestartet wird.

### Schlüsselwechsel

`rotate` läuft bei beendeter API: Neuer Schlüssel in den Bund, alle Werte und Dateien neu verschlüsseln, prüfen, Tabellen neu schreiben, dann den alten Schlüssel entfernen. Im Transaktionsprotokoll von PostgreSQL und in freigegebenem Platz des Datenträgers stehen danach noch Werte unter dem früheren Schlüssel, bis sie überschrieben sind. Während des Wechsels stehen beide im Bund. Nach einem Abbruch ist alles lesbar und verschlüsselt, `status` nennt ihn, die API warnt beim Start, und derselbe Aufruf setzt ihn fort. **Danach passt eine ältere Kopie des Schlüsselbunds nicht mehr zum Bestand**, wohl aber noch zu den bis dahin erstellten Backups.

Aufgehobene Datenbanken `<Name>_before_…` (nach `restore --no-safety-backup`) wären danach unlesbar; `rotate` lehnt ab, solange es sie gibt.

### Neuer Rechner

Mitnehmen: ein Backup, das Löschjournal, den Schlüsselbund und Passphrase oder Code. Schlüsselbund und Journal an ihren Ort legen, dann das Backup [wiederherstellen](BACKUP_RESTORE.md#wiederherstellung). Backups hängen nicht am Datenschlüssel: Datenbank und Dateien entstehen verschlüsselt mit dem heutigen.

## Beschädigtes

`status --full` liest alles und nennt jede Datei und jede Zeile, die sich nicht prüfen lässt. Wiederherstellen: `backup restore` mit `--no-safety-backup`, weil sich der heutige Stand nicht mehr sichern lässt; er bleibt als Datenbank `<Name>_before_…` stehen. Der Vergleich mit dem heutigen Stand entfällt für Unlesbares und wird genannt. Dateien, die es nicht im Backup gibt und die unlesbar sind, etwa von Freigaben, danach von Hand aus der Ablage entfernen: Solange `status` sie nennt, startet die API nicht.

## Umstellung

Betrifft Bestände von vor dieser Version (Schema 0007). Sie starten nicht mehr und werden **nur auf ausdrücklichen Auftrag** umgestellt; die Migration 0008 weist vorhandene Inhalte ab.

Umgestellt wird durch Neuaufbau statt an Ort und Stelle, weil PostgreSQL sonst Klartext in alten Zeilen und im Transaktionsprotokoll behielte:

1. `encrypt` ohne Angaben zeigt Umfang, fehlende Dateien und eine Kennung für genau diesen Stand. Nichts ändert sich.
2. `encrypt --confirm KENNUNG`: Schlüsselbund anlegen, dabei Journal- und Backup-Schlüssel übernehmen, sodass ältere Backups lesbar bleiben.
3. Verschlüsseltes, geprüftes Backup des alten Stands.
4. Daraus eine zweite, verschlüsselte Datenbank und Ablage.
5. Vergleich **jeder Zeile und jeder Datei** beider Bestände, Suche nach Klartext im neuen.
6. Erst dann umschalten, das Neue mit dem Schlüsselbund noch einmal ganz lesen, den unverschlüsselten Bestand und die alten Schlüsseldateien löschen, Abschluss in `encryption.json` und `history.jsonl` vermerken.

Bis zum Umschalten bleibt der alte Bestand unverändert, ein Abbruch kostet nur die Wiederholung. Ein Abbruch beim Umschalten wird mit `encrypt` fortgesetzt; bis dahin startet nichts. Vor dem Löschen wird das Neue ganz gelesen. Gelingt das dauerhaft nicht, etwa wegen eines Datenträgerfehlers, ist der alte Bestand noch da: `pg` und `objects` beiseitelegen, `pg.plain` und `objects.plain` zurückbenennen, `encryption.json` entfernen, neu beginnen. Fehlen dem alten Bestand Dateien, wird nicht umgestellt: Datei zurücklegen oder mit der vorigen Programmversion löschen. Es endet dabei, was auch eine Wiederherstellung beendet: Freigabelinks, unfertige Uploads, Idempotenzschlüssel.

Ausserhalb von `infra/dev`: `python -m immo_api.encryption convert` mit neuem, leerem Ziel und `IMMO_PLAIN_ADMIN_DATABASE_URL`, `IMMO_PLAIN_STORAGE_ROOT` als Quelle; danach entfernt der Betreiber den alten Bestand und die alten Schlüsseldateien. Nach einem Abbruch vorher das Ziel leeren (Datenbanken `<Name>…` im Ziel, Ablage) und `.restore.json` im Backup-Verzeichnis entfernen.

**Reste:** Gelöschte Dateien überschreibt das Programm nicht; auf SSDs wäre das wirkungslos. Bis der Platz neu benutzt ist, lassen sie sich mit Spezialwerkzeug finden, ebenso eigene Kopien, Schnappschüsse und Backups des Betriebssystems. Sicher ist erst ein vollständig verschlüsselter Datenträger.

## Windows

Datenbank, API und Sandbox brauchen Linux; unter Windows heisst das WSL 2. Die Daten liegen dann in der virtuellen Festplatte der Distribution. **BitLocker oder Geräteverschlüsselung** für das Laufwerk mit dieser Datei schützt auch die Metadaten, Auslagerungsdatei und Ruhezustand. Prüfen mit `manage-bde -status` in einer Eingabeaufforderung als Administrator. Datenordner nicht unter `/mnt/c` legen: Dort gelten die Dateirechte nicht. Unter WSL 2 wurde bisher nicht getestet.

## Grenzen

- Kein Schutz im laufenden Betrieb, siehe Bedrohungsmodell.
- API und Backup-Werkzeug öffnen denselben Schlüsselbund. Vor dieser Version kannte die API den Backup-Schlüssel nicht; auf einem Rechner mit einem Benutzer konnte sie ihn aber lesen.
- Verschlüsselte Felder sind nicht an ihre Zeile gebunden. Wer die Datenbank schreiben kann, kann sie vertauschen, und könnte ebenso Rollen ändern.
- Inhalte sind in SQL weder durchsuchbar noch sortierbar. Eine spätere Suche nach Namen läuft in der Anwendung.
- Längengrenzen von Namen prüft nur noch die API, nicht mehr die Datenbank.
- Die Verfahren stammen aus der Bibliothek `cryptography`; das Dateiformat ist eigenes Zusammensetzen dieser Bausteine nach dem Muster von STREAM und wurde nicht extern geprüft.
- Zugriff auf Schlüssel im Arbeitsspeicher wird nicht erschwert; Speicherabbilder bei Abstürzen sind mit `RLIMIT_CORE` abgeschaltet; ein Dienst wie systemd-coredump kann sich darüber hinwegsetzen.
