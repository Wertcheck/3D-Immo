# P4-007: Verschlüsselung der Datenbank und Dateiablage (P-02)

- Status: umgesetzt und geprüft (2026-12-27), nicht committet; siehe [report.md](report.md)
- Rollen: Lead (Entwurf, Umsetzung, Doku); immo-architecture-reviewer, immo-security-reviewer (nur lesend), immo-qa-engineer
- Ausgangsstand: `241291c` auf `ccr-bc837712-gba0od`, sauber
- Pfade: `services/api/`, `infra/`, `docs/`, `README.md`, dieses Verzeichnis
- Grenzen: kein Commit, Push, Deployment, keine neue Abhängigkeit, keine Umstellung echter Daten; Hauptordner unberührt; ADRs nur vorgeschlagen

## Ziel

Inhalte in Datenbank, Ablage und Backups sind im Ruhezustand unlesbar. Ohne passenden Schlüssel startet nichts, ein unverschlüsselter Ersatzbetrieb ist ausgeschlossen. Backup, Wiederherstellung und Löschjournal (P4-006) arbeiten unverändert weiter.

## Abnahme

Die 16 Punkte des Auftrags mit echten Datenbankdateien, Dateien und Prozessen, auch bei Abbrüchen; alle übrigen Prüfungen grün; Architektur- und Security-Prüfung ohne hohen Befund.
