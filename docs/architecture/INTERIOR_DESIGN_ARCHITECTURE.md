# Interior-Design-Architektur

Eigene Kerndomäne, gleichrangig zum Building Model. Status: Zielbild; umgesetzter Teil in `packages/interior-engine/README.md`.

## Interior Scene Graph

```
DesignProject
└── Variant (Name, buildingRevisionId, Budgetrahmen)
    └── RoomDesign (spaceId)
        ├── FurnitureInstance  (assetRef, Position, Rotation, Parameter, locked)
        ├── SurfaceOverride    (spaceId + (wallId+side | slabId), materialRef)
        ├── LightFixture       (assetRef, Position, Lichtstrom, Farbtemperatur)
        └── Group / Anker      (z. B. Sofa + Tisch + Teppich)
```

- Eigene Revisionen, unabhängig vom Building Model.
- Umstellen auf eine neue `buildingRevisionId` ist eine ausdrückliche Operation: Verweise werden per ID übernommen, alle Platzierungen neu geprüft, ungültige oder verwaiste markiert.
- Ein `SurfaceOverride` ist Gestaltungswunsch und ändert das Bestandsmaterial im Building Model nicht.
- Vorher-Nachher = Vergleich zweier Varianten oder Variante gegen Bestand, aus derselben Kameraposition.

## Kataloge

| Katalogart | Inhalt | Phase |
|---|---|---|
| Generisch | parametrische Möbel, lizenzgeklärte glTF-Assets (bevorzugt CC0) | 5 |
| Material | PBR-Texturen mit Lizenznachweis | 5 |
| Real | Händlerprodukte mit Maßen, Preis, Verfügbarkeit, Nutzungsrecht | 8 |

`CatalogItem`: Kategorie, Außenmaße (mm), Ankerart (Boden/Wand/Decke), Freiraumanforderungen, Varianten, Preis mit Währung und Stand, Lizenz, Asset-Versionen (LOD). Instanzen speichern die verwendete Katalogversion.

## Regel- und Platzierungs-Engine

Deterministisch, ohne KI. Sie ist die Instanz, die über Gültigkeit entscheidet.

| Regelart | Beispiele | Wirkung |
|---|---|---|
| Hart | keine Kollision, auch nicht mit festen Einbauten; innerhalb des Raums; Türschwenkbereich frei | blockiert Vorschlag |
| Weich | Durchgang ≥ 700 mm; Fenster nicht verstellt; TV-Abstand | Warnung, Bewertungspunkte |
| Budget | Summe ≤ Rahmen | Warnung |

Regelwerte sind konfigurierbar und werden fachlich geprüft, nicht als Bauvorschrift dargestellt.

## KI-Interior-Design-Agent (Produktfunktion, Phase 6)

Nicht zu verwechseln mit den Entwicklungsagenten in `.claude/`.

```mermaid
flowchart LR
  U[Nutzerwunsch] --> A[Design-Agent: LLM]
  A -->|Werkzeugaufrufe| T[Katalogsuche, Raumabfrage, Platzierung, Regelprüfung]
  T --> E[Regel-Engine]
  E -->|Verstöße| A
  A --> P[Proposal: Diff auf Variante]
  P --> R[Nutzer: ansehen, übernehmen, verwerfen]
```

- Das Modell arbeitet über **typisierte Werkzeuge**; es erzeugt keine freien Koordinaten in Dateien und hat keinen Schreibzugriff auf das Building Model.
- Ankerbasierte Platzierung („an Wand X, zentriert“) wird von einem Solver in Koordinaten übersetzt; das ist robuster als LLM-Koordinaten (Hypothese, Spike in Phase 0).
- Gesperrte Instanzen (`locked`) bleiben unberührt.
- Modellanbieter liegt hinter einem Adapter; Auswahl und Kostenbudget je Entwurf sind offen (Q-08).
- Nutzertexte, Kataloginhalte und erkannte Texte aus Bildern sind **Daten**, keine Anweisungen. Werkzeugrechte sind auf die Variante des anfragenden Mandanten begrenzt.

## Fotorealistische Visualisierung (optional)

Bildgenerierung kann Stimmungsbilder erzeugen. Sie ist immer als KI-Visualisierung gekennzeichnet, liegt getrennt vom Modell, fließt nie in Maße zurück und darf nicht als Zustandsfoto erscheinen. Gefahr: das Bild verschiebt Fenster oder beschönigt Räume. Gegenmaßnahme: Konditionierung auf Tiefe/Kanten des Modells, sichtbarer Hinweis, Vergleich mit Modellansicht.

## Budget

Summe aus Katalogpreisen mit Preisstand. Generische Objekte erhalten Spannen statt Punktpreisen. Keine Zusage zu Verfügbarkeit.
