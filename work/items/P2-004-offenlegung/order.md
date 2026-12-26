# P2-004: Offenlegung vollständig und dauerhaft

- Status: umgesetzt, Security-Befunde behoben (Veto aufgehoben, Schalter standardmässig aus)
- Rollen: immo-geometry-engineer (Modell), immo-platform-engineer (API), immo-web-engineer (Anzeige)
- Abhängig von: Security-Nachprüfung in P2-003 (R-1 bis R-6)

## Vertrag
Ein **Hinweis** sagt: "Auf dieser neuen Etage könnte etwas wieder da sein, das früher gelöscht wurde, vielleicht als anderes Bauteil."

**Modell** (`packages/building-model`)
- `UncheckedDeletion` behält `deletion_id`, `element_type`, `level_id` (Etage der Löschung) und erhält `candidates: tuple[Id, ...]` (neue Elemente, die es sein könnten; höchstens 5, leer wenn unbekannt).
- R-1: Ein Vermerk gilt nur als ausgeschlossen, wenn kein neues, nicht als Bestand erkanntes, verwechselbares Element das Gelöschte berührt, überlappt oder bis `MOVED_MM` daneben liegt, unabhängig von Länge und Typ. Sonst nennen.
- R-2: Ein Konflikt an einem Element unterdrückt die Nennung für andere, übernommene Elemente nicht.
- Kalibrieren: `commit_checked` nennt alles, was für die kalibrierte Etage danach noch ungeklärt ist (nicht nur Budgetmangel); was als Konflikt vorgelegt oder sicher ausgeschlossen ist, nicht.
- R-4 Aufwand des Ausrichtens vollständig zählen und begrenzen; R-5 Verwerfen von Etagen fährt ein Gebäude nicht fest; R-6 Index in `DeleteLevel` einmal bauen.

**API** (`services/api`)
- Migration 0006: Hinweise je Gebäude und neuer Etage dauerhaft (Mandant, RLS, Kaskade, Kontingent, Export). Übernahme fügt an, Kalibrieren ersetzt die Hinweise dieser Etage, `DeleteLevel` und Entfernen der Etage entfernen sie aus der Liste (Undo bringt sie zurück oder Anzeige nur für vorhandene Etagen).
- `GET /v1/buildings/{id}/hints` → `{items: [{id, levelId, deletionId, elementType, deletedLevelId, candidates, createdAt}], nextCursor}`; nur Hinweise vorhandener Etagen.
- `DELETE /v1/buildings/{id}/hints/{hintId}` → 204, "erledigt" durch Owner oder Editor, mit Audit.
- `uncheckedDeletions` in Übernahme und `/operations` bleibt, zusätzlich `candidates`.

**Web** (`apps/web`)
- Hinweise dauerhaft beim Gebäude neben den Rückfragen: welches Bauteil, auf welcher Etage gelöscht, mögliche Fundstellen anklickbar im Plan, "kann als anderes Bauteil erscheinen", Knöpfe "Erledigt" und beim Fund "Löschen".
- Kein Versprechen, dass nach dem Massstab alles verglichen wird.
- Rückfrage vor "Etage löschen" nennt offene Rückfragen, die damit entfallen.

## Abnahme
R-1 und R-2 vorher rot; Zufallssuche mit Längenfaktor 0,4 bis 2 und Versatz 0 bis 2 m ohne stille Rückkehr; Zahl der Hinweise beim selben Plan gemessen; README, ADR und Berichte berichtigt; getrennte Nachprüfung durch Security.

## Nachtrag 2026-12-25: Wand teilen
Befund aus dem Web-Teil: Beim Zeichnen teilt die App bestehende Wände mit `DeleteElement` und zwei `AddElement`; das hinterlässt Löschvermerke für Wände, die niemand gelöscht hat (8 falsche Hinweise in der Referenzwohnung).
Neue Operation `{"op":"SplitWall","wallId":…,"nodeId":…,"position":{"x":…,"y":…}|null,"newWallIds":[a,b]}` (nur Nutzer): teilt an einem vorhandenen oder neu angelegten Knoten auf der Achse, hängt Öffnungen und Raumgrenzen um, erhält Herkunft und Bestätigung, setzt **keinen** Löschvermerk, sperrt die alte ID. Eine Öffnung über der Teilungsstelle: Abweisung.
