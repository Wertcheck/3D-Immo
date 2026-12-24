# ADR-0009: Gemeinsames Schema mit Row-Level Security

- Status: Vorgeschlagen (wartet auf Zustimmung des Auftraggebers)
- Datum: 2026-12-24

## Kontext

SaaS mit vielen kleinen Mandanten.

## Entscheidung

`tenant_id` in jeder Mandantentabelle, RLS zusätzlich zur Autorisierung in der API, Object-Storage-Präfix je Mandant.

## Alternativen

- Schema oder Datenbank je Mandant: stärkere Trennung, teure Migrationen
- Nur Anwendungsfilter: ein Fehler genügt für ein Leck

## Konsequenzen

Verbindungen müssen den Mandantenkontext sicher setzen und zurücksetzen.

## Neu bewerten, wenn

Ein Kunde verlangt physische Trennung.
