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
