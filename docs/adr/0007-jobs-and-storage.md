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
