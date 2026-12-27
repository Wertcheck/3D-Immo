# Ressourcenisolation

Grundsatz: Andere Projekte dürfen Wissen liefern, aber keine operativen Ressourcen.

## Erlaubt und verboten

| Erlaubt | Verboten |
|---|---|
| fremde Agenten und Skills lesen, bewerten, vergleichen | sie registrieren, einbinden, aufrufen oder laden |
| Ideen in eigenen Worten neu umsetzen | Dateien kopieren, verlinken (Symlink, Submodul, Pfadverweis) oder verändern |
| eingebaute Claude-Code-Funktionen nutzen | gemeinsame Sessions, Queues, Geheimnisse, Datenbanken, Buckets, GPUs |

## Umsetzung

| Ebene | Maßnahme | Wirkung |
|---|---|---|
| Benennung | Präfix `immo-` | mindert Namenskollisionen; keine Garantie, ein gleichnamiger persönlicher Skill hätte Vorrang |
| Guard | `.claude/hooks/immo_isolation_guard.py`, fail-closed | Schutz gegen Versehen |
| Rückfragen | `.claude/settings.json` (unten) | abhängig vom Berechtigungsmodus |
| Aufgaben | eigene Queue unter `work/` | organisatorisch |
| Konsistenz | `tools/check_foundation.py`, `tests/guard/test_isolation_guard.py` | prüfbar; im CI-Workflow enthalten, der seit 2026-12-26 auf GitHub läuft |
| Laufzeit | eigene Cloud-Konten, DB, Buckets, GPU-Kontingente und Secrets je Umgebung | Vorgabe für spätere Phasen |

## Zulässige Aufrufe

| Werkzeug | Zulässig | Feld |
|---|---|---|
| Agent | die `immo-`Agenten unter `.claude/agents/` sowie `general-purpose`, `Explore`, `Plan`, `claude-code-guide`, `web-fetch` | `subagent_type`, **muss angegeben werden** |
| Skill | die `immo-`Skills unter `.claude/skills/` sowie `code-review`, `simplify`, `security-review`, `init`, `run`, `workflow-authoring`, `claude-api` | `skill` |

Alles andere endet mit Exit 2: fehlende, leere, unbekannte oder abweichend geschriebene Namen, ungültige Ereignisdaten, `isolation` außer `worktree`, fehlende oder verlinkte Konfiguration, Definitionen mit Symlink oder abweichendem bzw. doppeltem `name:`. Meldungen wiederholen keine Eingabewerte.

`general-purpose` hat den vollen Werkzeugsatz und ist bewusst freigegeben; der Guard begrenzt Identitäten, nicht deren Fähigkeiten.

## Hook-Vertrag

- `PreToolUse`, Matcher `Agent|Task|Skill` (`Task` ist ein früherer Name des Agent-Werkzeugs und wird vorsorglich mitgeführt).
- Exit 0 lässt den normalen Berechtigungsweg weiterlaufen, Exit 2 blockiert. Andere Codes blockieren laut Dokumentation **nicht**; deshalb endet der registrierte Befehl bei jedem Fehler (auch fehlendem `python3`) mit `|| exit 2`.
- Zeitlimit 30 s mit `onFailure: block` (laut Dokumentation ab Claude Code 2.1.295; ältere Versionen lassen bei Zeitüberschreitung durch).
- Benötigt eine POSIX-Shell. Ohne `python3` sind alle Agent- und Skill-Aufrufe gesperrt.

## Schutz der Konfiguration

Rückfrage vor Änderungen an `.claude/**` (auch in Unterverzeichnissen), `CLAUDE.md`, `CLAUDE.local.md`, `.mcp.json`, `tools/**`, `tests/guard/**`, außerdem vor Commit und Push (nur übliche Schreibweisen, siehe Grenzen), `SendMessage`, `Workflow` und den aufgelisteten Werkzeugen für Sitzungen, Routinen, Repositories, Umgebungen und Rechnerordner.

`Edit(...)`-Regeln gelten für alle Werkzeuge, die Dateien ändern, also auch `Write`. `Write(pfad)`-Regeln wertet Claude Code laut Dokumentation nicht aus, deshalb gibt es keine. `/pfad` ist am Projektverzeichnis verankert, ein Pfad ohne `/` am aktuellen Arbeitsverzeichnis.

