# P4-006: Backup, Wiederherstellung und Datenintegrität (P-01)

- Status: umgesetzt und modellintern geprüft (2026-12-26), nicht committet; siehe [report.md](report.md)
- Rollen: Lead (Entwurf, Umsetzung, Doku); immo-qa-engineer, immo-architecture-reviewer, immo-security-reviewer (nur lesend)
- Ausgangsstand: `dec1eeb` auf `ccr-bc837712-gba0od`, sauber
- Pfade: `services/api/`, `infra/`, `docs/`, `README.md`, dieses Verzeichnis
- Grenzen: kein Commit, Push, Deployment, keine neue Abhängigkeit; Hauptordner unberührt; ADRs nur vorgeschlagen

## Ziel

Ausdrücklich Gelöschtes kommt durch eine Wiederherstellung nie unbemerkt zurück. Backups sind vollständig prüfbar, eine gescheiterte Wiederherstellung ändert nichts am Bestand.

## Abnahme

Echte Backup-Dateien und echte Wiederherstellungen in eigener PostgreSQL-Instanz für die 20 Fälle des Auftrags; alle übrigen Prüfungen grün; Architektur- und Security-Prüfung ohne hohen Befund.
