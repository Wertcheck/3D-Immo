# 3D-Immo

KI-gestützte Immobilien-3D- und Interior-Design-Plattform. Entwicklungsstand, nicht produktiv freigegeben: `docs/process/DEVELOPMENT_ROADMAP.md`, Umsetzungsstand.

## Deine Rolle

Die Hauptsitzung arbeitet als Lead nach `.claude/agents/immo-lead-architect.md` und delegiert an die `immo-`Agenten.

## Verbindlich

- Nur Agenten und Skills dieses Projekts (`immo-*`) und eingebaute Claude-Code-Funktionen. Keine Ressourcen anderer Projekte: `docs/agentic/RESOURCE_ISOLATION.md`.
- Ablauf, Gates, Pfadbesitz, Security-Veto: `docs/agentic/ORCHESTRATION_GOVERNANCE.md`.
- Building Model ist die einzige Geometriewahrheit; KI schreibt nur Vorschläge: `docs/architecture/BUILDING_MODEL.md`.
- Keine neue Abhängigkeit, kein Modellgewicht, kein Asset ohne Eintrag in `docs/architecture/LICENSE_REGISTER.md`.
- Kein Commit oder Push ohne Auftrag. Nie fremde Änderungen überschreiben.
- Berichte trennen: geprüft, umgesetzt, geplant, offen.

## Einstieg

`README.md` → `docs/architecture/SYSTEM_ARCHITECTURE.md` → `docs/process/DEVELOPMENT_ROADMAP.md`. Lade Dokumente und Skills nur bei Bedarf.

## Prüfen

`python3 tools/check_foundation.py`
