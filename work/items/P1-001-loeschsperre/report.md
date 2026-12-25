# Bericht P1-001 (2026-12-24)

> Nachtrag 2026-12-25: Die Regel unten und die offene Konfliktgrenze sind durch P1-002 (ADR-0014) ersetzt. Der Text darunter ist der historische Stand.

Kein Commit, kein Push, keine Installation.

## Ursache
`_matches_deletion` (`operations.py`) wertete einen Löschvermerk nur auf derselben Etage oder einer "parallelen" (gleicher Index oder überlappende Höhe). Etagen-ID, Index und Höhe legt aber die Automatik selbst fest; die Parallelität war damit eine ungeprüfte Sicherheitsannahme.

Fehlerfolge: Nutzer löscht Öffnung `o1` → Vorschlag legt Etage mit Index 1, Höhe 2500 an → dieselbe Wand und Öffnung mit neuen IDs → kein Treffer, kein `Conflict`, Öffnung ist wieder da.

Verwandte Umgehungen, am alten Code reproduziert: unkalibrierte neue Etage; `restore` auf einen Stand vor Entstehung des Elements verwarf den Vermerk; eine vom Nutzer verschobene Wirtswand hängte ihn ab.

## Regel
Vermerke gelten gebäudeweit. Treffer bei gleicher ID; sonst bei gleichem Typ und Nähe zur letzten oder heutigen Lage, fehlendem gemeinsamem Massstab, oder anderer Etage ohne zwei bekannte verschiedene aktive Quellen. Ergebnis ist ein `Conflict` mit `deletionId`; nur der Nutzer löst ihn. Keine neue Architektur: vorhandene `Deletion`, `Conflict`, `ResolveConflict`, Revisionen.

## Prüfungen (Endstand)
| Prüfung | Ergebnis |
|---|---|
| Gesamte Testsuite | 243 bestanden, 0 fehlgeschlagen, 0 übersprungen, 1 Fremdwarnung |
| Building Model mit 10 000 Fällen je Eigenschaftstest | 122 bestanden |
| mypy (`immo_model`, `immo_api`) | 22 Dateien, 0 Fehler |
| `check_foundation.py` / `git diff --check` | 0 Fehler / sauber |

Neu: 43 Testfälle in `test_deletion_lock.py`. Erste Fassung (23 Fälle) gegen den alten Code: 16 rot. Zwölf Fälle (elf neue, ein verschärfter) zu Review-Befunden waren vor deren Korrektur rot.

## Prüfungen durch Agenten (modellintern, nur lesend, nicht unabhängig extern)
- Architektur: Runde 1 **FAIL** (1 hoch: Vermerk ohne Quelle sperrte nicht), Runde 2 PASS WITH FINDINGS, 0 kritisch, 0 hoch.
- Security: Runde 1 kein Veto (5 mittel), Runde 2 kein Veto, 0 kritisch, 0 hoch, 1 mittel offen (Konfliktgrenze). Schlussprüfung der danach geänderten zwei Stellen: kein Veto, keine neuen Befunde.

## Offen
- Entscheidung des Nutzers: Genügen die Restgrenzen der Zuordnung (README des Pakets, "Grenzen der Löschsperre") als dauerhafte Garantie?
- Vor einer Vorschlags- oder Undo-API: Konfliktgrenze und Punktgrenze für Konflikte, `sourceId` und Massstabsstatus serverseitig, Aufwand im ungünstigsten Fall messen, Vermerke bei Restore über eine Kalibrierung, Inhalte in gelösten Konflikten.
- Niedrig: Wurde dieselbe ID an zwei Orten gelöscht, entfernt Restore beide Vermerke; gleichzeitiges mehrfaches Löschen derselben ID in einem Commit teilt sich bei Restore einen Vermerk.
- `BUILDING_MODEL.md` nennt noch Schema 0.1, der Code 1.0 (ADR offen).
- Mandantenübergreifende Ressourcen- und Lastgrenzen vor realem Betrieb messen und absichern.
- Vorläufige Grössengrenzen und Kontingente sind nicht bestätigt.
- Upload, 2D-Ansicht im Browser, Löschen, Datenexport und CI fehlen. Testdaten, GPU, Mac und iPhone fehlen.
