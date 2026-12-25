# packages/building-model

Schema, Operationen und Invarianten des Building Models (Schema `1.0`).

- Besitzer: `immo-geometry-engineer`
- Vertrag: `docs/architecture/BUILDING_MODEL.md`
- Code: `src/immo_model/`, Tests: `tests/`
- Stand: Entwicklungszwischenstand der Phase 1. **Nicht freigegeben** für produktiven Betrieb und für automatische Rekonstruktionsvorschläge.

```sh
.venv/bin/mypy
.venv/bin/python -m pytest
IMMO_PROPERTY_EXAMPLES=10000 .venv/bin/python -m pytest   # Abnahme Phase 1
```

## Umgesetzt

- Unveränderliche Entitäten mit Herkunft, Konfidenz, Verifikation; `Source`, `Deletion`, `Measurement`, `Conflict`, `Proposal`, `Revision`.
- Operationen: `AddSource`, `DeleteSource`, `AddElement`, `DeleteElement`, `SetAttribute`, `MoveNode`, `ConfirmMeasurement`, `CalibrateScale`, `ResolveConflict`; `commit`, `accept_proposal`, `undo`, `restore`.
- Invarianten 1-7 nach jeder Operation und beim Laden (`from_json`).
- Kanonisches JSON (camelCase, sortierte Schlüssel, Sammlungen nach ID) und SHA-256.

## Festlegungen, wo der Vertrag offen ist (restriktiv, zu bestätigen)

- `pipeline`/`assistant` ändern **keinen** vorhandenen Wert: jede Abweichung wird `Conflict` (Toleranz je Feld fehlt, Q-05). Automatisches Löschen ist immer ein `Conflict` (Lead-Entscheidung).
- `commit` nimmt nur Nutzeroperationen an; Automatik schreibt über `Proposal`.
- Raumbegrenzung `von`/`bis` sind Knoten auf der Wandachse (Fang 5 mm). Das abgeleitete Polygon ist das **Achspolygon**, nicht die innere Wandfläche.
- Räume dürfen sich nur an Rändern berühren; Löcher berühren weder Aussenring noch einander.
- `CalibrateScale` skaliert nur Grundrissgrössen (Koordinaten, Wanddicke, Öffnungs-Offset/-Breite, Umrisse), keine Höhen und keine Messwerte. Kaufmännische Rundung; Öffnungen werden dabei höchstens um Rundungsreste auf die Wandlänge begrenzt. Offene Konflikte blockieren nicht, ihre Vorschläge sind danach veraltet. Ein kalibrierter Vorschlag von vor der Kalibrierung legt auch keine neue Etage mehr an.
- Bestehende Etagen nehmen Vorschläge nur an, wenn Vorschlag und Etage `calibrated` sind.
- Löschsperre: `identity.py`, Regeln und Begründung in ADR-0014. Vermerke gelten gebäudeweit und entfallen nur, wenn der Nutzer eine Revision wiederherstellt, die das Element an derselben Stelle enthält. `AddSource` ist Nutzern vorbehalten.
- `accept_proposal` liefert je Operation ein `Outcome` (`applied`, `conflict`, `known_conflict`, `rejected`, …); nichts wird still verworfen.
- Automatisch neue Etagen mit gleichem Index oder überlappender Höhe sind ein `Conflict`. Die Löschsperre hängt davon nicht ab.
- Nach (Neu-)Kalibrierung (`Level.scaleStamp`) sind ältere Vorschläge für die Etage gesperrt; neue Etagen brauchen den Massstabsstatus des Vorschlags.
- Entfernte IDs (`Building.retiredIds`, auch durch Restore/Undo) werden nicht wiederverwendet; Ausnahmen: aufgelöster Konflikt für dasselbe gelöschte Element gleichen Typs, und eine aus ihrem Konflikt angenommene, dann per Undo entfernte Neuanlage; nur dieser Konflikt kann sie erneut anlegen.
- Automatische Masse haben höchstens 10 mm Toleranz.
- Löschen kaskadiert nicht. `ConfirmMeasurement` setzt `user_confirmed`, nie `measured`.

## Obergrenzen

Alle in `tolerances.py`, als Schemagrenzen vor jeder Geometrieprüfung (u. a. 20 Etagen, 5000 Elemente, je Etage 600 und je Gebäude 3000 Begrenzungs-/Umrisspunkte, 200 Punkte je Ring, 16 Ringe, Koordinaten ±10 km, Messtoleranz 100 mm, 2000 Operationen je Vorschlag). Gemessen (ungünstige Bandräume am Limit): Prüfung je Operation höchstens 0,7 s, Laden von fünf vollen Etagen 2,1 s. Unveränderte Etagen werden je Operation nicht erneut auf Raumgeometrie geprüft. Ein Vorschlag mit 2000 Operationen kann damit viele Minuten dauern.

## Grenzen der Löschsperre

