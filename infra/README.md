# infra

Lokale Entwicklung und CI. Kein Deployment, keine Container.

- Besitzer: `immo-platform-engineer`

## Umgesetzt

- `dev/dev.py`: **nur Entwicklung.** Startet PostgreSQL 16 (nur Unix-Socket), Migrationen, Schlüssel, Token-Aussteller und API auf `127.0.0.1`. Strg-C beendet alles, die Daten bleiben erhalten.
- `dev/token_issuer.py`: **nur Entwicklung.** Stellt ohne Anmeldung Tokens für beliebige Personen aus; fest an `127.0.0.1` gebunden, kein Teil des API-Pakets.
- `env.example`: Variablen der API ohne Werte.
- `ci/secret_scan.py`: Mustersuche nach Geheimnissen in allen versionierten Dateien.
- `ci/licenses.py`: vergleicht `requirements.lock` und `apps/web/package-lock.json` mit dem Lizenzregister, anhand der Angaben in den Paketen.
- `web/nginx.conf.example`: Beispiel für den ausliefernden Webserver (TLS, CSP, HSTS, `/v1`-Weiterleitung, Ablehnung unbekannter Namen). **Ungetestet**, kein nginx vorhanden; nginx steht noch nicht im Lizenzregister.
- `.github/workflows/ci.yml`: Lint (`ruff`, nur E9 und F), Lizenzen, Fundament, Geheimnisse, Typen, Guard, Tests und Web-App (Node 22); Python-Pakete nur mit Prüfsummen aus der Lockdatei; ohne Fremd-Actions, ohne Deployment, nur Leserecht.

## Starten

```sh
python infra/dev/dev.py            # --reset löscht vorher alle Entwicklungsdaten
curl -X POST http://127.0.0.1:8090/nur-entwicklung/token -d '{"subject": "anna"}'
# {"accessToken": "...", "expiresIn": 3600} -> Authorization: Bearer ... an http://127.0.0.1:8000/v1/me
```

Die Web-App darf von `http://localhost:5173` zugreifen (`--web-origin`). Daten: `~/.local/share/immo-dev`, als root `/var/tmp/immo-dev`; anders mit `IMMO_DEV_HOME`. PostgreSQL-Binärpfad: `IMMO_PG_BIN`. Grundriss-Vorschläge sind hier an (`IMMO_FLOORPLAN_PROPOSALS=1`), sonst aus. Uploads und Analysen brauchen Linux (Sandbox).

## Lockdatei

`requirements.lock` enthält alle Python-Pakete samt Entwicklungspaketen mit Prüfsummen. Nach jeder Änderung an den Abhängigkeiten in `pyproject.toml`, mit Python 3.12 und pip-tools 7.7:

```sh
CUSTOM_COMPILE_COMMAND="pip-compile (siehe infra/README.md)" \
  pip-compile --generate-hashes --extra dev --strip-extras --no-emit-index-url -o requirements.lock pyproject.toml
pip install --require-hashes --only-binary :all: -r requirements.lock && python infra/ci/licenses.py
```

## Grenzen

- Der CI-Workflow wurde noch nie auf GitHub ausgeführt; nur seine Befehle liefen lokal.
- Prüfsummen belegen, dass Pakete seit dem Sperren unverändert sind, nicht dass sie harmlos sind. Eine Suche nach bekannten Schwachstellen fehlt. `pip` selbst und die Pakete des Runners (PostgreSQL, Node) sind nicht gesperrt.
- Eine eigene Lockdatei nur für den Betrieb (ohne Entwicklungspakete) fehlt.
- Der Secret-Scan kennt nur Muster und prüft nicht die Historie.

## Fehlt

Staging, Deployment, Monitoring, Backups, Secret-Store, Container, S3 (Q-11).
