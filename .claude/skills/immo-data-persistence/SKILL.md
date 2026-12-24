---
name: immo-data-persistence
description: 'PostgreSQL, Migrationen, Row-Level Security, Revisionsspeicher, Object Storage. Laden bei Schema- oder Speicheränderungen.'
---

# immo-data-persistence

## Zweck

Daten bleiben mandantengetrennt, versioniert und migrierbar.

## Eingaben

- Datenanforderung, bestehende Migrationen

## Arbeitsanweisungen

1. Jede Mandantentabelle: `tenant_id`, RLS-Policy, Index; Anwendungsrolle ohne BYPASSRLS.
2. Revisionen unveränderlich; Löschung nach Datenschutzfrist ist die dokumentierte Ausnahme.
3. Migrationen expand/contract, vorwärts getestet; destruktive Schritte brauchen menschliche Freigabe.
4. Große Dateien in S3-kompatiblen Storage, in der DB nur Referenz, Prüfsumme, Größe, Typ.
5. PostGIS erst aktivieren, wenn eine konkrete Abfrage es braucht (ADR-0005).

## Ergebnisse

- Migration plus Isolations- und Migrationstest

## Qualitätskriterien

- Test mit zweitem Mandanten findet nichts
- Migration läuft auf leerer und befüllter DB

## Zugeordnete Agenten

- immo-platform-engineer

## Abhängigkeiten

- `docs/architecture/SECURITY_PRIVACY.md`

## Grenzen

- Kein Infrastruktur-Provisioning in Produktivumgebungen
