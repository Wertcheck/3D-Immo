# 3D-Immo

Plattform, die aus Grundrissen, Fotos, Videos und Raumscans editierbare, maßstäbliche 3D-Gebäudemodelle erzeugt und darauf Innenraumgestaltung ermöglicht.

**Status:** Projektfundament. Es ist keine Produktfunktion implementiert.

| Bereich | Dokumente |
|---|---|
| Produkt | [Vision](docs/product/PRODUCT_VISION.md), [Anforderungen](docs/product/REQUIREMENTS.md) |
| Architektur | [System](docs/architecture/SYSTEM_ARCHITECTURE.md), [Building Model](docs/architecture/BUILDING_MODEL.md), [Rekonstruktion](docs/architecture/RECONSTRUCTION_ARCHITECTURE.md), [Interior](docs/architecture/INTERIOR_DESIGN_ARCHITECTURE.md), [Mobile](docs/architecture/MOBILE_ARCHITECTURE.md), [Security](docs/architecture/SECURITY_PRIVACY.md) |
| Entscheidungen | [Technologien](docs/architecture/TECHNOLOGY_DECISIONS.md), [Lizenzen](docs/architecture/LICENSE_REGISTER.md), [ADRs](docs/adr/README.md) |
| Agentic Coding | [Agenten](docs/agentic/AGENT_ARCHITECTURE.md), [Skills](docs/agentic/SKILL_ARCHITECTURE.md), [Orchestrierung](docs/agentic/ORCHESTRATION_GOVERNANCE.md), [Isolation](docs/agentic/RESOURCE_ISOLATION.md) |
| Prozess | [Roadmap](docs/process/DEVELOPMENT_ROADMAP.md), [QA](docs/process/QA_STRATEGY.md), [Risiken](docs/process/RISKS_AND_OPEN_QUESTIONS.md) |

## Struktur

```
apps/web, apps/mobile      Clients
services/api, workers      Backend und Worker
packages/                  building-model, geometry, interior-engine
infra/  tests/  research/  Betrieb, übergreifende Tests, Evaluierungen
.claude/                   Agenten, Skills, Guard
work/                      Aufträge und Übergaben
tools/                     Prüfskripte
```

## Fundament prüfen

```
python3 tools/check_foundation.py
```
