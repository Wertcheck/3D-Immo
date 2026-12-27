# ADR-0017: Löschjournal ausserhalb der Datenbank, Wiederherstellung nur über das Werkzeug

- Status: Vorgeschlagen (umgesetzt in P4-006 auf Auftrag P-01, noch nicht angenommen)
- Datum: 2026-12-26

## Kontext

Ein zurückgespielter älterer Stand bringt Gelöschtes zurück und nimmt den Beleg der Löschung mit. Datenbank und Dateiablage können auseinanderlaufen.

## Entscheidung

- Löschungen und Rechteentzüge stehen zusätzlich in einer verketteten Datei ausserhalb von Datenbank und Backups. Die API bestätigt eine Löschung erst danach und startet nicht, wenn Datenbank und Journal nicht zusammenpassen.
- Ein Backup ist eine verschlüsselte, vollständig geprüfte Datei aus Datenbank und Dateien.
- Wiederhergestellt wird in eine eigene Datenbank; sie ersetzt den Bestand erst nach Anwenden des Journals und bestandener Prüfung.
- Zurückgeholt wird Gelöschtes nur ausdrücklich.

## Alternativen

- `pg_dump` und Kopie der Ablage: einfacher, aber ohne gemeinsamen Stand und ohne Schutz vor Wiederkehr.
- Journal nur in der Datenbank: wird mit zurückgesetzt.
- Gelöschtes aus bestehenden Backups entfernen: müsste jede Datei neu schreiben und bräuchte den Schlüssel im laufenden Betrieb.

## Konsequenzen

- Ist das Journal nicht beschreibbar, kann niemand löschen.
- Journal und Schlüssel müssen getrennt gesichert werden.
- Das Verfahren setzt einen Rechner und eine Administratorrolle der Datenbank voraus.

## Neu bewerten, wenn

mehrere API-Rechner, ein Objektspeicher (ADR-0007) oder öffentlicher Betrieb dazukommen.
