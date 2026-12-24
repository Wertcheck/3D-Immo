# Skill-Bibliothek

14 eigene Skills unter `.claude/skills/<name>/SKILL.md`. Jede Datei enthält Zweck, Eingaben, Arbeitsanweisungen, Ergebnisse, Qualitätskriterien, Agenten, Abhängigkeiten und Grenzen.

| Skill | Zweck | Agenten (ohne `immo-`) | Abhängigkeiten |
|---|---|---|---|
| `immo-handoff` | Verlustfreie Übergaben zwischen Agenten, die sich kein Gedächtnis teilen. | lead-architect, platform-engineer, geometry-engineer, web-engineer, qa-engineer, architecture-reviewer, security-reviewer, reconstruction-engineer, interior-engineer, mobile-engineer | keine |
| `immo-architecture-decision` | Nachvollziehbare Entscheidungen, getrennt von offenen Evaluierungen. | lead-architect | immo-dependency-license (bei neuen Abhängigkeiten) |
| `immo-building-model` | Alle Komponenten behandeln Geometrie gleich. | platform-engineer, geometry-engineer, web-engineer, qa-engineer, architecture-reviewer, reconstruction-engineer, interior-engineer, mobile-engineer | keine |
| `immo-geometry` | Robuste, deterministische Geometrie. | geometry-engineer | immo-building-model, immo-dependency-license |
| `immo-backend-service` | Einheitlicher, testbarer Backend-Code. | platform-engineer | immo-data-persistence, `docs/architecture/SECURITY_PRIVACY.md` |
| `immo-data-persistence` | Daten bleiben mandantengetrennt, versioniert und migrierbar. | platform-engineer | `docs/architecture/SECURITY_PRIVACY.md` |
| `immo-web-3d` | Editierbarer, flüssiger Editor ohne zweite Geometriewahrheit. | web-engineer | immo-building-model |
| `immo-reconstruction-eval` | Verfahren werden nach Messung gewählt, nicht nach Demo. | reconstruction-engineer | immo-dependency-license, immo-building-model |
| `immo-interior-design` | Einrichtung bleibt editierbar, regelgeprüft und von der Geometrie getrennt. | interior-engineer | immo-building-model, immo-dependency-license |
| `immo-mobile-capture` | Beide Plattformen liefern ein gemeinsames, ehrliches Capture-Format. | mobile-engineer | immo-building-model, `docs/architecture/SECURITY_PRIVACY.md` |
| `immo-security-privacy` | Risiken früh erkennen und das Security-Veto begründen. | security-reviewer | immo-independent-review |
| `immo-test-quality-gates` | Messbare Abnahme statt Eindruck. | qa-engineer | immo-handoff |
| `immo-independent-review` | Zweiter, unvoreingenommener Blick vor der Freigabe. | architecture-reviewer, security-reviewer | immo-handoff |
| `immo-dependency-license` | Keine Lizenzfallen in einem kommerziellen SaaS. | lead-architect, platform-engineer, geometry-engineer, web-engineer, qa-engineer, reconstruction-engineer, interior-engineer, mobile-engineer | keine |

## Aufnahmekriterien für neue Skills

Ein Skill entsteht nur, wenn er wiederholt gebraucht wird, projektspezifisches Wissen oder einen prüfbaren Ablauf enthält und nicht in ein bestehendes Dokument gehört. Fachwissen, das das Modell ohnehin hat, wird nicht nacherzählt.

## Bewusst nicht als eigener Skill

| Thema | Wo stattdessen |
|---|---|
| ML und GPU | `immo-reconstruction-eval` |
| Photogrammetrie, Computer Vision | `immo-reconstruction-eval` |
| Material und Beleuchtung | `immo-interior-design` |
| Performance | `immo-test-quality-gates`, `immo-web-3d` |
| Code Review und Architekturprüfung | `immo-independent-review` |

## Pflege

Änderung durch den Lead, Prüfung durch `immo-architecture-reviewer`, danach `python3 tools/check_foundation.py`. Skills, die sich im Einsatz nicht bewähren, werden geändert oder entfernt. Trigger-Treffsicherheit ist noch nicht evaluiert.
