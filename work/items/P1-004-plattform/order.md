# P1-004: Plattformkern vervollständigen (Welle 1)

- Status: umgesetzt, Security-Befunde behoben
- Rolle: immo-platform-engineer
- Phase: 1
- Abhängig von: Commit cc6036c

## Ziel
Fehlende Phase-1-Funktionen der API laut `../P4-001-ableitungen/contract.md`, ohne die mit "Welle 2" markierten Routen.

## Erlaubte Schreibpfade
`services/api/`, `infra/`, `.github/workflows/`, `pyproject.toml` (exklusiv)

## Vorgaben
- `docs/architecture/SECURITY_PRIVACY.md` (Rechtematrix, T-01 bis T-17, Vorschau statt Download) ist verbindlich.
- Neue Migration `0002_*.sql`; 0001 bleibt unverändert.
- Object Storage hinter einer Schnittstelle; mitgeliefert ein Dateisystem-Adapter mit HMAC-signierten, höchstens 5 Minuten gültigen URLs je Objekt, zufällige Schlüssel mit Mandantenpräfix. S3 bleibt offen (Q-11).
- Uploads: PNG, JPEG, PDF; Magic Bytes, Grössen- und Pixelgrenzen, Prüfsumme; Quarantäne bis zur Prüfung; Parsen in eigenem Prozess mit CPU-, Speicher- und Zeitlimit ohne Netz und Geheimnisse, fail-closed. Vorschau ohne EXIF, feste Höchstauflösung. Video, HEIC und Scans werden abgelehnt.
- Erlaubte neue Pakete: Pillow, pypdfium2 (im venv vorhanden); weitere nur über den Lead.
- Undo/Restore aus dem gespeicherten Verlauf mit begrenztem Speicherbedarf; ausgelagerte Konflikte (`Revision.conflicts`) dürfen nicht verloren gehen.
- Modellberechnungen in einem abbrechbaren Prozess statt Thread; Deadlock aus der Security-Prüfung 2026-12-25 beheben und mit Nebenläufigkeitstest belegen; Byte-Kontingent je Organisation.
- Löschung entfernt Zeilen und Objekte; Audit und ein Löschjournal (nur IDs, Zeitpunkte) bleiben. Fremdschlüssel und RLS so, dass die App-Rolle nur im eigenen Mandanten löschen kann.
- Lokale Entwicklung: Skript unter `infra/dev/`, das PostgreSQL, Migrationen, Schlüssel und einen reinen Entwicklungs-Token-Aussteller startet (deutlich gekennzeichnet, nie Teil des API-Pakets, nur localhost). CORS als enge Liste konfigurierbar.
- CI-Workflow: Tests, Typen, `check_foundation`, Secret-Scan mit eigenem Skript oder Musterprüfung, ohne Deployment, Actions auf Commit-SHA gepinnt oder ohne Fremd-Actions.

## Abnahmekriterien
1. Cross-Tenant- und Rollen-Negativtest für 100 % der Routen (vorhandener Vollständigkeitstest bleibt scharf).
2. Löschtest: nach Projekt- und Organisationslöschung 0 Zeilen und 0 Objekte des Mandanten (ausser Audit/Journal).
3. Exporttest: ZIP enthält alle Daten des Mandanten und nichts Fremdes.
4. Grenz- und Schadtests für Uploads (falsche Magic Bytes, Dekompressionsbombe, defekte PDF, zu gross, falsche Prüfsumme, abgelaufene und fremde Signatur).
5. Ganze Suite und mypy strict grün.
