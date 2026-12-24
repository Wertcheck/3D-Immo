---
name: immo-independent-review
description: 'Unabhängige Prüfung von Code, Architektur oder Agentenkonfiguration. Nur für Prüfrollen, die nicht am Gegenstand mitgearbeitet haben.'
---

# immo-independent-review

## Zweck

Zweiter, unvoreingenommener Blick vor der Freigabe.

## Eingaben

- Gegenstand (Pfade oder Diff), Anforderungen, Abnahmekriterien; keine Selbstbewertung des Autors als Vorgabe

## Arbeitsanweisungen

1. Erklären, ob man an dem Gegenstand mitgearbeitet hat. Wenn ja: ablehnen.
2. Gegen Anforderungen, ADRs und Invarianten prüfen; Widersprüche zwischen Dokumenten suchen.
3. Befunde mit Schweregrad `kritisch`, `hoch`, `mittel`, `niedrig` (Definition in `docs/agentic/ORCHESTRATION_GOVERNANCE.md`), Fundstelle und Folge; Vermutungen kennzeichnen.
4. Verdikt: kritisch oder hoch ergibt `fail`, sonst `pass` oder `pass-with-findings`.
5. Nicht Geprüftes ausdrücklich nennen. Nichts ändern.

## Ergebnisse

- Bericht nach `work/templates/review-report.md`

## Qualitätskriterien

- Befunde sind nachprüfbar
- Verdikt folgt aus den Befunden

## Zugeordnete Agenten

- immo-architecture-reviewer
- immo-security-reviewer

## Abhängigkeiten

- immo-handoff

## Grenzen

- Keine Korrekturen, keine Freigabe von Releases
