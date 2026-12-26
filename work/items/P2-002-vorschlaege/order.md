# P2-002: Grundriss-Vorschläge in der API

- Status: umgesetzt, Security-Befunde behoben (Veto aufgehoben, Schalter standardmässig aus)
- Rolle: immo-platform-engineer (API), danach immo-web-engineer (Oberfläche)
- Phase: 2
- Abhängig von: P2-001, P1-003, P4-003

## Ziel
Ein geprüfter Grundriss (`floorplan`, `ready`) wird auf Wunsch analysiert; der Nutzer sieht die Erkennung über dem Plan und übernimmt sie bewusst als neue Etage. Nichts wird automatisch übernommen.

## Vertrag (`/v1`)
| Route | Rolle | Form |
|---|---|---|
| `POST /assets/{id}/analyses` | Owner, Editor | -> 202 `Analysis`; bereits laufende oder fertige derselben Verfahrensversion wird zurückgegeben (idempotent) |
| `GET /analyses/{id}`, `GET /assets/{id}/analyses` | Owner, Editor | `{id, assetId, status: queued\|running\|done\|failed, method, reason, result, createdAt, finishedAt}`; `result` = Geometrie zur Anzeige `{unit,width,height,walls:[{a:[x,y],b:[x,y],thickness,confidence}],openings:[{kind,a,b,confidence}],rooms:[[[x,y],...]],scaleHints,warnings}` in Koordinaten der aufrechten Originaldarstellung wie `Asset.info` |
| `POST /analyses/{id}/apply` `{buildingId, baseRevision}` | Owner, Editor | -> 201 `{building: BuildingOut, levelId, conflictIds, rejected}`; Gebäude muss im selben Projekt liegen; 409 bei veralteter Basis |

## Vorgaben
- Auflagen aus P1-002: eigene Identität der Automation im Herkunftsnachweis; Autor, Quelle, Methode, Massstabsstatus und Zeit setzt der Server, nichts davon der Client; Annahme durch den angemeldeten Nutzer; alle Konflikte einschliesslich ausgelagerter bleiben über `/conflicts` auffindbar; Bytegrenze für Konflikte; abbrechbarer Prozess mit Gesamtzeitlimit; Kontingent je Mandant und Person.
- Job-Tabelle mit RLS, Lease und Wiederaufnahme nach Absturz (`SKIP LOCKED`), höchstens zwei Versuche. Der CPU-Runner läuft vorerst im API-Dienst oder als eigener Prozess mit demselben Code; die Worker-API über Netz bleibt offen (kein GPU-Worker). Löschung von Datei, Projekt, Mandant beendet und entfernt Jobs und Ergebnisse; Mandantenexport enthält sie.
- Sandbox wie bei der Dateiprüfung (kein Netz, keine Dateien, Limits); Hinweise in `services/workers/floorplan/README.md` und im Test `test_floorplan_sandbox.py`. Ergebnis im Elternprozess mit `Analysis.model_validate_json` prüfen. Texte aus Plänen werden nicht ausgegeben.
- Schalter `IMMO_FLOORPLAN_PROPOSALS`, Standard aus; in `infra/dev` an. Aus: Routen antworten 404 bzw. `GET /v1/features` meldet `{floorplanProposals:false}`.
- Quellverweis: Das Asset wird beim Übernehmen als Quelle im Modell angelegt und mit der Asset-ID verknüpft; Löschen der Datei beendet weiterhin alle Freigaben des Projekts.
- `DeleteSource` nur noch für Owner (Rechtematrix).

## Abnahmekriterien
Isolations- und Rollentest je Route; Ende-zu-Ende-Test Upload -> Analyse -> Übernahme -> Kalibrierung; zweite Übernahme nach Löschung erzeugt Konflikte statt stiller Rückkehr; defekter Plan, Zeitüberschreitung, Prozessabsturz, Löschung während des Laufs; ganze Suite und mypy strict grün.
