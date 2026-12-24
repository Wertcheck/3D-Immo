# P0-002: Video-Toleranz und Quellvideo in Freigaben

- Status: done (Nutzerfreigabe zum Commit; offene Punkte im Abschlussvermerk)
- Rolle: immo-lead-architect
- Phase: 0
- Abhängig von: P0-001

## Ausgangszustand
Branch `ccr-bc837712-gba0od`, kein Commit, leere Diffs, 90 ungetrackte, 0 ignorierte, 0 gelöschte Dateien.

## Ziel
1. Widersprüchliche Video-Wandtoleranz in der Roadmap (100 mm / 250 mm) beheben.
2. Regeln: Freigabelinks geben das Quellvideo nicht frei; eine Freigabe des Quellvideos ist ein separater, ausdrücklich autorisierter Vorgang.

## Erlaubte Schreibpfade
`docs/`, `work/items/P0-002-toleranz-freigaben/`

## Nicht-Ziele
Keine Produktfunktionen, keine neuen Tests, keine anderen offenen Befunde, keine Änderung an `.claude/`, kein Commit, kein Push.

## Abnahmekriterien
1. Jede Video-Wandtoleranz verweist auf denselben Wert; er ist als Ziel-, nicht als Messwert erkennbar.
2. Anforderungen, Datenschutz, Architektur und Roadmap unterscheiden Original-Upload, bereinigtes Quellvideo, abgeleitete Inhalte und Freigabelink gleichlautend.
3. Indirekte Zugriffswege (Speicherpfade, Metadaten, Exporte) sind ausgeschlossen.
4. Architektur- und Security-Prüfung ohne kritische, hohe oder mittlere Befunde.

## Prüfungen
- [x] Konsistenzprüfer und Guard-Tests: bestanden
- [x] Architektur-Review: PASS WITH FINDINGS (modellintern)
- [x] Security-Review: PASS WITH FINDINGS, kein Veto (modellintern)

## Entscheidungen
Vom Nutzer im Auftrag zur Aktualisierung der Auftragsdokumentation (2026-12-24) als beschlossen festgehalten.

**Video-Toleranz** (unterschiedliche Anwendungsbereiche):
- 250 mm ist die Video-Trefferdefinition, ein Bewertungsmaßstab und keine Genauigkeitszusage.
- 100 mm gilt für Grundrisse und als Zielwert für den Markerfehler des Kamerapfads.

**Freigaben:**
- Standard-Freigabelinks enthalten nur ausdrücklich ausgewählte Ergebnisse.
- Original-Uploads und Quellvideos sind davon ausgeschlossen; der Original-Video-Upload ist gar nicht freigebbar.
- Das (bereinigte) Quellvideo kann nur separat, befristet und widerrufbar freigegeben werden.
- FR-46 ist eine Kann-Anforderung.
- Freigabelinks erstellen und widerrufen dürfen Owner und Editor.
- Das Quellvideo separat freigeben darf ausschließlich der Owner.
- Signierte Datei-URLs gelten höchstens 5 Minuten.
- Speicherpfade, Metadaten und Exporte dürfen keine indirekten Freigabewege eröffnen.

Hinweis: `docs/architecture/SECURITY_PRIVACY.md` (Abschnitt Freigaben) kennzeichnet Rollen und URL-Gültigkeit noch als "Vorschlag". Die Angleichung braucht einen eigenen Auftrag.

## Abschlussvermerk (2026-12-24)
Gesamtstatus **PASS WITH FINDINGS**. Commit und Push nach ausdrücklicher Nutzerfreigabe: `da6ce56` auf `ccr-bc837712-gba0od`. Nichts davon ist als Produktfunktion implementiert.

Offen:
1. Die Höchstlaufzeit einer separaten Quellvideo-Freigabe ist weder festgelegt noch implementiert.
2. Viewer-Negativtests für Erstellen und Widerrufen von Freigabelinks fehlen, auch als Kriterium in der Roadmap.
3. Diese Tests sind **vor der entsprechenden Produktfreigabe verpflichtend**.
4. Architektur- und Security-Prüfung waren modellintern und **nicht unabhängig**.
5. Regel 4 nennt nicht, was beim separaten Videovorgang an die Stelle der Positivliste tritt.
6. Für eine unkenntlich gemachte Videofassung fehlen Pipeline-Schritt, Datenklasse und Frist (vor FR-46 klären); die Güte der Unkenntlichmachung hat kein Kriterium.
7. Die offenen Punkte aus P0-001 gelten weiter (`../P0-001-video-guard/order.md`).

## Nachtrag (2026-12-24): Angleichung von Sicherheitskonzept und Roadmap

Dieser Nachtrag ersetzt die folgenden überholten Aussagen weiter oben; die übrigen gelten weiter.

- "Hinweis" unter Entscheidungen: `docs/architecture/SECURITY_PRIVACY.md` führt Rollen und URL-Gültigkeit nicht mehr als "Vorschlag", sondern als beschlossene Anforderungen. Ein eigener Auftrag dafür ist nicht mehr nötig.
- Offener Punkt 2: Der Viewer-Negativtest steht jetzt als verpflichtende, künftige QA-Anforderung in `docs/process/DEVELOPMENT_ROADMAP.md` (Phase 4). Der Test selbst ist weder implementiert noch ausgeführt; Punkt 3 gilt unverändert.

Die technische Durchsetzung der Freigaberegeln ist nicht implementiert. Diese Angleichung ist noch nicht committet.

Zusätzlich offen (niedrig, aus den getrennten, modellinternen und nicht unabhängigen Prüfungen der Angleichung):
- Wer eine Quellvideo-Freigabe widerrufen darf, ist nicht festgelegt.
- Die Roadmap verlangt keine eigenen Tests für Exporte, Speicherpfade und die 5-Minuten-Grenze.

## Nachtrag (2026-12-24, P0-003): Widerruf der Quellvideo-Freigabe
Nutzerentscheidung: Eine Quellvideo-Freigabe darf **ausschließlich der Owner** widerrufen. Damit ist der im vorigen Nachtrag genannte Punkt zum Widerruf erledigt. Die dort genannten fehlenden Testkriterien (Exporte, Speicherpfade, 5 Minuten) und die Positivliste beim Videovorgang (Punkt 5) sowie Pipeline-Schritt, Datenklasse und Frist der Videofassung (Punkt 6) sind in den Dokumenten ergänzt; implementiert und getestet ist nichts. Die 5 Minuten gelten für alle signierten Datei-URLs. Weiter offen: Höchstlaufzeit (Q-18), Gütekriterium der Unkenntlichmachung (Q-19). Siehe `../P0-003-fundament-haertung/`.
