---
name: immo-handoff
description: 'Auftrags-, Übergabe- und Berichtsformat dieses Projekts. Laden beim Annehmen, Abschließen oder Weitergeben eines Arbeitsauftrags.'
---

# immo-handoff

## Zweck

Verlustfreie Übergaben zwischen Agenten, die sich kein Gedächtnis teilen.

## Eingaben

- Arbeitsauftrag nach `work/templates/work-order.md`

## Arbeitsanweisungen

1. Auftrag vollständig lesen. Fehlt Ziel, Pfadbereich oder Abnahmekriterium: nicht raten, als `blocked` zurückmelden.
2. Nur in den im Auftrag genannten Pfaden schreiben. Ausgangszustand mit `git status` festhalten, falls Bash verfügbar ist.
3. Bericht nach `work/templates/handoff-report.md` zurückgeben. Jede Aussage als `geprüft` (mit Befehl und Ergebnis), `umgesetzt, ungeprüft`, `geplant` oder `offen` kennzeichnen.
4. Abweichungen vom Auftrag und Nebenbefunde getrennt aufführen, Nebenbefunde nicht selbst beheben.

## Ergebnisse

- Übergabebericht; Status `done`, `blocked` oder `needs-decision`

## Qualitätskriterien

- Keine Erfolgsmeldung ohne Beleg
- Ein Leser ohne Vorwissen kann weiterarbeiten

## Zugeordnete Agenten

- immo-lead-architect
- immo-platform-engineer
- immo-geometry-engineer
- immo-web-engineer
- immo-qa-engineer
- immo-architecture-reviewer
- immo-security-reviewer
- immo-reconstruction-engineer
- immo-interior-engineer
- immo-mobile-engineer

## Abhängigkeiten

- keine

## Grenzen

- Ersetzt keine Prüfung und keine Freigabe
