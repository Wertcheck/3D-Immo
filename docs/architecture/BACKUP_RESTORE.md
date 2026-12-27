# Backup, Wiederherstellung und Löschjournal

Stand 2026-12-27, für die private Nutzung auf einem Rechner. Bedienung: [infra/README.md](../../infra/README.md#backup-und-wiederherstellung). Umsetzung: `services/api/src/immo_api/{backup,backups,archive,restoring,journal}.py`, Migration `0007_backup.sql`. Prüfstand: `work/items/P4-006-backup-restore/report.md`.

Grundsatz: **Ausdrücklich Gelöschtes kommt nie unbemerkt zurück.** Eine Wiederherstellung wendet jede Löschung an, die im Journal steht, oder sie bricht ab. Zurückgeholt wird nur, was mit `--revive` genannt ist.

## Warum es vorher nicht ging

| Ursache | Folge |
|---|---|
| Das Löschjournal lag nur in derselben Datenbank | Ein älterer Stand nimmt den Beleg der Löschung mit zurück |
| Dateien liegen ausserhalb der Datenbank | Getrennt gesicherte Stände passen nicht zusammen |
| Löschvermerke von Bauteilen stehen in der neuesten Revision des Gebäudes | Ein älteres Backup kennt sie nicht |
| Möbel, Leuchten, Oberflächen, Etagen und Quellen hatten keinen Beleg im Journal | Sie kämen ohne Hinweis zurück |
| Freigaben, entzogene Rollen und Mitgliedschaften | würden wieder gelten |
| Es gab kein Verfahren zur Wiederherstellung | Ergebnis hing von Handarbeit ab |

## Löschjournal

- **Datei ausserhalb von Datenbank, Dateiablage und Backups** (`IMMO_JOURNAL_FILE`): eine JSON-Zeile je Entscheidung mit Art, Objekt, Teil, Ereignis, Person und Zeit, bei Rückholungen in einer Einrichtung auch der Artikel oder das Material; keine Namen. Die Einträge sind mit einem eigenen Schlüssel verkettet (HMAC): Ändern, Entfernen und Umordnen fallen auf, ein abgeschnittenes Ende durch den Vergleich mit Datenbank und Backup.
- Die Tabelle `deletion_journal` entsteht in derselben Transaktion wie die Löschung und dient als Ausgang. Die API **bestätigt eine Löschung erst, wenn sie in der Datei steht** (mit `fsync`).
- Journal nicht beschreibbar: Die Löschung wird vorher mit 503 `journal_unavailable` abgelehnt. Fällt es erst nach dem Commit aus, kommt 503 `journal_pending`: gelöscht, aber noch nicht gesichert. Start und Aufräumlauf holen es nach; `status` zeigt die Anzahl. 503 `journal_mismatch` heisst: Unter der laufenden API wurde ein alter Stand eingespielt.
- Beim Start und vor jedem Backup wird die ganze Kette geprüft. **Die API startet nicht**, wenn sie beschädigt ist oder die Datei Entscheidungen kennt, die der Datenbank fehlen, etwa nach einem von Hand eingespielten alten Stand.
- Ist nur die Datei verloren oder beschädigt, die Datenbank aber aktuell, schreibt `rebuild-journal --database-is-current` sie neu. Es lehnt ab, wenn die alte Datei oder das neueste Backup mehr kennt als die Datenbank; ein beschädigtes Backup vorher beiseitelegen. Ob sie sonst wirklich aktuell ist, kann das Werkzeug nicht wissen: Das bestätigt der Betreiber.

| Art | Ereignisse |
|---|---|
| Organisation, Projekt, Gebäude, Datei, Variante, Freigabe, Analyse | gelöscht (zurückgeholt nur mit `--revive`) |
| Mitgliedschaft | entfernt, Rolle gesetzt |
| Bauteil, Etage, Quelle | gelöscht: jedes Verschwinden, auch Abhängiges, der ganze Inhalt einer Etage, "bleibt gelöscht" bei Rückfragen und Undo eines Hinzufügens; zurückgeholt: jedes Wiederkommen; Wand geteilt. Eine geteilte Wand, ihre Stücke und deren Materialkopien zählen zusammen: Beim Bearbeiten gelten mit der ganzen Wand auch frühere Stücke als gelöscht oder wieder da, und umgekehrt |
| Möbel, Leuchte, Oberfläche einer Variante | gelöscht: alles, was unter dieser ID stand; zurückgeholt: nur der Artikel oder das Material, das wirklich zurückkam. Etwas Neues mit derselben ID ist keine Rückholung |
| Hinweis auf früher Gelöschtes | erledigt |

Es zählt je Objekt das letzte Ereignis, bei Mitgliedschaften je Person und Organisation. Was eine Person nach dem Löschen selbst per Undo zurückholt, gilt nicht als gelöscht.

## Backup

Eine verschlüsselte Datei `immo-<Zeit UTC>-<Kennung>.immobak`.

- **Einheitlicher Stand:** alle Tabellen in einer nur lesenden Transaktion (`REPEATABLE READ`), während die API weiterläuft. Modelle, Varianten, Verlauf, Löschvermerke und Beziehungen liegen in diesen Tabellen.
- **Dateien** (Originale und Vorschauen) werden danach gelesen und gegen Grösse und Prüfsumme der Datenbank geprüft. Fehlt eine Datei, ohne dass das Journal ihre Löschung nennt, scheitert das Backup.
- **Manifest** am Ende: Kennung, Zeit, Migrationen mit Prüfsummen, Spalten und Zeilenzahl je Tabelle, SHA-256 je Abschnitt, Stand des Journals, während des Laufs Gelöschtes.
- **Inhalt:** Im Backup steht der entschlüsselte Inhalt der Datenbank, geschützt durch die Verschlüsselung des Backups. Es hängt deshalb nicht am Datenschlüssel; auch Backups von vor der [Verschlüsselung des Bestands](ENCRYPTION.md) lassen sich einspielen und werden dabei verschlüsselt.
- **Verschlüsselung:** AES-256-GCM in Blöcken von 1 MiB, Schlüssel je Datei abgeleitet und an den Dateikopf gebunden. Jede Änderung, Kürzung oder Vertauschung wird erkannt.
- Geschrieben wird unter vorläufigem Namen, danach **ganz zurückgelesen und geprüft**, erst dann umbenannt. Rechte nur für den Besitzer.
- **Nicht enthalten:** Dateien von Freigaben (Freigaben enden ohnehin), nicht fertige Uploads, Journaldatei und Schlüssel. Kennung und Zeit im Dateikopf sind lesbar.

## Wiederherstellung

1. Datei ganz prüfen, dann Schema: Die Migrationen des Backups müssen ein Anfang der bekannten sein, mit gleicher Prüfsumme. Ältere Backups werden hochmigriert, neuere und abweichende abgelehnt.
2. Journal prüfen: Es muss unversehrt sein und den Stand von Backup und heutiger Datenbank enthalten.
3. In eine **eigene Datenbank** laden und hochmigrieren.
4. Journal anwenden: Gelöschte Objekte entfernen, Rollen setzen, für Bauteile, Etagen, Quellen, Möbel und Oberflächen eine neue Revision mit Person und Zeit der Löschung anlegen. Ältere Revisionen bleiben unverändert.
5. Freigaben beenden (alle; bei einem einzelnen Projekt dessen), Idempotenzschlüssel und unfertige Uploads verwerfen.
6. Prüfen: Fremdschlüssel, jedes Modell und jede Variante lesbar, Kopfrevision vorhanden, nichts Gelöschtes und kein entzogenes Recht mehr da, Dateien passen zur Datenbank.
7. **Ohne `--confirm` endet es hier** (Trockenlauf). Sonst: Sicherungs-Backup des heutigen Stands, Dateien schreiben, Datenbank in einer Transaktion umbenennen, aufräumen.

Bis zum Umbenennen ist der Bestand unverändert (nur beschädigte oder mit dem Schlüsselbund unlesbare Dateien können schon ersetzt sein; richtige fasst das Werkzeug nicht an), und bis zum Ende des Aufräumens nimmt die Datenbank keine Verbindung der Anwendung an. `.restore.json` im Backup-Verzeichnis hält den Ablauf fest und ist mit dem Backup-Schlüssel gesichert; nach einem Abbruch räumt `recover` auf oder schliesst ab. Ist die Datei selbst beschädigt oder ein anderer Schlüsselbund im Einsatz, hilft nur Handarbeit: Datenbanken `<Name>_restore_…` und `<Name>_before_…` prüfen (gibt es `_before_`, war umgeschaltet), nicht mehr Gebrauchtes löschen, `ALTER DATABASE <Name> CONNECTION LIMIT -1`, dann `.restore.json` entfernen. Verlauf: `history.jsonl` (Zeit, Kennung, Ergebnis, Zahlen, IDs, in Hinweisen Artikel und Material).

Unabhängig vom Journal vergleicht das Werkzeug Gebäude und Varianten mit dem heutigen Stand und nennt unter "Hinweise" jedes Teil, das heute fehlt und danach wieder da wäre (je Objekt bis zu 50 beim Namen). Die Hinweise des Trockenlaufs vor `--confirm` lesen; sie halten die Ausführung nicht auf. Ohne heutige Datenbank entfällt dieser Vergleich, dann schützt allein das Journal; genannt wird dann, was nach dem Backup gelöscht und wieder zurückgeholt wurde.

| Fall | Verhalten |
|---|---|
| Gesamter Stand | unterstützt |
| Einzelnes Projekt (`--project`) | unterstützt; ein vorhandenes nur mit `--replace`. Organisation und Personen müssen bestehen, sonst Abbruch. Übrige Projekte bleiben unberührt |
| Gelöschtes Objekt bewusst zurückholen (`--revive art:id[/teil]`) | unterstützt, auch mehrfach; wird im Journal vermerkt und gilt danach weiter. Mit einer Etage kommt zurück, was auf ihr in derselben Anfrage verschwand, ein vorher einzeln gelöschtes Wandstück nicht (Abbruch mit Nennung); `/*` steht für alle vermerkten Teile eines Gebäudes oder einer Variante. Das übergeordnete Objekt muss vorhanden sein |
| Löschung lässt sich im alten Stand nicht nachvollziehen (z. B. Teil einer später geteilten Wand) | Abbruch mit Nennung; entscheiden mit `--revive` |
| Journal fehlt oder ist beschädigt | Abbruch. Ist die heutige Datenbank aktuell: `rebuild-journal`. Sonst gilt mit `--journal-lost` (nur vollständig, nicht mit `--project`), was heutige Datenbank und Backup noch wissen; das übrige kann zurückkommen. Ältere Backups brauchen danach unter Umständen ebenfalls `--journal-lost` |
| Dateien der Ablage fehlen, Datenbank noch da | `restore … --no-safety-backup`; ein Backup dieses Stands ist nicht mehr möglich |
| Dokument oder Datei beschädigt | `restore … --no-safety-backup` ([Beschädigtes](ENCRYPTION.md#beschädigtes)) |
| Schlüsselbund passt nicht zum heutigen Bestand | Abbruch. Meist liegt nur eine ältere Kopie am Platz: die aktuelle suchen. Ist sie verloren, gibt `restore … --other-key --no-safety-backup` den heutigen Bestand auf und ersetzt seine Dateien; das lässt sich auch nach einem Abbruch nicht zurücknehmen, die Wiederherstellung dann wiederholen. Nicht für ein einzelnes Projekt |
| Neuer Rechner, Datenbank und Ablage verloren | unterstützt mit Backup, Journal, [Schlüsselbund](ENCRYPTION.md#neuer-rechner) und Passphrase |
| Einzelnes Gebäude, einzelne Datei oder Variante, nur Datenbank oder nur Dateien | **nicht unterstützt**; Projekt wiederherstellen |
| In eine andere Organisation oder Installation übernehmen | **nicht unterstützt** |

## Grenzen

- Das Journal beginnt für Bauteile, Etagen, Quellen und Möbel mit Migration 0007. Ältere Löschungen stehen dort nicht. Backups dieses Verfahrens gibt es erst seitdem.
- Auch ein zurückgenommenes Hinzufügen gilt als Löschung. Wer ein Backup gerade deshalb einspielt, um so Verlorenes zu bekommen, holt mit `--revive 'element:<Gebäude>/*'` oder `--revive 'item:<Variante>/*'` alle vermerkten Teile des Objekts zurück.
- Was nur durch Einspielen eines älteren Backups verschwindet, gilt nicht als gelöscht; sonst liesse sich eine Wiederherstellung nicht zurücknehmen. Das gilt auch für ein Teil, das gelöscht, zurückgeholt und dann so verloren wurde: Ein anderes Backup bringt es wieder, unter "Hinweise" genannt.
- Der Austausch eines Belags ohne Entfernen ist keine Löschung: Ein älteres Backup bringt den früheren zurück, mit heutiger Datenbank unter "Hinweise" genannt.
- Knoten sind für sich kein Inhalt: Ein gelöschter bleibt, solange eine nicht gelöschte Wand an ihm hängt, und wird genannt.
- Wurde ein ganzes Objekt gelöscht und aus einem Backup zurückgeholt, bringt ein anderes Backup von vor der Löschung alles mit, was es enthält. Das wird genannt.
- Wird eine Wand nach Undo anders geteilt und ein Stück davon gelöscht, steht nicht fest, welcher Teil eines älteren Backups gemeint ist: Abbruch mit Nennung. Ebenso bei gelöschtem Material, wenn das Backup eine Kopie davon aus einer Teilung enthält und die Wand auch anders geteilt war. Material auf dem ersten Stück behält beim Teilen die ID; dort gelöscht, fehlt es nach einem Backup von vor der Teilung auf der ganzen Wand (wird genannt).
- Entfernt und per Undo zurückgeholt gilt in einer Variante genau das Zurückgeholte. Stand in einem älteren Backup unter derselben ID oder Fläche etwas anderes, bleibt es weg, auch wenn es damals nur ausgetauscht wurde. Der Trockenlauf nennt es, `--revive` holt es. Dasselbe Möbel an anderer Stelle ist davon nicht unterscheidbar.
- Eine einmal gelöschte ID eines Bauteils, einer Etage oder Quelle lässt sich nicht neu vergeben, auch nicht nach einer Wiederherstellung, deren Stand sie nicht kennt (422).
- `--revive` einer ganzen Wand holt auch ihre früheren Stücke, `--revive` der Stücke aber nicht die ganze Wand. Eine Wand in derselben Anfrage zu teilen und Stücke davon zu löschen oder Rückfragen zu entscheiden, kann ein älteres Backup unnötig anhalten (mit Nennung; `--revive` löst es).
- Umfang: Eine gelöschte Etage schreibt einen Eintrag je Teil (höchstens rund 5000). Eine Anfrage, bei der durch Teilen mehr als 2000 Teile entstehen könnten, wird abgelehnt (422). Das Journal hat kein Kontingent und wird nie kleiner; sehr viele Teilungen einer Wand verlangsamen Löschen und Undo im Gebäude. Für private Nutzung unerheblich, vor öffentlichem Betrieb zu begrenzen.
- Eine gelöschte Quelle kommt auch im Betrieb durch Undo nicht zurück, nur mit `--revive`.
- Mit `--no-safety-backup` bleibt der bisherige Stand als Datenbank `<Name>_before_…` stehen, und Dateien ohne Eintrag bleiben liegen. Beides entfernt der Betreiber, auch damit ein Schlüsselwechsel möglich ist.
- Eigene Einstellungen und Rechte der Datenbank (`ALTER DATABASE … SET`, `GRANT … ON DATABASE`) gehen nicht mit; Verbindungslimit, Tabellenrechte und RLS schon.
- API und Werkzeug öffnen denselben Schlüsselbund: Eine kompromittierte API kennt auch den Backup-Schlüssel.
- Frühere Revisionen im Backup enthalten Gelöschtes weiterhin, wie im laufenden Betrieb. Endgültig entfernt es erst das Löschen des Gebäudes **und** das Ablaufen älterer Backups (`--keep`).
- Backups selbst werden durch eine Löschung nicht verändert. Bis zum Ablauf ist Gelöschtes mit dem Schlüssel lesbar.
- Wer Schlüssel, Journal und Datenbank zugleich verändern kann, kann auch das Journal fälschen. Der Schutz gilt gegen Versehen und gegen Zugriff auf nur einen Teil.
- Ist auch die Datenbank verloren und das Journal nach dem Stand des Backups abgeschnitten, fällt das nicht auf: Es gibt nichts mehr zum Vergleichen. Deshalb eine aktuelle Kopie des Journals aufbewahren.
- Geht der Schlüsselbund verloren, oder Passphrase und Wiederherstellungscode, sind alle Backups unlesbar.
- Gleiche Fehlerquelle: Journal, Backups und Schlüssel liegen zunächst auf demselben Rechner. Kopien an anderem Ort macht der Betreiber; `IMMO_BACKUP_DIR` kann auf ein anderes Laufwerk zeigen.
- Datenbank und Ablage sind verschlüsselt, Metadaten nicht: [ENCRYPTION.md](ENCRYPTION.md).
