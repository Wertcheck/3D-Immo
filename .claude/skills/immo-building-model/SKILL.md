---
name: immo-building-model
description: 'Vertrag des Building Models: Einheiten, Herkunft, Konfidenz, Revisionen, Operationen. Laden bei jeder Arbeit, die das Modell liest, schreibt oder migriert.'
---

# immo-building-model

## Zweck

Alle Komponenten behandeln Geometrie gleich.

## Eingaben

- `docs/architecture/BUILDING_MODEL.md`, Schema unter `packages/building-model/`

## Arbeitsanweisungen

1. Längen als Ganzzahl-Millimeter, Z-up, Umrechnung nur in Adaptern.
2. Jedes neue Maßfeld bekommt `provenance`, `confidence`, `verification`.
3. Änderungen nur als benannte Operation mit Basisrevision und Autor. Pipelines und KI liefern `Proposal`.
4. Werte mit `verification != unverified` nie automatisch ändern.
5. Schemaänderung: Version erhöhen, Vorwärtsmigration mit Testfall, ADR prüfen.

## Ergebnisse

- Schema-/Operationsänderung samt Invariantentests

## Qualitätskriterien

- Invarianten aus dem Dokument sind als Tests vorhanden und grün
- Serialisierung ist deterministisch

## Zugeordnete Agenten

- immo-platform-engineer
- immo-geometry-engineer
- immo-web-engineer
- immo-qa-engineer
- immo-architecture-reviewer
- immo-reconstruction-engineer
- immo-interior-engineer
- immo-mobile-engineer

## Abhängigkeiten

- keine

## Grenzen

- Regelt nicht die Einrichtung (immo-interior-design)
