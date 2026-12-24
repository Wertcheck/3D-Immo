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
