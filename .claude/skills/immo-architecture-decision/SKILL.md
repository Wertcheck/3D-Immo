---
name: immo-architecture-decision
description: 'ADR anlegen oder ändern und Architekturänderungen bewerten. Laden bei Technologiewahl, Schnittstellen- oder Schemaänderung.'
---

# immo-architecture-decision

## Zweck

Nachvollziehbare Entscheidungen, getrennt von offenen Evaluierungen.

## Eingaben

- Problem, Rahmenbedingungen, `docs/architecture/TECHNOLOGY_DECISIONS.md`, bestehende ADRs

## Arbeitsanweisungen

1. Mindestens zwei echte Alternativen nennen, inklusive 'nichts tun', wenn möglich.
2. Nach Eignung, Genauigkeit, Lizenz, Performance, Hardware, Wartbarkeit, Skalierung, Integration und Betriebskosten bewerten; nicht relevante Kriterien benennen statt Punkte zu erfinden.
3. Status setzen: `Vorgeschlagen`, `Angenommen`, `Offen (Evaluierung)`, `Ersetzt durch NNNN`. Ohne Messung keine Performance- oder Genauigkeitsaussage als Tatsache.
4. Revisit-Kriterium angeben. Angenommene ADRs nicht umschreiben, sondern durch neue ersetzen.
5. Index `docs/adr/README.md` und betroffene Architekturdokumente nachziehen.

## Ergebnisse

- ADR nach `docs/adr/0000-template.md`

## Qualitätskriterien

- Entscheidung, Alternativen und Konsequenzen sind widerspruchsfrei zu den Architekturdokumenten

## Zugeordnete Agenten

- immo-lead-architect

## Abhängigkeiten

- immo-dependency-license (bei neuen Abhängigkeiten)

## Grenzen

- Keine Implementierung; Annahme von ADRs mit Kostenfolgen liegt beim Menschen
