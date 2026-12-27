# 3D-Immo

Plattform, die aus Grundrissen, Fotos, Videos und Raumscans editierbare, maßstäbliche 3D-Gebäudemodelle erzeugt und darauf Innenraumgestaltung ermöglicht.

**Status:** Entwicklungsstand, nicht für den Produktivbetrieb freigegeben. Umgesetzt sind Building Model, Geometrie und Exporte, Einrichtungs-Engine, API, Web-App und eine Grundriss-Pipeline für Vorschläge. Nicht umgesetzt: 3D aus Fotos, Videos und Scans, native Apps, Anmeldung über einen echten Anbieter, Abrechnung. Stand je Phase: [Roadmap](docs/process/DEVELOPMENT_ROADMAP.md#umsetzungsstand).

**Nutzung:** Private-First. Aktuelles Ziel ist die private Nutzung durch den Projektinhaber, kein öffentlicher SaaS-Betrieb. Auch der private Betrieb mit eigenen Daten hat noch offene Voraussetzungen: [Private-First-Strategie](docs/process/DEVELOPMENT_ROADMAP.md#private-first-strategie).

| Bereich | Dokumente |
|---|---|
| Produkt | [Vision](docs/product/PRODUCT_VISION.md), [Anforderungen](docs/product/REQUIREMENTS.md) |
| Architektur | [System](docs/architecture/SYSTEM_ARCHITECTURE.md), [Building Model](docs/architecture/BUILDING_MODEL.md), [Rekonstruktion](docs/architecture/RECONSTRUCTION_ARCHITECTURE.md), [Interior](docs/architecture/INTERIOR_DESIGN_ARCHITECTURE.md), [Mobile](docs/architecture/MOBILE_ARCHITECTURE.md), [Backup](docs/architecture/BACKUP_RESTORE.md), [Security](docs/architecture/SECURITY_PRIVACY.md) |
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

## Lokal starten

Voraussetzungen: Linux (x86_64 oder aarch64), Python ab 3.12, PostgreSQL 16, Node 22.

```
python3 -m venv .venv && . .venv/bin/activate
pip install --require-hashes --only-binary :all: -r requirements.lock
python infra/dev/dev.py                      # API, Datenbank, Entwicklungsanmeldung
cd apps/web && npm ci && npm run dev         # http://localhost:5173
```

Der erste Start fragt nach einer Passphrase: Alle Inhalte sind verschlüsselt, und ohne sie und den Wiederherstellungscode sind sie verloren ([ENCRYPTION.md](docs/architecture/ENCRYPTION.md)). Ein Bestand von früher startet erst nach der dort beschriebenen Umstellung.

Die Entwicklungsanmeldung ist nur für den eigenen Rechner gedacht. Details, auch zu Backup und Wiederherstellung: `infra/README.md`, `apps/web/README.md`.

## Prüfen

```
python3 tools/check_foundation.py            # Dokumente, Agenten, Guard; ohne Pakete
python -m pytest packages services tests     # Produkttests
mypy                                         # Typen
cd apps/web && npm test && npm run build
```
