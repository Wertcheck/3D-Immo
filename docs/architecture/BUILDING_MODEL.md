# Building Model

Zentrale, versionierte Datenbasis. Status: Schema `1.0`, umgesetzt in `packages/building-model` (dort steht auch, was noch fehlt, u. a. `MergeSpaces`, Georeferenz-Operationen, Toleranzen je Feld); vor der ersten Veröffentlichung noch änderbar. Entscheidungen: [ADR-0002](../adr/0002-building-model-source-of-truth.md), [ADR-0003](../adr/0003-separate-geometry-and-interior.md), [ADR-0004](../adr/0004-units-and-coordinates.md).

## Grundsätze

1. Das Building Model ist die einzige Wahrheit über bauliche Geometrie. Meshes, Punktwolken, Splats und Renderings sind **abgeleitet** oder **Belege**, nie Wahrheit.
2. Bauliche Geometrie und Einrichtung sind getrennte Aggregate mit getrennten Versionen.
3. Jeder fachliche Wert hat Herkunft und Konfidenz.
4. Manuelle Korrekturen haben Vorrang und werden durch erneute Rekonstruktion nie überschrieben.
5. Änderungen erfolgen nur über benannte Operationen.

## Einheiten und Koordinaten

- Längen: **Millimeter als Ganzzahl**. Winkel: Grad. Flächen und Volumen: abgeleitet, nie gespeichert als Eingabewert.
- Rechtshändig, **Z zeigt nach oben**, Ursprung je Gebäude. Umrechnung auf Y-up erst im Render-Adapter.
- Georeferenz optional am Gebäude (WGS84 plus Nordwinkel), getrennt von der lokalen Geometrie.

## Entitäten

```mermaid
erDiagram
  PROJECT ||--o{ BUILDING : has
  BUILDING ||--o{ LEVEL : has
  LEVEL ||--o{ NODE : has
  LEVEL ||--o{ WALL : has
  LEVEL ||--o{ SPACE : has
  LEVEL ||--o{ SLAB : has
  LEVEL ||--o{ STAIR : has
  LEVEL ||--o{ FIXED_ELEMENT : has
  LEVEL ||--o{ MEASUREMENT : has
  NODE ||--o{ WALL : joins
  WALL ||--o{ OPENING : hosts
  SPACE }o--o{ WALL : bounded_by
```

| Entität | Wesentliche Attribute |
|---|---|
| `Building` | id, Name, Georeferenz?, Levels |
| `Level` | id, Index, Höhe über Gebäudenull, Standard-Raumhöhe, `scaleStatus`, `completeness` (`complete`/`partial`) |
| `Node` | id, x, y (Wandknoten) |
| `Wall` | id, startNode, endNode, thickness, height, Ausrichtung zur Achse, Typ (außen/innen/unbekannt) |
| `Opening` | id, hostWall, Typ (door/window/passage), offset (vom `startNode` entlang der Achse bis zur nächstliegenden Öffnungskante), width, height, sillHeight, Anschlag? |
| `Space` | id, Name, Nutzungsart; Begrenzung aus Wandseitenabschnitten (`wallId`, `side` links/rechts bezogen auf start→end, von, bis); Polygon mit Löchern und Fläche **abgeleitet** |
| `Slab` | id, Typ (floor/ceiling), Umriss, Dicke |
| `Stair` | id, verbindet Levels, Umriss |
| `FixedElement` | id, Typ (column/shaft/kitchen/sanitary/radiator/other), Grundriss, Höhe, Unterkante |
| `Measurement` | id, Art (Abstand/Höhe), zwei Bezüge (Knoten, Wandseite, Öffnungskante, Boden/Decke), Wert, Toleranz (Startwert 10 mm), Status (`active`/`superseded`), Herkunft, Verifikation |
| `MaterialAssignment` | Zielfläche (`slabId` oder `wallId` + `side`, optional `spaceId`; ohne `spaceId` für Außenseiten), Material-Referenz, Herkunft (Bestandsmaterial, nicht Gestaltungswunsch) |

Auch **Existenz und Typ** jedes Elements tragen `provenance`, `confidence` und `verification`.

Bewusst einfach in `1.0`: gerade Wände, senkrecht, konstante Dicke. Bögen, Dachschrägen und Split-Level sind **offen** (Q-04) und brauchen eine Schema-Erweiterung, keine Umdeutung bestehender Felder.

## Maße, Herkunft, Konfidenz

```json
{
  "value": 3650,
  "provenance": {
    "method": "floorplan_extraction",
    "sourceId": "src_01J…",
    "pipelineVersion": "fp-0.3.1",
    "createdAt": "2027-01-10T09:00:00Z"
  },
  "confidence": 0.82,
  "verification": "unverified"
}
```

