# ADR-0018: Verschlüsselung gespeicherter Inhalte in der Anwendung, Datenträger zusätzlich

- Status: Vorgeschlagen (umgesetzt in P4-007 auf Auftrag P-02, noch nicht angenommen)
- Datum: 2026-12-27

## Kontext

Datenbank, Originale und Vorschauen lagen unverschlüsselt auf dem Datenträger, die Schlüssel für Journal und Backups als Klartextdateien daneben. PostgreSQL 16 bietet keine Verschlüsselung seiner Dateien. Ziel ist die private Nutzung auf einem Rechner, oft Windows mit WSL 2.

## Entscheidung

- Die Anwendung verschlüsselt jeden Inhalt in Datenbank und Ablage mit AES-256-GCM (`cryptography`, schon im Projekt). PostgreSQL sieht keinen Klartext.
- Alle Schlüssel liegen in einem Schlüsselbund, geschützt durch Passphrase und Wiederherstellungscode. Ohne ihn startet nichts; einen unverschlüsselten Betrieb gibt es nicht.
- Backups behalten Format und eigenen Schlüssel und hängen nicht am Datenschlüssel.
- Ein vorhandener Bestand wird nur auf ausdrücklichen Auftrag und durch Neuaufbau umgestellt.
- Für Metadaten, Auslagerungsdatei und Reste gelöschter Dateien wird ein verschlüsselter Datenträger verlangt. Das ist Aufgabe des Betreibers.

## Alternativen

| | Sicherheit | Datenschutz | Wartbarkeit | Leistung | Wiederherstellbarkeit | Komplexität |
|---|---|---|---|---|---|---|
| Nur Datenträger (BitLocker, LUKS) | gut bei Diebstahl des ausgeschalteten Rechners, keine bei kopierten Dateien | auch Metadaten | sehr gut | kaum messbar | Schlüssel des Betriebssystems | gering, aber von der Anwendung weder herstellbar noch prüfbar |
| Dateien der Datenbank (TDE, gocryptfs) | gut | auch Metadaten | schlecht: abweichendes PostgreSQL oder zusätzliches Dateisystem | gut | eigene Werkzeuge | hoch, neue Abhängigkeit |
| `pgcrypto` | Schlüssel und Klartext erreichen den Server und dessen Protokolle | wie Anwendung | mittel, jede Abfrage betroffen | mittel | wie Anwendung | mittel |
| Nur Ablage auf Objektebene | Modelle und Namen bleiben offen | unzureichend | gut | gut | gut | gering |
| **Anwendung (Felder und Dateien) plus Datenträger** | auch bei kopierten Dateien; durchgesetzt und testbar | Inhalte immer, Metadaten mit Datenträger | gut: eine Stelle je Verbindung | gemessen rund 7 ms für ein Modell von 5 MB, 0,3 s je Entsperren | ein Schlüsselbund | mittel |

## Konsequenzen

- Verlust von Schlüsselbund oder von Passphrase und Code heisst Verlust aller Daten und Backups.
- Inhalte lassen sich in SQL nicht durchsuchen oder prüfen; Längen prüft die API.
- Metadaten bleiben ohne verschlüsselten Datenträger lesbar.
- Die API kennt jetzt auch den Backup-Schlüssel; die Trennung aus ADR-0017 ist insoweit schwächer.
- Kein Schutz gegen einen kompromittierten laufenden Prozess.

## Neu bewerten, wenn

mehrere Rechner, ein Objektspeicher, ein Schlüsseldienst oder öffentlicher Betrieb dazukommen, oder wenn eine Suche über Inhalte gebraucht wird.
