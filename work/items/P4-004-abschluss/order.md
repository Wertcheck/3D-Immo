# P4-004: Befunde der Abschlussprüfung schliessen

- Status: umgesetzt, QA-Befunde behoben
- Rollen: immo-platform-engineer, immo-web-engineer, immo-geometry-engineer (`DeleteLevel`), Lead (Dokumente)
- Abhängig von: P2-002, P2-003; Prüfungen vom 2026-12-25 (Security, Architektur, QA)

## Plattform (`services/api/`, `infra/`, `pyproject.toml`, `.github/`)
1. Varianten mit unveränderlichen Revisionen (ADR-0003): Verlauf, `POST /variants/{id}/undo` `{baseRevision}`, `POST /variants/{id}/restore` `{baseRevision, revision}`, `GET /variants/{id}/revisions`; Autor je Revision; `PATCH /variants/{id}` `{name}`. Kontingent beachten.
2. `DELETE /analyses/{id}` bricht eine wartende oder laufende Analyse ab bzw. entfernt sie (Owner, Editor).
3. `Idempotency-Key` (optional) für das Anlegen von Projekt, Gebäude, Datei, Variante, Freigabe; die Token-Antwort wird dabei nie gespeichert (zweite Anfrage: 409 mit Hinweis).
4. Übernahme: optional `include: {openings: bool, rooms: bool}`; Antwort und Analyse nennen `appliedLevelIds`, damit die Oberfläche "bereits übernommen" zeigt; `uncheckedDeletions` nach P2-003, sobald das Modell sie liefert.
5. Security N-1 (Vorrang der Warteschlange überlebt Löschung), N-2 (unerwartete Kindausgabe), N-4 (Lockdatei mit Hashes, in CI `--require-hashes`), N-3: Beispielkonfiguration für den ausliefernden Webserver unter `infra/web/` (nginx-Konfiguration mit CSP, HSTS, Referrer-Policy, `/v1`-Weiterleitung), ungetestet kennzeichnen, falls kein nginx vorhanden.
6. JWKS-Rotation für den OIDC-Prüfer (zwei Schlüssel gleichzeitig, Neuladen begrenzt, nur konfigurierte URL).
7. CI: Lint (`ruff`, Regeln E9,F; Paket MIT, im Lizenzregister), Lizenzprüfung gegen das Register, Importgrenzen-Test (Pakete importieren nur `immo_model`; Module der API nach Tabelle in `SYSTEM_ARCHITECTURE.md`), Vertragstest: `app.openapi()` gegen eine eingecheckte Fassung, Node-Version.

## Web (`apps/web/`)
1. **Hoch:** keine Konfidenz als Prozent (`Conflicts.tsx:19`, `Panel.tsx:108`), nur "prüfen" oder "ok"; Test.
2. Gemeinsame Referenzdateien aus Python (Umrisse, Flächen, gekürzte Öffnungen, Katalogformen) erzeugen und in beiden Testläufen prüfen; Erzeuger unter `apps/web/tools/`, Python-Gegenprüfung in `packages/geometry/tests` durch den Lead.
3. Testserver an die echte API angleichen (Antwortcodes und Formen aus dem Architekturbericht M2).
4. Neue API-Funktionen nutzen (Verlauf der Variante, Umbenennen, Abbruch, Etage löschen, Auswahl bei Übernahme, `uncheckedDeletions`).
5. Befunde der Web-QA.

## Abnahme
Alle Suiten grün, getrennte Nachprüfung durch Architektur, Security und QA ohne kritische oder hohe Befunde.

## Befunde der Web-QA (zu Web 5)
- **H-1** Verlassen der Ansicht oder Schliessen des Fensters verliert ungespeicherte Änderungen ohne Meldung (`App.tsx:25` baut den Meldungsbereich neu auf; kein `beforeunload`; offene Rückfragen).
- **H-2** Einrichten: `furnish/useVariant.ts:40` liest die Basisrevision vor dem Einreihen, schnelle Eingaben erzeugen 409 mit sich selbst.
- **M-1** Budget `1500.50` wird 150.050 € (`furnish/Tabs.tsx:231`). **M-2** Rückgängig nach fremder Änderung nimmt diese zurück (`editor/useBuilding.ts:68`). **M-3** eigene Rolle ohne Rückfrage herabstufbar, Seite bleibt veraltet (`views/Organizations.tsx:124`). **M-4** Meldungen gehen beim Seitenwechsel verloren; abgelehntes Verlassen der Organisation bleibt stumm. **M-5** Fläche im Editor, die im Export fehlt (`model/geometry.ts:335` gegen `spaces.py`). **M-6** Gebäudeseite bei 403/404 ohne Ausweg. **M-7** Export (und Teilen) während des Speicherns liefert den alten Stand. **M-8** Plan beim Einrichten bei 200 % Zoom unbrauchbar klein.
- **Niedrig:** Ausdehnung ist Achsmass ohne Hinweis; keine Warnung bei unplausiblen Massen (Wanddicke 40 m, Massstab 0,01); Abmelden ohne Verbindung; Doppelklick auf Startknopf setzt Wandpunkt; Budgetdialog verliert Eingabe; Meldungen verdecken Knöpfe; Fokus und Seitentitel beim Seitenwechsel; Texte "Etage 0", "Owner", "Ungültige Anfrage".