- `method`: `manual`, `user_measurement`, `device_scan`, `floorplan_annotation`, `floorplan_extraction`, `photogrammetry`, `ai_estimate`, `default_assumption`.
- Video ist eine **Quellenart**, keine eigene Methode: `sourceId` verweist auf die Video-Quelle, optional mit `timeRangeMs: [von, bis]`. Die Methode bleibt `photogrammetry`, `ai_estimate` oder, nur bei direkt gemessener Tiefe (LiDAR/ToF) oder parametrischem Gerätescan, `device_scan`. AR-Posen allein ergeben weiterhin `photogrammetry`.
- `confidence`: 0–1, **pro Methode kalibriert**. Unkalibrierte Werte dürfen nicht als Wahrscheinlichkeit angezeigt werden.
- `verification`: `unverified`, `user_confirmed`, `measured`. Nur Nutzeraktionen setzen die beiden letzten.
- Ohne Maßstab: die Etage trägt `scaleStatus = uncalibrated`; Maße werden nicht in Metern ausgewiesen, Budget- und Möbelpassungsfunktionen sind gesperrt.

- Nur bei Werten, die der Nutzer selbst eingibt oder ändert, setzt die Operation `method` `manual` bzw. `user_measurement` und `verification` `user_confirmed` (bei Messung `measured`); vom Nutzer einzeln Gelöschtes erhält einen Löschvermerk (`Deletion`: Element-ID, Typ, Sichtungen aus Lage und umgebenden Knoten samt Maßstab, lagebestimmende Bezüge, Herkunft, Nutzer, Zeitpunkt; keine weiteren Inhalte des Elements), der über Revisionen erhalten bleibt. Bestätigen (`ConfirmMeasurement`) setzt nur `verification`. `CalibrateScale` und mittelbare Änderungen behalten `method` und `verification` der umgerechneten Werte; nur das Referenzmaß wird `user_measurement`.
- **Quellen** sind eigene Einträge (`Source`: id, Art, Status `active`/`deleted`). Eine gelöschte Quelle bleibt als Eintrag ohne Inhalt bestehen, damit `sourceId` auflösbar bleibt (Anzeige `gelöschte Quelle`).

**Bestätigte Maße** werden als `Measurement` gespeichert. Die Geometrie muss sie innerhalb der Toleranz erfüllen; abgeleitete Längen ersetzen sie nie.

Vorrang bei Konflikt, in zwei Stufen:

1. Verifikation: `measured` > `user_confirmed` > `unverified`.
2. Bei gleicher Verifikation die Methode: `user_measurement` > `manual` > `device_scan` > `floorplan_annotation` > `photogrammetry` = `floorplan_extraction` > `ai_estimate` > `default_assumption`.

Weichen Werte über die Toleranz ab, entsteht ein `Conflict`-Eintrag statt stiller Mittelung, unabhängig vom Rang; bei Gleichrang entscheidet der Nutzer. Gleiche Werte erzeugen keinen Konflikt. Die Toleranz für Maße steht am `Measurement`; für rein automatische Werte wird sie je Feld in Phase 0 festgelegt (Q-05). Die Rangfolge automatischer Quellen ist eine Hypothese (Q-05).

**Unkalibriert:** Der Maßstab gilt je Etage (`Level.scaleStatus`). Koordinaten sind dann Ganzzahlen in Zeicheneinheiten ohne Längenbedeutung. `CalibrateScale(levelId | candidateId, Referenzmaß)` (nur Nutzer; `candidateId` nicht umgesetzt) skaliert die Etage oder den noch nicht übernommenen Kandidaten auf Millimeter und legt das Referenzmaß als `Measurement` an. Die Kalibrierung ist wiederholbar; bestätigte Maße, die danach nicht mehr passen, werden `superseded` und müssen neu bestätigt werden.

## Versionierung