## Laufzeitnachweis (2026-12-24, Claude Code 2.1.358, `claude -p`, eigenes Konfigurationsverzeichnis)

| Prüfung | Ergebnis |
|---|---|
| Feldnamen des Ereignisses (Wegwerfprojekt, Protokoll-Hook) | `tool_input.skill`, `tool_input.subagent_type`; fehlt der Parameter, fehlt das Feld |
| Projekt-Skill, Projekt-Agent | ausgeführt |
| `update-config`, Agent ohne `subagent_type`, Agent `claude` | durch den Hook blockiert |
| Guard-Datei fehlt (Kopie) | blockiert |
| Schreiben nach `.claude/`, `apps/web/.claude/`, `tools/`, `.mcp.json` (Kopie) | ohne Zustimmung abgelehnt; Kontrolldatei daneben geschrieben |

**NOT VERIFIED:** Verhalten der Rückfragen in interaktiven und `auto`-Sitzungen, Zeitlimit und `onFailure`, fehlendes `python3` innerhalb von Claude Code (nur per `sh -c` getestet), Sitzungsstart aus einem Unterverzeichnis, Änderung von `CLAUDE.md`, Windows. `.claude` und `.mcp.json` sind zusätzlich eingebaute geschützte Pfade; ihr Testergebnis belegt die eigenen Regeln daher nicht allein.

## Grenzen

Diese Konfiguration ist eine Leitplanke gegen Versehen, **keine Sandbox**.

- Wer eine Shell hat (auch `general-purpose`), kann Regeln umgehen: Dateien per Skript ändern, `claude -p` mit anderer Konfiguration starten, `git` anders aufrufen, `.env` lesen. Berechtigungsregeln erfassen Unterprozesse nicht. Beim Aufbau von P0-000 wurden Agentendateien tatsächlich per Shell-Skript neu erzeugt.
- Der Guard prüft Namen, nicht die geladene Definition. Ein gleichnamiger persönlicher Skill oder Agent kann auch eine freigegebene **eingebaute** Funktion (`run`, `code-review`, `Explore`) ersetzen.
- Von den Agent-Parametern wird nur `isolation` eingeschränkt; `model`, `effort`, `run_in_background` und künftige Parameter passieren.
- Commit und Push werden nur in den üblichen Schreibweisen erkannt; `git -c … commit` passt auf keine Regel.
- Über `Workflow` gestartete Agenten laufen nicht zwingend durch den Guard; das Werkzeug steht nur unter Rückfrage.
- Die Rückfrageliste nennt Werkzeuge einer Cloud-Sitzung und ist nicht vollständig (z. B. Cron- und Webhook-Werkzeuge fehlen).
- In `bypassPermissions` greifen Schutzpfade nicht.
- Das Laden persönlicher oder Plugin-Skills und -Agenten kann ein Projekt nicht vollständig verhindern; vom Menschen getippte `/skill`-Befehle laufen nicht über das Skill-Werkzeug.
- Persönliche Einstellungen, Hooks und Konnektoren wirken weiterhin.
- Cloud-Umgebung und Netzfreigaben sind geteilt, wenn dieselbe Umgebung für mehrere Projekte dient. Die bei der Gründung aktive Freigabeliste enthielt Hosts, die nach anderen Projekten aussehen; das ist **nicht behoben**. **Empfehlung:** eigene Umgebung für 3D-Immo.

## Checkliste je neuer Entwicklungsumgebung

1. `python3 tools/check_foundation.py` läuft ohne Fehler.
2. In einer frischen Sitzung zeigt `/agents` die zehn `immo-`Agenten.
3. Testaufrufe durch Claude: fremder Skill und Agent ohne `subagent_type` werden abgelehnt.
4. Eine Änderung an `tools/` löst eine Rückfrage aus.
5. Keine fremden Repositories, `--add-dir`-Verzeichnisse oder Plugins sind angebunden.

## Prüfung bei Gründung

Siehe [Prüfbericht](../reviews/2026-12-24-foundation-review.md). Verwendet wurden beim Aufbau ausschließlich eingebaute Agententypen der Plattform und lesender Zugriff auf globale Skills als Referenz; keine Agenten oder Skills anderer Projekte.
