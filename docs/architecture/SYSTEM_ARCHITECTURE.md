# Systemarchitektur

Status: Zielarchitektur; was davon umgesetzt ist, steht in der [Roadmap, Umsetzungsstand](../process/DEVELOPMENT_ROADMAP.md#umsetzungsstand). Entscheidungen: [TECHNOLOGY_DECISIONS.md](TECHNOLOGY_DECISIONS.md).

## Überblick

```mermaid
flowchart TB
  subgraph Clients
    W[Web-App: React, TypeScript, Three.js]
    N[iOS / Android, ab Phase 7]
  end
  W & N -->|HTTPS, OpenAPI| API
  subgraph Backend
    API[FastAPI: modularer Monolith]
    DB[(PostgreSQL)]
    Q[[Job-Queue]]
  end
  API --> DB
  API --> Q
  API -->|signierte URLs| S[(Object Storage, S3-API)]
  W & N -->|Upload / Download| S
  CPU[CPU-Worker: Parsing, Video-Prüfung und Frames, Export] -->|interne Worker-API| API
  GPU[GPU-Worker: Rekonstruktion] -->|interne Worker-API| API
  AI[KI-Worker: Design-Agent] -->|interne Worker-API| API
  CPU & GPU & AI --> S
  AI --> LLM[Modellanbieter hinter Adapter]
  API --> IdP[OIDC-Provider]
```

## Worker-Protokoll

Nur das Backend greift auf Datenbank und Queue zu. Worker holen Arbeit über eine interne, nicht öffentlich erreichbare API:

1. `claim`: Worker authentifiziert sich mit einer Identität je Queue-Typ und erhält Job, Lease, Job-Token und signierte URLs nur für diesen Job.
2. `heartbeat`: verlängert die Lease; die Antwort meldet einen Abbruchwunsch. `heartbeat` liefert dabei neue signierte URLs (Gültigkeit höchstens 5 Minuten).
3. `complete` oder `fail`: Ergebnis wird validiert; bei abgelaufener Lease verworfen.

Schutz gegen einen kompromittierten Worker: höchstens so viele gleichzeitige Leases wie seine Kapazität, kurzlebige und widerrufbare Worker-Identität, Protokoll und Alarm bei auffälliger `claim`-Rate. Ein Test belegt die Begrenzung.

Der KI-Worker stellt Raum-, Katalog- und Regelabfragen über dieselbe API. Sein Job-Token gilt für genau einen Mandanten und eine Variante.

## Backend-Module

| Modul | Verantwortung |
|---|---|
| `identity` | Organisationen, Mitgliedschaften, Rollen |
| `projects` | Projekte, Freigaben |
| `assets` | Uploads, Prüfung, Derivate, Löschung |
| `building` | Revisionen, Operationen, Proposals (nutzt `packages/building-model`) |
| `reconstruction` | Jobs, Kandidaten, Konflikte |
| `interior` | Varianten, Scene Graph, Regeln |
| `catalog` | Möbel, Materialien, Lizenzen |
| `export` | Datenexport der Organisation; glTF und PDF/SVG erzeugt heute `interior` (`designs`), später IFC/USDZ |
| `billing` | Kontingente, ab Phase 8 |
| `backup` | Kommandozeilenwerkzeuge für Backup und Wiederherstellung ([BACKUP_RESTORE.md](BACKUP_RESTORE.md)) sowie für Schlüssel und Umstellung ([ENCRYPTION.md](ENCRYPTION.md)); Löschjournal, Schlüsselbund und Verschlüsselung gehören zum API-Kern |

Module greifen nur über öffentliche Schnittstellen aufeinander zu. Die erlaubten Richtungen stehen in `services/api/tests/test_api_boundaries.py`.

## Video-Ingest

`assets` nimmt Videos mehrteilig direkt in den Object Storage (Quarantäne). Ein CPU-Worker prüft und bereinigt in der Sandbox (ohne Ton und Standortdaten) und erzeugt Keyframes; ein GPU-Worker rekonstruiert; `reconstruction` legt Kandidat und Proposal an. Jeder Schritt ist ein eigener idempotenter Job, damit ein Fehler nicht das ganze Video neu verarbeitet. Details: [RECONSTRUCTION_ARCHITECTURE.md](RECONSTRUCTION_ARCHITECTURE.md).

## Web-App und responsive UX

- Zustände getrennt: Serverzustand, Editorzustand (Operationen, Undo/Redo), Ansicht.
- 2D-Plan, Dollhouse und Rundgang sind Ansichten desselben Modells.
- Smartphone: ansehen, Fotos und Videos hochladen, Möbel grob anordnen (Kommentieren ist offen, Q-20). Präzise Geometriebearbeitung ist Desktop-Funktion.
- Rendering: WebGL2 als Basis, WebGPU optional; Meshes clientseitig aus dem Modell, große Assets als glTF mit LOD. Das gilt für Owner und Editoren; Viewer und Linkempfänger erhalten serverseitig erzeugte Objekte.

## API

- REST mit OpenAPI, Pfadversion `/v1`, Fehler nach RFC 9457, Cursor-Pagination.
- Modelländerung: `POST /v1/buildings/{id}/operations` mit `baseRevision`; Konflikt = 409.
- Jobs: `202` mit Job-Ressource; Status per Polling, später Server-Sent Events.
- Idempotenzschlüssel für Uploads und Jobstarts.

## Versionierung

Vier unabhängige Achsen: API-Version, Modellschema, Revisionen (Gebäude, Design), Pipeline- und Modellgewicht-Version.

## Freigaben

`projects` verwaltet Freigaben als Positivliste einzelner abgeleiteter Objekte eines Stands. Empfänger erhalten nie das Building Model selbst, sondern eine serverseitig erzeugte, von Quellangaben bereinigte Darstellung (z. B. glTF). Auslieferung nur nach serverseitiger Prüfung; Original-Video-Upload und Quellvideo sind nie Teil eines Freigabelinks, das bereinigte Quellvideo hat einen getrennten Vorgang. Regeln: [SECURITY_PRIVACY.md](SECURITY_PRIVACY.md), Abschnitt Freigaben.

Vorschauen, Texturvarianten und Bereinigungsstatus verantwortet das Modul `assets` mit einem CPU-Worker in der Sandbox. Viewer erhalten nur serverseitig erzeugte, freigegebene Objekte, nie das Building Model; die Positivliste führt `projects`. Originaldateien und Fototexturen liefert die API nur rollenabhängig aus: serverseitige Vorschau bzw. bereinigte Variante ([SECURITY_PRIVACY.md](SECURITY_PRIVACY.md), Abschnitte Rechtematrix und Fototexturen). Umgesetzt sind Vorschau und rollenabhängige Auslieferung für Grundrisse und Fotos; Texturvarianten, Bereinigung und Freigabe von Bildern fehlen.

## Export

glTF/GLB (Darstellung), PDF/SVG (Plan) ab Phase 4; IFC und USDZ später. Exporte nennen Revision, Maßstabsstatus und Unverbindlichkeit. Modell- und Planexporte enthalten weder Quellmedien noch Verweise darauf (Quell-IDs, Zeitbereiche, Speicherpfade); der vollständige Datenexport eines Mandanten ist davon getrennt und kein Freigabeweg.

## Monitoring und Skalierung

- Strukturierte Logs ohne Personenbezug, Traces (OpenTelemetry), Metriken je Route und Job.
- Fachmetriken: Jobdauer, Fehlerquote, GPU-Minuten, LLM-Kosten, Korrekturrate.
- Skalierung: API zustandslos; Worker nach Queue-Tiefe; DB vertikal, dann Read-Replicas. Kein Microservice-Schnitt ohne gemessenen Grund.

## Querschnitt

Security und Mandanten: [SECURITY_PRIVACY.md](SECURITY_PRIVACY.md). Domäne: [BUILDING_MODEL.md](BUILDING_MODEL.md), [INTERIOR_DESIGN_ARCHITECTURE.md](INTERIOR_DESIGN_ARCHITECTURE.md), [RECONSTRUCTION_ARCHITECTURE.md](RECONSTRUCTION_ARCHITECTURE.md), [MOBILE_ARCHITECTURE.md](MOBILE_ARCHITECTURE.md).