- Eine **Revision** ist ein unveränderlicher Snapshot plus die Operationen seit der Vorgängerrevision.
- Operationen: z. B. `AddElement`, `MoveNode`, `SplitWall`, `ConfirmMeasurement`; vollständige Liste in `packages/building-model/README.md`. Jede hat Autor (`user`, `pipeline`, `assistant`) und Basisrevision.
- Schreiben mit veralteter Basisrevision wird abgewiesen (optimistische Sperre). Echtzeit-Kollaboration ist kein Ziel von Phase 1.
- Pipelines und KI schreiben nur **Vorschläge** (`Proposal` = Liste von Operationen). Übernahme ist immer eine Nutzeraktion, auch bei der Erstrekonstruktion (dann als Ganzes möglich). Übernommene Operationen behalten ihren Autor (`pipeline`/`assistant`), der übernehmende Nutzer wird zusätzlich vermerkt; Invariante 6 gilt also weiter.
- `Proposal`: id, Basisrevision, Operationen, Autor, Quellen, Status (`open`/`accepted`/`partially_accepted`/`rejected`/`stale`). Ist die Basisrevision veraltet, wird gegen den aktuellen Stand neu geprüft; unzulässige Operationen werden nicht übernommen.
- `Conflict`: id, Art (`value`/`existence`), betroffenes Element und Feld, konkurrierende Werte mit Herkunft, Status (`open`/`resolved`). Bis zur Auflösung gilt der bestehende Stand. Neue Elemente aus einem Lauf werden gegen **alle** Löschvermerke des Gebäudes geprüft: nach ID, Lage, Form und Umgebung, auch bei anderem Typ (ADR-0014). Quelle und Etage sind nur Hinweise. Ein sicherer, wahrscheinlicher oder unsicherer Treffer ist ein Konflikt der Art `existence` mit Vermerk (`deletionId`), Stufe und Gründen. Konflikte gehen nicht verloren: Was im Modell keinen Platz hat, steht in der Revision und bleibt auffindbar und auflösbar. Quellen legt nur der Nutzer bzw. der Server für ihn an. Grenzen: `packages/building-model/README.md`.
- Was sich beim Übernehmen nicht mit den Löschvermerken vergleichen liess, wird dem Nutzer genannt (`unchecked_deletions`). `CalibrateScale` vergleicht automatisch erzeugte, unbestätigte Elemente erneut; Treffer werden offene Konflikte am bestehenden Element. `take_proposed` bedeutet dort "bleibt gelöscht" und entfernt es (ADR-0014).
- `DeleteLevel` (nur Nutzeraktion) entfernt eine Etage samt Inhalt ohne Löschvermerk je Element; frühere Vermerke bleiben, alle IDs bleiben gesperrt. Offene Konflikte der Etage werden `resolved` ohne `resolution`. Bestätigtes verlangt eine ausdrückliche Bestätigung (ADR-0014).
- `SplitWall` (nur Nutzeraktion) teilt eine Wand ohne Löschvermerk; Herkunft und Bestätigung gehen auf beide Teile über (ADR-0014).
- `ResolveConflict` (nur Nutzeraktion): wählt einen Wert oder die Existenz; der gewählte Wert behält seine Herkunft und wird mindestens `user_confirmed` (`measured` bleibt).
- Undo und Wiederherstellen erzeugen eine neue Revision, die Werte samt Herkunft und Verifikation zurücksetzt. Ein Löschvermerk entfällt dabei nur, wenn die Zielrevision das gelöschte Element selbst enthält; sonst bleibt er bestehen.
- Eine Wiederherstellung aus einem Backup wendet spätere Löschungen von Elementen, Etagen und Quellen als neue Revision erneut an ([BACKUP_RESTORE.md](BACKUP_RESTORE.md)).
- Den Autor einer Operation leitet die API beim Erzeugen aus der authentifizierten Identität ab; Angaben von Client oder Worker werden ignoriert. Bei der Übernahme eines Proposals bleibt er erhalten.
- Ein Proposal mit anderem Maßstab als die Ziel-Etage (z. B. unkalibriertes Videosegment) wird erst nach Ausrichtung und Kalibrierung des Kandidaten übernommen.
- Schemaversion steht in jedem Dokument; Migrationen sind vorwärts gerichtet und getestet, sobald es eine zweite Version gibt (ADR-0015).

## Invarianten (automatisiert zu prüfen)

1. Wände haben Länge > 0 und zwei verschiedene Knoten.
2. Öffnungen liegen vollständig in ihrer Wand und überlappen sich nicht.
3. Äußere und innere Ringe jedes Raumpolygons sind einfach; Räume überlappen sich je Level nicht.
4. Alle Referenzen sind auflösbar; IDs sind stabil über Revisionen.
5. Jedes Maß hat Herkunft.
6. Operationen mit Autor `assistant` oder `pipeline` dürfen weder verifizierte Werte noch Werte mit `method` `manual` oder `user_measurement` ändern, solche Elemente nicht löschen und vom Nutzer einzeln gelöschte Elemente nicht stillschweigend neu anlegen (stattdessen `Conflict`). Das gilt auch mittelbar: Würde das Verschieben eines Knotens eine manuell gesetzte Öffnung mitbewegen, entsteht ein `Conflict`. Außerdem gilt: Verletzt das Ergebnis ein bestätigtes `Measurement`, wird die Operation abgewiesen.
7. Verletzt eine Nutzeroperation ein bestätigtes Maß, braucht sie eine ausdrückliche Bestätigung; das Maß erhält dann den Status `superseded`.

## Abgrenzung zum Interior Scene Graph

Der Scene Graph referenziert `buildingRevisionId` und bauliche Entitäten per ID. Er kann Geometrie **nicht** ändern. Nach einer Geometrieänderung wird die Einrichtung neu validiert; ungültige Platzierungen werden markiert, nicht gelöscht. Details: [INTERIOR_DESIGN_ARCHITECTURE.md](INTERIOR_DESIGN_ARCHITECTURE.md).

## Austauschformate

IFC ist Export-/Importziel, nicht internes Modell (zu komplex für Editor und Rekonstruktion). glTF dient der Darstellung. Mapping-Verluste werden pro Format dokumentiert. Unkalibrierte Etagen: glTF-Export gesperrt (glTF ist metrisch); PDF/SVG nur ohne Maßangaben und mit Hinweis.
