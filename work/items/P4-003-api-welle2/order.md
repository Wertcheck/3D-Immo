# P4-003: API Welle 2 (Einrichtung, Exporte, Freigaben)

- Status: umgesetzt, Security-Befunde behoben
- Rolle: immo-platform-engineer
- Phase: 4/5
- Abhängig von: P1-004, P4-001, P5-001

## Ziel
Alle mit "Welle 2" markierten Routen aus `../P4-001-ableitungen/contract.md` samt Präzisierungen.

## Erlaubte Schreibpfade
`services/api/`, `infra/`, `pyproject.toml`, `.github/workflows/`

## Vorgaben
- Freigaben nach SECURITY_PRIVACY "Freigaben" und T-09: Objekte beim Erstellen serverseitig aus einem festen Stand erzeugt und getrennt gespeichert; Token 256 Bit, nur Hash; Pflichtablauf (vorläufig höchstens 30 Tage, Q-18 offen); sofortiges Ende bei Löschung von Inhalt, Projekt, Mandant; Zugriffslog; `noindex`, `no-referrer`, `no-store`; gleiche Antwort für unbekannt, abgelaufen, widerrufen; Ratenlimit für Token-Abrufe. Endet der Ersteller seine Mitgliedschaft oder verliert er das Recht, enden seine Links (vorläufig restriktiv, Q-17).
- Varianten: optimistische Sperre, Autor vom Server, Rechnen im beendbaren Prozess, Kontingente; Entwürfe in eigener Tabelle mit RLS; im Mandantenexport enthalten; Löschung vollständig.
- Exporte: Revision, Massstabsstatus, Unverbindlichkeit; keine Quellangaben; Audit-Eintrag je Export.

## Abnahmekriterien
Isolations- und Rollentest für jede neue Route; die Freigabetests 1-4 der Roadmap (Phase 4) und Negativtests auf Quellen; ganze Suite und mypy strict grün.