Ein gelöschtes Element, das mit neuer ID wiederkommt, wird **nicht erkannt**, wenn
- Stelle **und** Umgebung nicht mehr passen und es zugleich eine andere Form hat, freistehend mehr als 2 m verschoben ist oder an einer anderen Wand sitzt,
- es freistehend auf einer **anderen Etage** mehr als 500 mm neben der alten Stelle liegt und die Umgebung nicht passt; die 2-m-Regel für Verschobenes gilt nur auf derselben Etage (oder wenn weniger als drei Nachbarknoten bekannt sind) und nur für Wände, Räume, Platten, Treppen und feste Elemente, nicht für Knoten, Masse und Material,
- es als **anderer Typ** mehr als 500 mm verschoben ist und die Umgebung nicht passt; dafür gibt es keine 2-m-Regel,
- eine Fläche in einem versetzten Lauf als Wand oder Öffnung auf ihrer **Kante** statt in ihrer Mitte erscheint (in der QA-Suche meist nicht erkannt), an derselben Stelle ab mehr als 500 mm zwischen den Mitten,
- der Lauf versetzt liegt und mehr als die Hälfte der gespeicherten Umgebung fehlt, anders ist oder von zusätzlichen Knoten verdrängt wird (ohne Massstab: mehr als ein Viertel), etwa nach starkem Umbau oder mehreren versetzt übereinander angelegten Läufen,
- eine Wand in einem versetzten Lauf zugleich geteilt oder zusammengeführt wurde,
- ein erster Vorschlag Knoten genau auf bestehende Knoten einer anderen Stelle legt (Versatz um ein ganzes Rastermass) und ein zweiter die Tür daran hängt,
- der Plan gespiegelt ist,
- es als Platte, Raum, Knoten oder Mass statt als Wand, Öffnung, festes Element oder Treppe erscheint,
- es als anderer Typ erscheint und die Länge nicht passt oder kein gemeinsamer Massstab besteht, auch an derselben Stelle; bei nicht rechteckigen Flächen (L-Form) gilt als Länge ein Wert aus Durchmesser und Fläche der konvexen Hülle, nicht die Aussenkante,
- es in einem versetzten Lauf auf einem bestehenden etwa gleich langen Element liegt (Mitte bis 200 mm je Achse, Länge bis 10 % oder 100 mm, Winkel bis 15 Grad: gilt als dessen Wiedererkennung),
- es in einem versetzten Lauf in der Umgebung strikt besser zu einem bestehenden Element passt.

Weiter gilt:
- Der Lauf bestimmt alle geprüften Merkmale. Absichtlich verfälschte Ausgaben kann diese Prüfung nicht ausschliessen; Schutz ist dann die Übernahme durch den Nutzer. Eine Vorschlags-API muss Autor, `sourceId`, Methode und Massstabsstatus serverseitig setzen und Automatik mit eigener Identität führen.
- Zu viele Rückfragen sind möglich bei Boden-Decke-Massen (ein Mass je Etage, der Wert zählt nicht), Material auf der anderen Seite derselben Wand, gleich grossen Platten oder Räumen und, ohne Massstab, einzeln stehenden Wänden, Massen und Material an Wänden, Elementen anderen Typs mit ähnlicher Länge bis 500 mm neben der gelöschten Stelle (unter drei Nachbarknoten hat eine Strecke keine vergleichbare Form).
- Ein Vermerk hält höchstens acht Sichtungen: die sieben ersten und die jüngste Lage vor dem Verschwinden der Bezüge (nach einem Restore mit mehr als acht: die erste und die sieben jüngsten). Weitere abgelehnte Funde schützt nur noch ihr Konflikt.
- Wird eine Revision wiederhergestellt, die nicht im selben Massstab liegt, entfällt der Vermerk schon bei gleicher ID.
- Rechenaufwand je Vorschlag ist begrenzt (`MAX_COMPARISONS`, aus Messungen hochgerechnet je nach Fall 2 bis etwa 10 Minuten; danach werden Neuanlagen abgewiesen). Nicht mitgezählt ist die Invariantenprüfung je Operation und Durchgang. Annahmen gehören in einen abbrechbaren Hintergrundprozess, nicht in die API-Anfrage.
- Entfällt ein Vermerk, weil das Element per Restore zurück ist, bleiben seine offenen Konflikte stehen und können nur noch abgelehnt oder als weiteres Element angenommen werden.
- Durch Undo/Restore verschwundene Elemente erhalten keinen Löschvermerk.
- Echte Elemente eines anderen Geschosses, die genau über einem gelöschten liegen oder in gleicher Umgebung stehen (Reihenhaus, Regelgeschoss), werden je Exemplar ein Konflikt. Abhängige Elemente (Tür in strittiger Wand) werden mit Grund abgewiesen und brauchen einen neuen Lauf.
- Ältere Dokumente mit Vermerken aus P1-001 (`geometry`) werden beim Laden abgewiesen, statt ihren Schutz zu verlieren. Produktive Dokumente gibt es nicht; die Schemaversion bleibt `1.0`.
- Vermerke werden nie abgebaut; an ihren Grenzen (oder 5 MB je Dokument in der API) wird auch weiteres Löschen abgewiesen.
- Ausgelagerte Konflikte stehen in `Revision.conflicts`. Die API lädt heute nur die Kopfrevision; vor einer Vorschlags-API braucht sie den ganzen Verlauf oder eine Konflikttabelle. Konflikte behalten den Inhalt der Vorschläge samt Namen.

## Nicht umgesetzt

- `MergeSpaces`/`SplitSpace`, Löschen von Etagen, Ändern von Wandknoten, Messtoleranz, Treppen-Etagen, Materialziel und `Georeference` (nur im Schema).
- Raumableitung aus dem Wandgraphen; Raumflächen als Ausgabe.
- Kalibrierung eines noch nicht übernommenen Kandidaten (`candidateId`).
- Persistenz von Revisionen und Vorschlägen, Migrationen (es gibt nur `1.0`), glTF/IFC-Export.
- Konkurrierende Materialzuweisungen werden nicht als Konflikt erkannt.
- Gleichwertige Massbezüge werden nur für deckungsgleiche Punkte, Flächen (exakt bei achsparallelen Wänden) und Höhen erkannt.
- Keine Skalierungsoptimierung: Raumüberlappung ist paarweise und exakt, ungemessen bei grossen Etagen.
