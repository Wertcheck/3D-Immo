# ADR-0005: Python/FastAPI und PostgreSQL; PostGIS nur bei Bedarf

- Status: Vorgeschlagen (wartet auf Zustimmung des Auftraggebers)
- Datum: 2026-12-24

## Kontext

ML-Ökosystem ist Python; Daten sind relational mit dokumentartigen Modellsnapshots.

## Entscheidung

FastAPI, PostgreSQL (JSONB für Snapshots), S3-kompatibler Storage. PostGIS wird erst aktiviert, wenn Geosuche oder räumliche Abfragen es brauchen: Gebäudegeometrie liegt in lokalen Koordinaten und wird in der Anwendung berechnet.

## Alternativen

- TypeScript-Backend: eine Sprache mit dem Web, aber ML bleibt Python
- Dokumentendatenbank: schwächere Mandanten- und Integritätsgarantien
- PostGIS von Beginn an: zusätzliche Abhängigkeit ohne aktuellen Anwendungsfall

## Konsequenzen

Zwei Sprachen; Typen werden aus OpenAPI und Modellschema generiert.

## Neu bewerten, wenn

Standortsuche oder mandantenübergreifende Geoabfragen kommen hinzu.

## Nachtrag 2026-12-25

Umgesetzt mit FastAPI und PostgreSQL 16 ohne PostGIS. Abweichung: Die Typen der Web-App (`apps/web/src/api`, `src/model/types.ts`) sind von Hand geschrieben, nicht generiert, weil Operationen im OpenAPI-Schema untypisiert sind; das Modell prüft sie selbst. Absicherung: Vertragstest gegen das OpenAPI-Schema (in der CI) und E2E gegen die echte API (nur von Hand, die CI startet keinen Browser).
