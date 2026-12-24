# Bestandsaufnahme (Phase A)

Stand: 2026-12-24, erhoben vor der ersten Änderung.

## Git-Zustand

| Prüfpunkt | Befund |
|---|---|
| Status | `No commits yet on ccr-bc837712-gba0od` |
| Aktueller Branch | `ccr-bc837712-gba0od` (einziger Branch, ungeboren) |
| HEAD-Commit | keiner |
| Änderungen / Diffs | keine |
| Ungetrackte Dateien | keine |
| Remote | `origin` → `github.com/Wertcheck/3D-Immo`; `git ls-remote` liefert keine Refs (leer) |
| Worktrees | nur der Hauptworktree |
| Git-Hooks | keine (nur Git-Samples) |

## Projektstruktur und Konfiguration

Das Arbeitsverzeichnis war leer. Es gab keinen Code, keine Konfiguration, keine `CLAUDE.md`, kein `.claude/`.

## Entwicklungsumgebung (flüchtiger Cloud-Container)

| Werkzeug | Befund |
|---|---|
| Python | 3.13.18, dazu `uv` und `poetry` |
| Node / npm / pnpm | 22.24.0 / 10.9.9 / 10.28.0 |
| Docker | 29.10.2 (CLI vorhanden; Daemon nicht geprüft) |
| PostgreSQL-Client | 16.16 |
| FFmpeg | 6.1.1 |
| COLMAP | nicht installiert |
| GPU | keine (`nvidia-smi` fehlt) |
| Swift / Xcode | nicht vorhanden |
| Ressourcen | 4 CPU, 15 GiB RAM, ca. 60 GB frei |

Folge für die Planung: GPU-Rekonstruktion und iOS-Builds sind in dieser Umgebung **nicht** ausführbar. Phase 0 braucht eine GPU-Maschine, einen Mac und echte Geräte.

## Analysierte Referenzstrukturen

Agenten oder Skills **anderer Entwicklungsprojekte** waren weder im Repository noch in der Umgebung zugänglich. Es gab nur diese plattformseitigen Referenzen, ausschließlich gelesen:

| Referenz | Art | Übernommene Idee | Bewusst nicht übernommen |
|---|---|---|---|
| Skill `skill-creator` | globaler Skill | Progressive Disclosure (kurze Beschreibung, knapper Rumpf, Details nachladen); Ergebnisprüfung mit belegten Verdikten (`agents/grader.md`) | „aufdringliche“ Trigger-Beschreibungen (führen bei vielen Projekt-Skills zu Überladung) |
| Skill `deep-research` | globaler Skill | Koordinator delegiert mit vollständigem, eng begrenztem Auftrag; Ergebnisse als Dateien; parallele Arbeit nur bei disjunkten Teilfragen | Koordinator liest und schreibt selbst nichts (für Softwareprojekte zu starr) |
| Skill `session-start-hook` | globaler Skill | Umgebungs-Setup gehört in versionierte Konfiguration | noch kein Code, daher kein Hook für Abhängigkeiten |
| Harness-Einstellungen der Sitzung (Stop-Hook, Deny-Regeln) | Plattform | technische Leitplanken ergänzen Textregeln | nicht verändert, nicht kopiert |

Nicht analysiert: Delegations-, QA-, Security- und Git-Konventionen **fremder Projekte**, weil keine zugänglich waren. Die entsprechenden Regeln dieses Projekts sind eigenständig entworfen. Soll ein konkretes Projekt als Referenz dienen, muss dessen Repository ausdrücklich freigegeben werden. Die Trennung aus [RESOURCE_ISOLATION.md](../agentic/RESOURCE_ISOLATION.md) gilt dann unverändert.
