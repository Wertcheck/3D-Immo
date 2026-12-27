# infra

Lokale Entwicklung und CI. Kein Deployment, keine Container.

- Besitzer: `immo-platform-engineer`

## Umgesetzt

- `dev/dev.py`: **nur Entwicklung.** Startet PostgreSQL 16 (nur Unix-Socket), Migrationen, Schlüsselbund, Token-Aussteller und API auf `127.0.0.1`. Strg-C beendet alles, die Daten bleiben erhalten.
- `dev/token_issuer.py`: **nur Entwicklung.** Stellt ohne Anmeldung Tokens für beliebige Personen aus; fest an `127.0.0.1` gebunden, kein Teil des API-Pakets.
- Backup und Wiederherstellung: `python infra/dev/dev.py backup ...` für die Entwicklungsdaten, sonst `python -m immo_api.backup` (siehe unten).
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

## Verschlüsselung

Datenbankinhalte und Dateien sind verschlüsselt; was nicht, und wogegen es nicht hilft: [ENCRYPTION.md](../docs/architecture/ENCRYPTION.md). Der erste Start legt den Schlüsselbund `keys/keyring.json` an und fragt nach einer Passphrase, jeder weitere fragt danach. **Schlüsselbund, oder Passphrase und Wiederherstellungscode verloren: alles verloren, auch die Backups.** Eine Kopie des Schlüsselbunds gehört an einen zweiten Ort, getrennt von den Backups.

```sh
K="python infra/dev/dev.py keys"
$K status [--full]      # was verschlüsselt ist; --full liest und prüft alles
$K passphrase           # Passphrase ändern, auch mit dem Wiederherstellungscode; gibt einen neuen Code aus
$K recovery-code        # neuer Wiederherstellungscode, nur am Terminal
$K rotate               # neuer Datenschlüssel; danach Kopie des Schlüsselbunds erneuern
$K rotate-backup-key    # neuer Schlüssel für künftige Backups
python infra/dev/dev.py encrypt                    # Bestand von früher: ansehen, ändert nichts
python infra/dev/dev.py encrypt --confirm KENNUNG  # umstellen, löscht am Ende den unverschlüsselten
```

Ohne Terminal kommt die Passphrase aus `IMMO_KEYRING_PASSPHRASE_FILE`.

## Backup und Wiederherstellung

Verfahren und Grenzen: [BACKUP_RESTORE.md](../docs/architecture/BACKUP_RESTORE.md). `dev.py` legt Schlüsselbund, Journal und Backup-Verzeichnis selbst an. `--reset` löscht Datenbank und Dateien, aber weder Backups noch Journal oder Schlüsselbund.

```sh
B="python infra/dev/dev.py backup"
$B create --keep 10            # sichern und prüfen; behält die 10 neuesten
$B list                        # vorhandene Backups mit Kennung
$B verify DATEI                # ganz lesen und prüfen
$B status                      # Journal, offene Löschungen, unterbrochene Wiederherstellung
$B history                     # Verlauf aller Läufe
$B restore DATEI               # Trockenlauf: zeigt, was zurückkäme und was gelöscht bleibt
$B restore DATEI --confirm KENNUNG                     # ausführen, API vorher beenden
$B restore DATEI --project ID [--replace] --confirm …  # nur ein Projekt
$B restore DATEI --revive asset:ID --confirm …         # Gelöschtes bewusst zurückholen
$B recover                     # nach einem Abbruch
$B rebuild-journal --database-is-current   # Journal verloren, Datenbank aktuell
```

Automatisch: `dev.py --backup-every 24 --backup-keep 14`, sonst `python -m immo_api.backup watch --every-hours 24 --keep 14`. Ende mit Code 3: Trockenlauf mit ungeklärten Löschungen.

Muss nach einem Abbruch von Hand aufgeräumt werden (siehe [BACKUP_RESTORE.md](../docs/architecture/BACKUP_RESTORE.md)), läuft die Entwicklungsdatenbank mit `pg_ctl -D <Datenordner>/pg/data -o "-k <Datenordner>/pg -p 54330 -c listen_addresses=''" -w start` (als Benutzer, dem der Ordner gehört).

**Selbst zu tun:** Journal (`journal/`), Schlüsselbund regelmässig an einen zweiten, vom Backup getrennten Ort kopieren. Ohne Schlüsselbund ist kein Backup lesbar; ohne aktuelles Journal verweigert die Wiederherstellung.

Ausserhalb von `dev.py` braucht das Werkzeug `IMMO_ADMIN_DATABASE_URL` (Administratorrolle, nie für die API) und die übrigen Variablen in `env.example`. Bestände von vor 0007 zuerst mit der vorigen Programmversion migrieren (dort `adopt-journal`), dann [umstellen](../docs/architecture/ENCRYPTION.md#umstellung).

## Lockdatei

`requirements.lock` enthält alle Python-Pakete samt Entwicklungspaketen mit Prüfsummen. Nach jeder Änderung an den Abhängigkeiten in `pyproject.toml`, mit Python 3.12 und pip-tools 7.7:

```sh
CUSTOM_COMPILE_COMMAND="pip-compile (siehe infra/README.md)" \
  pip-compile --generate-hashes --extra dev --strip-extras --no-emit-index-url -o requirements.lock pyproject.toml
pip install --require-hashes --only-binary :all: -r requirements.lock && python infra/ci/licenses.py
```

## Grenzen

- Der CI-Workflow lief zuerst am 2026-12-26 auf GitHub, erfolgreich für `dec1eeb` ([Lauf 51921450631](https://github.com/Wertcheck/3D-Immo/actions/runs/51921450631)); Browsertests sind nicht enthalten.
- Prüfsummen belegen, dass Pakete seit dem Sperren unverändert sind, nicht dass sie harmlos sind. Eine Suche nach bekannten Schwachstellen fehlt. `pip` selbst und die Pakete des Runners (PostgreSQL, Node) sind nicht gesperrt.
- Eine eigene Lockdatei nur für den Betrieb (ohne Entwicklungspakete) fehlt.
- Der Secret-Scan kennt nur Muster und prüft nicht die Historie.

## Fehlt

Staging, Deployment, Monitoring, Backups an einem zweiten Ort, Secret-Store, Container, S3 (Q-11).
