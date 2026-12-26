# ADR-0007: Job-Queue in PostgreSQL; S3-API ohne MinIO

- Status: Vorgeschlagen
- Datum: 2026-12-24

## Kontext

Rekonstruktionen dauern Minuten und müssen wiederholbar und abbrechbar sein.

## Entscheidung

Zunächst Queue in PostgreSQL mit Idempotenz, Leases und Retry hinter einer eigenen Schnittstelle. Worker greifen nicht auf die Datenbank zu, sondern nutzen die interne Worker-API (claim, heartbeat, complete). Storage nur über die S3-API; MinIO CE wird nicht verwendet (archiviert).

## Alternativen

- Celery mit Valkey: bewährt, zusätzlicher Dienst
- Temporal: starke Workflows, hoher Betriebsaufwand
- Cloud-Queue: wenig Betrieb, Anbieterbindung

## Konsequenzen

Queue-Bibliothek ist noch zu wählen und zu prüfen.

## Neu bewerten, wenn

Mehrstufige Workflows oder hoher Durchsatz überfordern die DB-Queue.

## Nachtrag 2026-12-25

Eine Queue-Bibliothek wurde nicht gewählt: Die Warteschlange ist eigenes SQL (`analyses`, `SKIP LOCKED`, Lease).

Zwei Arten von Workern werden getrennt:
- **CPU-Läufer der Grundrissanalyse** (`immo_api.jobs`): Teil des vertrauenswürdigen API-Dienstes, greift direkt auf Datenbank und Speicher zu. Nicht vertrauenswürdige Dateien verarbeitet nur ein abgeschotteter Kindprozess ohne Netz, Dateien und Geheimnisse. Lease und höchstens zwei Versuche; kein Heartbeat, weil die Rechenzeit unter der Lease liegt.
- **GPU- und KI-Worker** (noch nicht vorhanden): Für sie gilt die Entscheidung unverändert, also kein Datenbankzugriff, sondern claim, heartbeat und complete über das Netz.

Speicher: Umgesetzt ist eine Schnittstelle mit Dateisystem-Adapter; Uploads laufen signiert durch die API statt direkt zum Objektspeicher. Der S3-Adapter fehlt (Q-11).
