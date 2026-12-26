# ADR-0001: Modularer Monolith mit getrennten Workern

- Status: Vorgeschlagen (wartet auf Zustimmung des Auftraggebers)
- Datum: 2026-12-24

## Kontext

Kleines Team, unklare Lastprofile, sehr unterschiedliche Ressourcenprofile von API und GPU-Arbeit.

## Entscheidung

Ein FastAPI-Deployment mit strikten Modulgrenzen; Rekonstruktion, Export und KI laufen als eigene Worker-Prozesse.

## Alternativen

- Microservices je Domäne: unabhängige Skalierung, aber hoher Betriebs- und Vertragsaufwand
- Alles in einem Prozess: am einfachsten, aber GPU-Arbeit blockiert und skaliert falsch

## Konsequenzen

Modulgrenzen müssen in CI geprüft werden.

## Neu bewerten, wenn

Ein Modul braucht nachweislich eigene Skalierung oder eigenes Deployment.

## Nachtrag 2026-12-25

Umgesetzt als ein FastAPI-Dienst. Rechnen (Modell, Export, Vorschläge für Einrichtung) läuft in abbrechbaren Kindprozessen dieses Dienstes, Dateien verarbeitet ein abgeschotteter Kindprozess; einen eigenen Export-Worker gibt es nicht. Der Läufer für Grundrissanalysen kann getrennt gestartet werden (`python -m immo_api.jobs`). Die Modulgrenzen prüft `services/api/tests/test_api_boundaries.py`.
