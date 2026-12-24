# Agentenarchitektur

10 eigene Agenten unter `.claude/agents/`. Die maßgebliche Definition ist die jeweilige Datei; diese Seite erklärt den Zuschnitt.

## Organisation

```mermaid
flowchart TB
  H[Mensch: Auftraggeber] --> L[immo-lead-architect]
  L --> P[platform] & G[geometry] & W[web]
  L --> R[reconstruction] & I[interior] & M[mobile]
  L --> Q[qa]
  L --> AR[architecture-reviewer] & SR[security-reviewer]
```

## Agenten

| Agent | Aktivierung | Rolle | Schreibbereich | Zugriff |
|---|---|---|---|---|
| `immo-lead-architect` | Kern | Technische Gesamtkoordination und Agentic-Systems-Architektur. | docs/, .claude/, work/, CLAUDE.md | schreibend |
| `immo-platform-engineer` | Kern | Backend-, Daten- und Infrastrukturentwicklung. | services/api/, infra/ | schreibend |
| `immo-geometry-engineer` | Kern | Geometrie- und Domänenmodell. | packages/building-model/, packages/geometry/ | schreibend |
| `immo-web-engineer` | Kern | Frontend, UI/UX und 3D-Engine im Browser. | apps/web/ | schreibend |
| `immo-qa-engineer` | Kern | QA, Testautomatisierung und Performance. | tests/, tools/ | schreibend |
| `immo-architecture-reviewer` | Kern | Independent Architecture & Code Review. | keine (nur lesend) | nur lesend |
| `immo-security-reviewer` | Kern (bei sicherheitsrelevanten Änderungen Pflicht) | Security und Privacy. | keine (nur lesend) | nur lesend |
| `immo-reconstruction-engineer` | Bei Bedarf (Phase 0, 2, 3) | Computer Vision, AI Engineering und 3D-Rekonstruktion. | services/workers/ (ohne design/), research/ | schreibend |
| `immo-interior-engineer` | Bei Bedarf (Phase 5, 6; Spike in Phase 0) | Interior Design Engine und AI Interior Design. | packages/interior-engine/, services/workers/design/ | schreibend |
| `immo-mobile-engineer` | Bei Bedarf (Phase 7; Spikes in Phase 0) | Mobile Engineering und AR. | apps/mobile/ | schreibend |

"Kern" heißt: Teil jedes normalen Arbeitsablaufs. Agenten sind keine dauerlaufenden Prozesse; jeder Aufruf startet eine eigene Instanz mit eigenem Kontext.

## Skill-Zuordnung

| Agent | Skills |
|---|---|
| `immo-lead-architect` | `immo-handoff`, `immo-architecture-decision`, `immo-dependency-license` |
| `immo-platform-engineer` | `immo-handoff`, `immo-backend-service`, `immo-data-persistence`, `immo-building-model`, `immo-dependency-license` |
| `immo-geometry-engineer` | `immo-handoff`, `immo-building-model`, `immo-geometry`, `immo-dependency-license` |
| `immo-web-engineer` | `immo-handoff`, `immo-web-3d`, `immo-building-model`, `immo-dependency-license` |
| `immo-qa-engineer` | `immo-handoff`, `immo-test-quality-gates`, `immo-building-model`, `immo-dependency-license` |
| `immo-architecture-reviewer` | `immo-handoff`, `immo-independent-review`, `immo-building-model` |
| `immo-security-reviewer` | `immo-handoff`, `immo-security-privacy`, `immo-independent-review` |
| `immo-reconstruction-engineer` | `immo-handoff`, `immo-reconstruction-eval`, `immo-building-model`, `immo-dependency-license` |
| `immo-interior-engineer` | `immo-handoff`, `immo-interior-design`, `immo-building-model`, `immo-dependency-license` |
| `immo-mobile-engineer` | `immo-handoff`, `immo-mobile-capture`, `immo-building-model`, `immo-dependency-license` |

Vorgeladen wird nur `immo-handoff`; alles Weitere lädt der Agent bei Bedarf.

## Zuschnittsentscheidungen

| Vorgeschlagene Verantwortung | Entscheidung | Grund |
|---|---|---|
| Lead und Agentic Systems Architect | zusammengelegt | Agentenkonfiguration ändert sich selten und hängt an denselben Entscheidungen |
| Computer Vision/AI und Photogrammetry | zusammengelegt (`reconstruction`) | gleiche Daten, Metriken, GPU-Umgebung |
| Interior Engine und AI Interior Design | zusammengelegt (`interior`) | KI arbeitet ausschließlich über die Werkzeuge der Engine |
| Backend, Database, Infrastructure | zusammengelegt (`platform`) | im Monolithen eng gekoppelt |
| QA und Performance | zusammengelegt (`qa`) | beides ist messbare Abnahme |
| Security | eigene, nur lesende Rolle | Vetorecht braucht Unabhängigkeit |
| Architecture Review | eigene, nur lesende Rolle | Autor darf sich nicht selbst prüfen |

Teilen, wenn: eine Rolle regelmäßig zwei parallele Aufträge blockiert oder ihr Kontext für zwei Fachgebiete nicht reicht.

## Aufruf

Die Hauptsitzung übernimmt nach `CLAUDE.md` die Lead-Rolle und delegiert per Agent-Werkzeug. Alternativ startet `claude --agent immo-lead-architect` die Sitzung direkt in dieser Rolle. Nur der Lead delegiert; andere Agenten haben das Agent-Werkzeug nicht.

## Grenzen dieser Architektur

- "Nur lesend" ist durch die Werkzeugliste erzwungen, der **Schreibbereich** schreibender Agenten dagegen nur als Regel.
- Prüfrollen nutzen dasselbe Basismodell wie die Autoren: frischer Kontext, aber keine vollständige Unabhängigkeit. Kritische Freigaben prüft zusätzlich ein Mensch.
- Die Definitionen sind noch in keinem Implementierungsauftrag erprobt.
