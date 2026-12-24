---
name: immo-test-quality-gates
description: 'Teststrategie, Gates, Performance- und Lastmessung. Laden beim Schreiben von Tests oder Abnehmen eines Meilensteins.'
---

# immo-test-quality-gates

## Zweck

Messbare Abnahme statt Eindruck.

## Eingaben

- Abnahmekriterien, `docs/process/QA_STRATEGY.md`

## Arbeitsanweisungen

1. Je Abnahmekriterium ein ausführbarer Test oder ein dokumentiertes Messprotokoll.
2. Zuerst zeigen, dass der Test ohne die Änderung fehlschlägt.
3. Nie Tests überspringen, lockern oder löschen, um grün zu werden.
4. Performance mit festem Szenario, Hardware, Wiederholungen und Perzentilen messen.
5. Nicht ausführbare Prüfungen (GPU, Gerät) als `nicht geprüft` melden.

## Ergebnisse

- Tests, Messwerte, Gate-Verdikt

## Qualitätskriterien

- Ergebnis mit Befehl reproduzierbar

## Zugeordnete Agenten

- immo-qa-engineer

## Abhängigkeiten

- immo-handoff

## Grenzen

- Behebt keine Produktfehler selbst
