# Orchestrierung und Governance

Verbindlich für alle Agenten. Koordinator ist der Lead.

## Stufen

| # | Stufe | Verantwortlich | Ergebnis | Weiter, wenn |
|---|---|---|---|---|
| 1 | Analyse | Lead oder Fachrolle | Befund, betroffene Pfade | Problem und Abnahmekriterien stehen |
| 2 | Architekturentscheidung | Lead | ADR oder "keine nötig" | ADR angenommen, falls nötig |
| 3 | Implementierung | Fachrolle | Änderung und Komponententests | Übergabebericht vollständig |
| 4 | Tests | `immo-qa-engineer` | Gate-Verdikt | `pass` |
| 5 | Unabhängige Prüfung | Architektur- und ggf. Security-Reviewer | Prüfbericht | kein `fail`, kein `veto` |
| 6 | Freigabe | Mensch | Commit, Merge, Release | ausdrückliche Zustimmung |

Kleine Änderungen (Tippfehler, reine Doku ohne Entscheidung) dürfen Stufe 2 und 4 überspringen; das wird im Bericht genannt. Stufe 5 und 6 entfallen nie für Code.

## Aufgabenverteilung

- Jeder Auftrag liegt als `work/items/<ID>-<kurzname>/order.md` vor (Vorlage `work/templates/work-order.md`); Berichte liegen daneben. Das ist die einzige Aufgaben-Queue des Projekts.
- ID: `P<Phase>-<laufende Nummer>`, z. B. `P0-003`.
- Zustände: `open` → `in-progress` → `in-review` → `done`; außerdem `blocked`, `needs-decision`.

## Abhängigkeiten und Parallelisierung

- Parallel nur bei disjunkten Schreibpfaden **und** stabilem Vertrag (API, Modellschema).
- Verträge (Schema, OpenAPI, Capture-Format) werden zuerst festgelegt, dann parallel implementiert.
- Höchstens drei schreibende Agenten gleichzeitig; Prüfer beliebig.
- Schreiben zwei Agenten parallel, arbeitet jeder in einem eigenen Worktree unter diesem Repository. Worktrees setzen einen Commit voraus (vorhanden seit `da6ce56`) und enthalten nur committete Stände; bei uncommitteten Änderungen schreibt nur ein Agent zur Zeit.
- Rückführung: Der Agent lässt die Änderungen im Worktree; nach Prüfung überträgt der Lead sie als Diff in den Arbeitsbranch. Bei Konflikt geht der Auftrag zurück.

## Pfadbesitz

| Pfad | Besitzer |
|---|---|
| `docs/`, `.claude/`, `work/`, `CLAUDE.md`, Root-Dateien | lead-architect |
| `services/api/`, `infra/` | platform-engineer |
| `packages/building-model/`, `packages/geometry/` | geometry-engineer |
| `apps/web/` | web-engineer |
| `services/workers/` (ohne `design/`), `research/` | reconstruction-engineer |
| `services/workers/design/` | interior-engineer |
| `packages/interior-engine/` | interior-engineer |
| `apps/mobile/` | mobile-engineer |
| `tests/`, `tools/` | qa-engineer |

**Lizenzregister:** Fachrollen liefern den Eintrag im Bericht, der Lead trägt ihn ein, bevor die Abhängigkeit übernommen wird.

**Gemeinsame Dateien** (Lockfiles, Root-Konfiguration, OpenAPI, Modellschema, CI) ändert pro Zeitpunkt genau ein Auftrag, der sie ausdrücklich nennt. Wer eine fremde Datei ändern müsste, meldet das statt es zu tun.

## Git-Grenzen

- Vor Änderungen: Status, Branch, HEAD, Diff.
- Ein Auftrag, ein Branch bzw. der vorgegebene Arbeitsbranch. Nie direkt auf `main`, sobald es existiert.
- Commit und Push nur auf ausdrückliche Anweisung des Menschen oder wenn die Sitzung das als Auftrag vorgibt. Kein Force-Push, kein Umschreiben fremder Historie.
- Subagenten committen nicht; der Lead bündelt.
- Fremde Änderungen werden nicht überschrieben, gestasht oder verworfen.

## Übergaben

Format: Skill `immo-handoff`. Agenten teilen kein Gedächtnis; was nicht im Auftrag oder in Dateien steht, ist nicht bekannt.

## Unabhängige Prüfung

- Autor ist, wer den Gegenstand entworfen oder geändert hat. Autoren prüfen ihn nicht als unabhängig.
- Agentenprüfungen sind **getrennt, aber modellintern**: eigene Instanz, nur lesende Werkzeuge, gleiche Modellfamilie und vom Lead beauftragt. Sie werden so bezeichnet und nicht als unabhängige Prüfung ausgegeben. Unabhängig ist nur eine Prüfung durch Menschen oder externe Stellen.
- Jede Änderung nach dem letzten Prüflauf wird erneut geprüft oder im Bericht als ungeprüft aufgeführt.
- Agentenaufrufe nennen immer `subagent_type`; sonst blockiert der Guard.
- Prüfer werden als neue Instanz gestartet, nie als Fork des Autors.
- Prüfer bekommen Gegenstand, Anforderungen und Kriterien, nicht die Einschätzung des Autors. Da sie keine Shell haben, legt der Lead den Diff als `work/items/<ID>/diff.patch` ab.
- Von Lead erstellte Architektur prüft der `immo-architecture-reviewer`; dessen Befunde verwirft der Lead nur mit schriftlicher Begründung im Auftrag.

## QA-Gates

| Gate | Zeitpunkt | Bedingung |
|---|---|---|
| G1 Auftrag | vor Stufe 3 | Abnahmekriterien messbar, Pfade benannt |
| G2 Änderung | nach Stufe 3 | Build, Lint, Typen, Komponententests grün |
| G3 Integration | Stufe 4 | Abnahmekriterien erfüllt, Isolationstests grün |
| G4 Review | Stufe 5 | keine offenen kritischen/hohen Befunde |
| G5 Phase | Phasenende | Kriterien der Roadmap belegt, Mensch nimmt ab |

## Schweregrade und Verdikt

| Grad | Bedeutung |
|---|---|
| kritisch | unmittelbarer Schaden (Datenleck, Datenverlust, Rechtsverstoß) |
| hoch | Anforderung oder Invariante verletzt bzw. nicht umsetzbar |
| mittel | Lücke mit absehbaren Folgekosten |
| niedrig | Unklarheit, Kleinigkeit |

Kritisch oder hoch: `fail` (Security: `veto`). Nur mittel/niedrig: `pass-with-findings`.

## Security-Veto

Pflichtprüfung bei Authentifizierung, Mandanten, Uploads, neuen Abhängigkeiten oder Gewichten, KI-Werkzeugen, Infrastruktur, Personenbezug. Ein Veto stoppt den Auftrag. Aufheben kann es nur eine Behebung mit erneuter Prüfung oder eine schriftliche Risikoakzeptanz des Menschen. Der Lead gibt das Veto unverändert weiter.

## Konfliktlösung

1. Fakten klären (Test, Messung, Dokumentstelle).
2. Fachkonflikt: Lead entscheidet, ggf. ADR.
3. Konflikt mit Prüfrolle: bleibt er nach einer Runde, entscheidet der Mensch.
4. Security-Veto: siehe oben.

## Eskalation an den Menschen

Kosten, Verträge, Lizenz-Ausnahmen, destruktive Aktionen, Releases, Rechtsfragen, Veto, Zielkonflikte, zwei erfolglose Korrekturschleifen.
