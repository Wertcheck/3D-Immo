# services/api

FastAPI als modularer Monolith (API-Kern, Phase 1).

- Besitzer: `immo-platform-engineer`
- Code: `src/immo_api/`, Migrationen: `migrations/`, Tests: `tests/`
- Stand: Entwicklungszwischenstand der Phase 1. **Nicht freigegeben** für produktiven Betrieb; automatische Vorschläge nimmt die API nicht an.

## Umgesetzt

- `/v1`: eigene Identität (`/me`), Organisationen, Mitglieder und Rollen, Projekte (anlegen, lesen, umbenennen), Gebäude, Revisionen, `POST /v1/buildings/{id}/operations` (atomar, veraltete `baseRevision` = 409 mit `currentRevision`; `author`, `userId`, `at` setzt der Server). Fehler nach RFC 9457, Cursor-Pagination.
- OIDC-Bearer-Prüfung: nur asymmetrische Schlüssel, `iss`/`aud`/`exp`/`iat`/`sub` Pflicht, Lebensdauer höchstens 1 h.
- Rechtematrix serverseitig: Nichtmitglieder 404, fehlendes Recht 403. Viewer sehen nur Organisation und eigene Rolle; keine Projekte, Gebäude oder Modelle (es gibt noch keine Freigaben).
- PostgreSQL 16 mit erzwungener RLS (ADR-0009, dort noch „vorgeschlagen"); Start bricht ab, wenn die Datenbankrolle privilegiert oder Tabellenbesitzer ist. Revisionen sind für die App unveränderlich.
- Audit-Einträge für Organisationsanlage und Rollen-/Mitgliederänderungen (nur anfügbar für die App).

## Grenzen und Kontingente

**Vorgabewerte, nicht bestätigt**; in `Settings` (`config.py`), noch nicht per Umgebungsvariable einstellbar.

| Grenze | Vorgabe |
|---|---|
| Rumpf / Operationen je Anfrage / Revisionsdokument | 1 MB / 100 / 5 MB |
| Zeitbudget je Anfrage / Warten auf Datenbankverbindung | 15 s / 5 s (503) |
| Anfragen je Nutzer und Minute / gleichzeitig | 300 / 4 (429) |
| Rechenthreads für das Modell (eine Berechnung je Nutzer) | 2 |
| Angelegte Organisationen je Nutzer / Projekte je Organisation | 5 / 100 (403) |
| Gebäude je Projekt / Revisionen je Gebäude | 20 / 1000 (403) |

Raten- und Parallelitätszähler gelten je Prozess. Eine laufende Modellberechnung ist nicht abbrechbar: Die Anfrage endet nach dem Zeitbudget, der Thread läuft weiter und belegt seinen Platz. Harte Modellgrenzen gehören in `immo_model`. Anfragen ohne gültiges Token sind nicht ratenbegrenzt.

Bekannt und vor realem Betrieb zu lösen (Security-Prüfung 2026-12-25): Wenige Konten können beide Rechenplätze und den Verbindungspool zeitweise belegen; ein Byte-Kontingent je Mandant fehlt (die Vorgaben erlauben rechnerisch etwa 50 TB je Konto). Ändert ein Owner ein Mitglied, während dieses ein Projekt anlegt, kann PostgreSQL eine der beiden Transaktionen wegen eines Deadlocks abbrechen (500, keine Teiländerung; aus dem Code abgeleitet, nicht nachgestellt).

## Fehlt

- Upload, Assets, Freigaben, Proposals, Jobs, Worker-API, Export, Undo/Wiederherstellen.
- Löschen und Umbenennen von Organisationen/Gebäuden, Löschen von Projekten, Konto-/Mandantenlöschung, Datenexport, Einladungen (Owner braucht die `userId` der Person aus `/v1/me`).
- JWKS-Abruf und Schlüsselrotation ohne Neustart; Identity-Provider offen (Q-09).
- Clusterweite Ratenlimits, Idempotenzschlüssel, CORS, Logging/Traces/Metriken, Healthcheck, Container, CI.
- Typisierte Operationen im OpenAPI-Schema (`operations` ist dort eine Liste freier Objekte; gültige Formen: `immo_model.operations`). Das Schema wird nicht per HTTP ausgeliefert (`app.openapi()`).
- Das Audit-Log deckt noch keine Anmeldungen und Lesezugriffe ab.

## Grenzen der Isolation

RLS schützt vor Fehlern in Abfragen, nicht vor einer kompromittierten App: Diese kann `app.tenant_id` und den Benutzer für die `SECURITY DEFINER`-Funktionen frei setzen. Migrationen, die bestehende Mandantendaten ändern, brauchen eigene Policies, weil `FORCE` auch den Besitzer bindet.

## Starten

Voraussetzung: Abhängigkeiten aus der Wurzel-`pyproject.toml`, PostgreSQL 16. Befehle aus der Repository-Wurzel.

```sh
export PYTHONPATH=packages/building-model/src:services/api/src
# einmalig als Administrator; Passwörter danach ausserhalb des Repositorys setzen
psql -d postgres -f services/api/migrations/bootstrap_roles.sql
createdb -O immo_owner immo
IMMO_MIGRATION_DATABASE_URL=postgresql://immo_owner@HOST/immo python -m immo_api.migrate

export IMMO_DATABASE_URL=postgresql://immo_app@HOST/immo
export IMMO_OIDC_ISSUER=...  IMMO_OIDC_AUDIENCE=...
export IMMO_OIDC_PUBLIC_KEY_FILES=/pfad/key.pem   # kommagetrennt möglich
uvicorn --factory immo_api.main:create
```

## Prüfen

```sh
python -B -m pytest -p no:cacheprovider services/api/tests
python -m mypy -p immo_api
```

Die Tests starten einen eigenen Cluster in einem `mkdtemp`-Verzeichnis unter `/tmp` (nur Unix-Socket) und löschen ihn danach. PostgreSQL-Binärpfad: `IMMO_TEST_PG_BIN`. Als root läuft der Server als `nobody`.
