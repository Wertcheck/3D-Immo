# ADR-0009: Gemeinsames Schema mit Row-Level Security

- Status: Vorgeschlagen (wartet auf Zustimmung des Auftraggebers)
- Datum: 2026-12-24

## Kontext

SaaS mit vielen kleinen Mandanten.

## Entscheidung

`tenant_id` in jeder Mandantentabelle, RLS zusätzlich zur Autorisierung in der API, Object-Storage-Präfix je Mandant.

Zugriffe, bei denen der Mandant noch unbekannt ist (Auflösen eines Freigabe-Tokens, Mitgliedschaft beim Login, Job-`claim` eines Workers), laufen über eng begrenzte `SECURITY DEFINER`-Funktionen mit festem `search_path`, die nur die nötigen IDs samt `tenant_id` liefern. Weil `FORCE ROW LEVEL SECURITY` auch den Tabellenbesitzer bindet, gehören die Funktionen einer eigenen Rolle (`NOLOGIN`, ohne `SUPERUSER` und `BYPASSRLS`) mit eng begrenzter Policy je benötigter Tabelle (für `claim` auch `UPDATE`); `EXECUTE` wird `PUBLIC` entzogen und nur der Anwendungsrolle gewährt. Danach wird `SET LOCAL` gesetzt. Keine Rolle mit `BYPASSRLS`; je Funktion ein Negativtest.

## Alternativen

- Schema oder Datenbank je Mandant: stärkere Trennung, teure Migrationen
- Nur Anwendungsfilter: ein Fehler genügt für ein Leck

## Konsequenzen

Verbindungen müssen den Mandantenkontext sicher setzen und zurücksetzen.

## Neu bewerten, wenn

Ein Kunde verlangt physische Trennung.
