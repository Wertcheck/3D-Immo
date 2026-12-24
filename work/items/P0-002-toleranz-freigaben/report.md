# Bericht P0-002 (2026-12-24)

Gesamtstatus: **PASS WITH FINDINGS**. Empfehlung: **COMMIT FREIGEBEN** (keine Commit-Erlaubnis).

## Ausgangszustand
Siehe `order.md`.

## Geändert (Diff: `diff.patch`)
- `docs/process/DEVELOPMENT_ROADMAP.md`: eine Video-Trefferdefinition (250 mm), für Go-Schwelle und Phase-3-Ziel; 100 mm gelten nicht für Video; negative Tests für Freigabelinks. Kein Zahlenwert geändert.
- `docs/product/REQUIREMENTS.md`: FR-31 präzisiert, FR-46 neu (Priorität K).
- `docs/architecture/SECURITY_PRIVACY.md`: T-09, Abschnitt "Freigaben".
- `docs/architecture/SYSTEM_ARCHITECTURE.md`: Freigaben, Export.

Die 250 mm waren nur in der Roadmap festgelegt; Anforderungen und Rekonstruktionsarchitektur nennen keinen Wert. 100 mm ist die Grundriss-Definition und die Zielgröße für den Markerfehler des Kamerapfads.

## Prüfungen
`tools/check_foundation.py`: 10 Agenten, 14 Skills, 0 Fehler. Guard-Tests: 51, OK. Automatisierte Tests für Freigaberegeln existieren nicht (kein Produktcode).

## Getrennte Prüfungen (nur lesend, modellintern, nicht unabhängig)
| Rolle | Runde 1 | Runde 2 |
|---|---|---|
| Architektur | 1 mittel (100-mm-Satz nahm dem Foto-Kriterium die Toleranz), 1 niedrig (Begriff Original-Upload), 1 niedrig vorbestehend | PASS WITH FINDINGS; aus diesen Änderungen nichts offen |
| Security | 6 niedrig (Rollen; Token und Höchstlaufzeit; Objektschlüssel; Export gegen Datenexport; Begriff und Grundriss-Originale; Testumfang) | PASS WITH FINDINGS, kein Veto; 5 behoben |

## Offen (niedrig)
1. Höchstlaufzeit der Quellvideo-Freigabe ohne Wert; Regel 4 nennt nicht, was beim Videovorgang an die Stelle der Positivliste tritt.
2. Kein Negativtest "Viewer kann Links weder erstellen noch widerrufen".
3. Vorbestehend: Pipeline-Schritt, Datenklasse und Frist für eine unkenntlich gemachte Videofassung fehlen (vor FR-46 klären); Güte der Unkenntlichmachung ohne Kriterium.
4. Aus P0-001 weiter offen: A-04, A-07, A-08, N-01, N-02 (Architektur), N-2 (Worktree-Fehlalarm), Restpunkt S-5, fremde Hosts in der Netzfreigabe. A-02 und Security-N-1 sind mit diesem Auftrag erledigt.

## Vorschläge, die eine Entscheidung des Nutzers brauchen
Rollen (Links: Owner und Editor; Quellvideo: nur Owner), signierte URLs höchstens 5 Minuten, FR-46 als Kann-Anforderung.

## Nachtrag (2026-12-24): Entscheidungen und Commit

Die oben als Vorschlag geführten Rollen, die URL-Gültigkeit und die Einstufung von FR-46 sind nach Angabe des Nutzers beschlossen (`order.md`). Die Empfehlung wurde durch eine ausdrückliche Nutzerfreigabe zum Commit und Push ergänzt.

### Selbst erneut verifiziert (nach dem Commit)
- Branch `ccr-bc837712-gba0od`, HEAD `da6ce56b97b4018c41c7df28d89a67fc642f7b37`, 93 Dateien im Commit.
- `git ls-remote origin` (Repository `Wertcheck/3D-Immo`): der Branch steht auf demselben Commit.
- Arbeitsbaum vor diesem Nachtrag ohne Änderungen.
- Suche auf HEAD nach gängigen Schlüsselmustern und der E-Mail-Kennung des Nutzers: keine Treffer (keine vollständige Geheimnisprüfung).

### Aus dem Abschlussbericht zum Commit übernommen
- Vor dem Commit: Konsistenzprüfer 0 Fehler, 51 Guard-Tests bestanden, Schlüsselwort- und E-Mail-Suche ohne Treffer.
- Push erfolgreich. Git warnte dabei: `expected 'acknowledgments', received 'packfile'` / `push negotiation failed; proceeding anyway` (Repository zuvor leer).
- Kein Pull Request erstellt.

## Nachtrag (2026-12-24): Stand nach der Angleichung

Ersetzt folgende überholte Aussagen weiter oben:
- "Offen (niedrig)", Punkt 2: Das Kriterium "Viewer kann Links weder erstellen noch widerrufen" steht jetzt in der Roadmap (Phase 4). Der Test ist nicht implementiert und nicht ausgeführt; er ist vor der Produktfreigabe verpflichtend.
- "Vorschläge, die eine Entscheidung des Nutzers brauchen": erledigt. Die Punkte sind beschlossen und in `docs/architecture/SECURITY_PRIVACY.md` übernommen.

Prüfung der Angleichung: Architektur und Security jeweils PASS WITH FINDINGS, kein Veto, modellintern und nicht unabhängig. Ein mittlerer Befund (Exporte fehlten in Regel 5) wurde behoben und nachgeprüft. Weiter offen sind die in `order.md` genannten Punkte. Noch kein Commit.

## Nachtrag (2026-12-24, P0-003)
Der Widerruf der Quellvideo-Freigabe ist entschieden (nur Owner). Stand der offenen Punkte: `order.md`, letzter Nachtrag, und `../P0-003-fundament-haertung/report.md`.
