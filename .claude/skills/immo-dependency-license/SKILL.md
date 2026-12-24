---
name: immo-dependency-license
description: 'Neue Bibliothek, Modellgewichte, Datensatz oder Asset prüfen, bevor es ins Projekt kommt.'
---

# immo-dependency-license

## Zweck

Keine Lizenzfallen in einem kommerziellen SaaS.

## Eingaben

- Name, Version, Quelle, Verwendungszweck (Server, Client-Auslieferung, Forschung)

## Arbeitsanweisungen

1. Lizenz an der Primärquelle lesen; Code, Gewichte, Trainingsdaten und gebündelte Komponenten getrennt.
2. GPL/AGPL, nichtkommerziell, 'source available' und unklare Lizenzen: nicht ohne menschliche Entscheidung.
3. Wartungsstand, bekannte Schwachstellen, Hardwarebedarf notieren.
4. Eintrag für `docs/architecture/LICENSE_REGISTER.md` mit Datum und URL. Nur der Lead schreibt die Datei; andere Rollen liefern den Eintrag im Bericht.

## Ergebnisse

- Registereintrag mit `erlaubt`, `Auflagen`, `nur Forschung`, `verboten`, `ungeklärt`

## Qualitätskriterien

- Ohne Primärquelle gilt `ungeklärt`

## Zugeordnete Agenten

- immo-lead-architect
- immo-platform-engineer
- immo-geometry-engineer
- immo-web-engineer
- immo-qa-engineer
- immo-reconstruction-engineer
- immo-interior-engineer
- immo-mobile-engineer

## Abhängigkeiten

- keine

## Grenzen

- Ersetzt keine juristische Prüfung
