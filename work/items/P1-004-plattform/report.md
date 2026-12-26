# Bericht P1-004 (2026-12-25)

Umgesetzt (Autor: immo-platform-engineer): Löschen, Undo/Restore, Konfliktliste, Uploads mit Sandbox-Prüfung und Vorschau, Mandantenexport, beendbare Modellprozesse, Deadlock behoben, Byte-Kontingent, Entwicklungsumgebung (`infra/dev`), CI-Workflow. Routen und Grenzen: `services/api/README.md`.
- CI-Workflow ist nie auf GitHub gelaufen.
- Offene Entscheidungen für den Nutzer: Audit-Einsicht für Owner; bereinigte statt bytegleiche Speicherung der Originale; Kontingente (40 MB, 50 MP, 5 GB, 200 Dateien) unbestätigt.
- Offen: Löschjournal liegt in derselben Datenbank; keine Kontolöschung; Pakete ohne Prüfsummen (T-06).

## Security-Prüfung (2026-12-25, modellintern, nur lesend)
Kein Veto: 0 kritisch, 0 hoch, 1 mittel (wartende Dateiprüfungen halten Speicher), 6 niedrig. Behebung in P4-003 beauftragt.

Nachtrag 2026-12-25: Pakete sind seit P4-004 mit Prüfsummen festgelegt (`requirements.lock`).
