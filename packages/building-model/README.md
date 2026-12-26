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
- Operationen: `AddSource`, `DeleteSource`, `AddElement`, `DeleteElement`, `DeleteLevel`, `SplitWall`, `SetAttribute`, `MoveNode`, `ConfirmMeasurement`, `CalibrateScale`, `ResolveConflict`; `commit`, `accept_proposal`, `undo`, `restore`.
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
- Vorschläge ohne Massstab (P2-003): Reicht die nahe Umgebung nicht, wird der ganze Lauf auf der Etage der Löschung ausgerichtet (`alignment.py`: Verschieben, Drehen, Strecken; Knoten **und** Öffnungen müssen passen). Danach zählt die Lage wie bei einem Lauf mit Massstab, auch für andere Typen; Ergebnis höchstens `uncertain`. Was dort näher an einem bestehenden gleichen Element liegt als am Gelöschten, gilt als dessen Wiedererkennung.
- **Hinweise** (`disclosure.py`, P2-004): `unchecked_deletions(history, proposal)` (Rückgaben von `accept_proposal`) nennt Gelöschtes, das unter den übernommenen Elementen wieder da sein könnte, mit bis zu fünf Fundstellen (`candidates`, nächste zuerst; leer, wenn die Stelle unbekannt ist). Ausgeschlossen wird nur mit Beleg: nichts Verwechselbares im Lauf, oder der Lauf ist sicher ausgerichtet (bzw. dieselbe Etage), drei Viertel der Umgebung sind erkannt und kein neues Element liegt dort oder je Achse bis 2 m (plus 200 mm Ausrichtfehler) daneben. Länge und Typ innerhalb der verwechselbaren Typen zählen nicht. Neu ist, was keinem bestehenden Element entspricht; jedes bestehende wird nur einmal wiedererkannt. Hat auch die Etage der Löschung keinen Massstab, darf gar nichts Verwechselbares neu sein. Ein Konflikt an einem anderen Element ändert nichts. Knoten werden nur genannt, wenn sie ohne Wand hinzukommen.
- `CalibrateScale` prüft automatisch erzeugte, nicht bestätigte Elemente der Etage erneut; hat die Etage der Löschung erst jetzt einen Massstab, auch später entstandene Elemente der anderen kalibrierten Etagen. Treffer sind offene Konflikte mit `existing_element` und `deletion_id`; das Element bleibt stehen. `take_proposed` heisst hier "bleibt gelöscht": Element und alles, was nur automatisch daran hängt (`dependents`), entfallen, der Vermerk lernt die Fundstelle. Hängt Bestätigtes daran, wird abgewiesen; ein bestätigtes Mass verlangt `confirm_supersede`. `keep_existing` bestätigt das Element.
- Das Paket weist das Kalibrieren wegen dieser Nachprüfung nie ab (die API hat eigene Grenzen). `commit_checked` nennt danach nach denselben Regeln alles, was auf der kalibrierten Etage ungeklärt ist; was daran als Konflikt vorliegt (samt Abhängigem), zählt nicht. Bestätigtes und auf dieser Etage selbst Gelöschtes auch nicht. Reicht das Budget (`RECHECK_COMPARISONS`, je einmal für Konflikte und Hinweise) nicht, wird genannt, nicht ausgeschlossen; Vermerke ohne Fundstelle können dann auch andere Etagen betreffen. Ein voller Konfliktspeicher lagert in die Revision aus.
- Automatisch neue Etagen mit gleichem Index oder überlappender Höhe sind ein `Conflict`. Die Löschsperre hängt davon nicht ab.
- Nach (Neu-)Kalibrierung (`Level.scaleStamp`) sind ältere Vorschläge für die Etage gesperrt; neue Etagen brauchen den Massstabsstatus des Vorschlags.
- Entfernte IDs (`Building.retiredIds`, auch durch Restore/Undo) werden nicht wiederverwendet; Ausnahmen: aufgelöster Konflikt für dasselbe gelöschte Element gleichen Typs, und eine aus ihrem Konflikt angenommene, dann per Undo entfernte Neuanlage; nur dieser Konflikt kann sie erneut anlegen.
- Automatische Masse haben höchstens 10 mm Toleranz.
- `DeleteLevel` (`levelId`, nur Nutzer) verwirft eine Etage samt Inhalt (P4-004). Je Element entsteht **kein** Löschvermerk, damit sich derselbe Plan danach ohne Rückfragen neu übernehmen lässt; frühere Vermerke halten vorher ihre letzte Lage fest und bleiben. Alle IDs bleiben gesperrt; über 20.000 je Gebäude verdichtet `Building.retiredHashes` sie zu Prüfsummen (bis 200.000, danach wird Löschen abgewiesen). Geprüft wird mit `is_retired`, nicht mit `retired_ids`. Offene Konflikte der Etage werden `resolved` ohne `resolution` (keine Entscheidung), auch ausgelagerte, soweit `commit` den Verlauf kennt. Bestätigtes oder Manuelles darauf (auch die Kalibrierung) verlangt `confirmSupersede`; Treppen anderer Etagen dorthin müssen vorher gelöscht werden. Ein Vorschlag aus der Zeit vor einer Neukalibrierung bleibt gesperrt, auch wenn die kalibrierte Etage inzwischen gelöscht ist.
- `SplitWall` (`wallId`, `nodeId`, `position` oder `null`, `newWallIds`, nur Nutzer) teilt eine Wand an einem neuen (`position` gesetzt) oder vorhandenen Knoten, höchstens 5 mm neben der Achse. Ein neuer Knoten wird auf die Achse gerundet, ein vorhandener bleibt, wo er ist. Beide Teile erben Masse, Herkunft und Bestätigung; Öffnungen behalten ID und Lage (Abstand auf 1 mm gerundet), Räume Fläche und ID. Ein Material liegt danach auf beiden Teilen, das zweite mit der abgeleiteten ID `<zweite Wand>:<Material>`. Es entsteht **kein** Löschvermerk, die alte ID bleibt gesperrt. Frühere Vermerke und offene Konflikte folgen ihrem Teil; eine offene Frage zur Wand selbst gilt danach für beide Teile einzeln. Ein Mass von einer Öffnung zu einer Ecke, die nicht mehr an derselben Wand liegt, wird ungültig (bestätigt: nur mit `confirmSupersede`). Wer danach eine Hälfte löscht, ist geschützt wie beim Löschen, bei einer kürzeren Hälfte teils als Hinweis statt als Konflikt.
- Sonst kaskadiert Löschen nicht. `ConfirmMeasurement` setzt `user_confirmed`, nie `measured`.

## Obergrenzen

Alle in `tolerances.py`, als Schemagrenzen vor jeder Geometrieprüfung (u. a. 20 Etagen, 5000 Elemente, je Etage 600 und je Gebäude 3000 Begrenzungs-/Umrisspunkte, 200 Punkte je Ring, 16 Ringe, Koordinaten ±10 km, Messtoleranz 100 mm, 2000 Operationen je Vorschlag). Gemessen (ungünstige Bandräume am Limit): Prüfung je Operation höchstens 0,7 s, Laden von fünf vollen Etagen 2,1 s. Unveränderte Etagen werden je Operation nicht erneut auf Raumgeometrie geprüft. Ein Vorschlag mit 2000 Operationen kann damit viele Minuten dauern.

## Grenzen der Löschsperre

Ein gelöschtes Element, das mit neuer ID wiederkommt, wird **nicht erkannt**, wenn
- Stelle **und** Umgebung nicht mehr passen und es zugleich eine andere Form hat, freistehend mehr als 2 m verschoben ist (je Achse, auf jeder Etage) oder an einer anderen Wand sitzt; für Knoten, Masse und Material gilt die 2-m-Regel nicht,
- es als **anderer Typ** mehr als 2 m verschoben ist und die Umgebung nicht passt, oder wenn weniger als drei Nachbarknoten bekannt sind,
- eine Treppe oder ein festes Element als Wand oder Öffnung nur auf einem **Teil** einer Aussenkante erscheint (Länge ausserhalb von 10 % bzw. 100 mm) oder auf einer Kante, die nicht zu den acht längsten gehört,
- es verschoben oder auf einer Kante erscheint und an der neuen Stelle ein bestehendes gleiches Element liegt, oder auf einer anderen Etage mehr als drei Viertel der Umgebung zu einem bestehenden gleichen Element passen (gilt als dessen Wiedererkennung),
- seine Etage durch `DeleteLevel` oder Wiederherstellen ganz fehlt: dann ist ihr Massstab nicht belegt und Typwechsel oder Verschiebung auf andere Etagen zählen nicht,
- der Lauf versetzt liegt und mehr als die Hälfte der gespeicherten Umgebung fehlt, anders ist oder von zusätzlichen Knoten verdrängt wird (ohne Massstab: mehr als ein Viertel), etwa nach starkem Umbau oder mehreren versetzt übereinander angelegten Läufen,
- eine Wand in einem versetzten Lauf zugleich geteilt oder zusammengeführt wurde,
- ein erster Vorschlag Knoten genau auf bestehende Knoten einer anderen Stelle legt (Versatz um ein ganzes Rastermass) und ein zweiter die Tür daran hängt,
- der Plan gespiegelt ist,
- es als Platte, Raum, Knoten oder Mass statt als Wand, Öffnung, festes Element oder Treppe erscheint,
- es als anderer Typ erscheint und die Länge nicht passt oder kein gemeinsamer Massstab besteht, auch an derselben Stelle; als Länge einer Fläche gilt der Bereich von der langen Seite (oder längsten Aussenkante) bis zum Durchmesser, auf einer Aussenkante deren Länge,
- es in einem versetzten Lauf auf einem bestehenden etwa gleich grossen Element liegt (Mitte bis 200 mm je Achse, Länge und Breite bis 10 % oder 100 mm, Winkel bis 15 Grad: gilt als dessen Wiedererkennung) und weniger als ein Drittel der gelöschten Stelle zusätzlich überdeckt,
- es in einem versetzten Lauf in der Umgebung strikt besser zu einem bestehenden Element passt.

Auf einer neuen Etage werden solche Fälle genannt (Hinweis) statt verschwiegen; sie sind damit nicht erkannt. **Nicht** genannt wird:
- was als Platte, Raum, Knoten oder Mass statt als Wand, Öffnung, festes Element oder Treppe erscheint,
- was der sicher ausgerichtete Lauf mehr als 2 m daneben oder in einem zweiten Exemplar des Plans zeigt,
- was als Wiedererkennung eines bestehenden Elements gilt (Mitte bis 200 mm je Achse, Länge und Breite bis 10 % oder 100 mm), auch wenn dieses selbst im Lauf fehlt. Ausnahme: überdeckt das neue Element mindestens ein Drittel der gelöschten Stelle, das sein bestehendes Gegenstück nicht überdeckt, wird es gefragt oder genannt (etwa die ganze Wand, von der nach `SplitWall` nur ein kurzer Rest gelöscht wurde). Flächen zählen dabei mit ihrer konvexen Hülle, Knoten nie,
- was eine Entscheidung verdeckt: ein Element bekommt höchstens einen Konflikt, zum wahrscheinlichsten Vermerk. Wird es dann hinzugefügt oder nach dem Kalibrieren behalten, nennt niemand, dass es (oder was daran hängt) auch zu einem zweiten Vermerk passen könnte,
- was auf derselben Etage aus einem Lauf mit anderem Ursprung stammt: dort gelten die Koordinaten als gemeinsam,
- die sechste und weitere Fundstellen; der Vermerk selbst wird genannt.

Zufallssuche (künstliche Pläne, Längenfaktor 0,4 bis 2, Versatz bis 2 m je Achse, mit und ohne Massstab, vor und nach dem Kalibrieren): 678 Rückkehren, keine still; davor blieben 23 von 25 still. Hinweise je Lauf bei rund 3,5 Löschungen: derselbe Plan 0,3 bis 0,45 (höchstens 5), fremder Plan alle Vermerke (3,4 bis 3,6), meist ohne Fundstelle, weil sich seine Lage nicht bestimmen lässt. Kurze Reste nach `SplitWall` (100 bis 900 mm, Lauf gedreht, versetzt, teils nur ein Ausschnitt): 212 Rückkehren der ganzen Wand, keine still.

Weiter gilt:
- Fehlt die Etage der Löschung, ist auch kein Ausrichten des Laufs möglich; dann steht jeder solche Vermerk bei jedem späteren Lauf mit Verwechselbarem als Hinweis ohne Fundstelle da, auch neben einem Konflikt (`level_id` zeigt dann auf eine Etage, die es nicht mehr gibt). Ausserdem fehlen ihre Elemente als Gegenprobe. Gemessen (künstliche Pläne, rund vier Löschungen, danach `DeleteLevel`): ohne Massstab im Mittel 0,5 fremde Rückfragen je Lauf (höchstens 7), mit Massstab 6,5 (höchstens 26, mit Etage 0,2); war die gelöschte Etage kalibriert, kommen sie beim Kalibrieren der neuen.
- Nach dem Kalibrieren fragt die Prüfung auch nach Elementen, die schon da waren, als auf einer anderen Etage gelöscht wurde: die Reihenfolge steht nicht im Stand. Gemessen im Mittel 0,1 Rückfragen je Lauf bei demselben, 1,7 (höchstens 14) bei fremdem Grundriss mit rund vier Löschungen.
- Der Lauf bestimmt alle geprüften Merkmale. Absichtlich verfälschte Ausgaben kann diese Prüfung nicht ausschliessen; Schutz ist dann die Übernahme durch den Nutzer. Eine Vorschlags-API muss Autor, `sourceId`, Methode und Massstabsstatus serverseitig setzen und Automatik mit eigener Identität führen.
- Zu viele Rückfragen sind möglich bei Boden-Decke-Massen (ein Mass je Etage, der Wert zählt nicht), Material auf der anderen Seite derselben Wand, gleich grossen Platten oder Räumen und, ohne Massstab, einzeln stehenden Wänden, Massen und Material an Wänden, Elementen anderen Typs mit ähnlicher Länge bis 500 mm neben der gelöschten Stelle (unter drei Nachbarknoten hat eine Strecke keine vergleichbare Form).
- Die 2-m-Regel für andere Etagen und andere Typen kostet Rückfragen, wenn nahe einer gelöschten Küche oder Treppe andere etwa gleich lange Türen, Wände oder Einbauten neu erkannt werden. Gemessen auf künstlichen Grundrissen mit zehn Löschungen (Türen, Fenster, Einbauten) und einem neuen Geschoss aus 99 Teilen: fremder Grundriss in gleicher Lage im Mittel 13 bis 14 Rückfragen, in jedem zehnten Fall 18 oder mehr, höchstens 25; leicht anderes Regelgeschoss 11 (höchstens 18); weit versetzter fremder Grundriss 8 (höchstens 21). Bei 30 Löschungen 26, 29 und 16 (höchstens 36). Der Zusatz "gleiche Wand, gleiche Form" trifft bei Normtüren oft; eine Grenze von 1 m Versatz spart im Mittel nur 0,9 Rückfragen und liesse eine in derselben Wand weiter verschobene gelöschte Tür still zurück.
- Ein Vermerk hält höchstens acht Sichtungen: die sieben ersten und die jüngste Lage vor dem Verschwinden der Bezüge (nach einem Restore mit mehr als acht: die erste und die sieben jüngsten). Weitere abgelehnte Funde schützt nur noch ihr Konflikt.
- Wird eine Revision wiederhergestellt, die nicht im selben Massstab liegt, entfällt der Vermerk schon bei gleicher ID.
- Rechenaufwand je Vorschlag ist begrenzt (`MAX_COMPARISONS`, vor P4-004 aus Messungen hochgerechnet 2 bis etwa 10 Minuten, seither weniger, am Limit nicht neu gemessen; danach werden Neuanlagen abgewiesen). Übernahme gemessen: 121 Knoten mit 30 Löschungen 2 bis 4 s, 336 Knoten mit 50 Löschungen 13 bis 21 s. Schranken und Gedächtnis dafür stehen in `surroundings.py`; sie ändern weder Ergebnis noch Zählung. Nicht mitgezählt ist die Invariantenprüfung je Operation und Durchgang. Annahmen gehören in einen abbrechbaren eigenen Prozess mit Zeitgrenze.
- Entfällt ein Vermerk, weil das Element per Restore zurück ist, bleiben seine offenen Konflikte stehen und können nur noch abgelehnt oder als weiteres Element angenommen werden.
- Durch Undo/Restore verschwundene Elemente erhalten keinen Löschvermerk.
- Echte Elemente eines anderen Geschosses, die genau über einem gelöschten liegen oder in gleicher Umgebung stehen (Reihenhaus, Regelgeschoss), werden je Exemplar ein Konflikt. Abhängige Elemente (Tür in strittiger Wand) werden mit Grund abgewiesen und brauchen einen neuen Lauf.
- Ältere Dokumente mit Vermerken aus P1-001 (`geometry`) werden beim Laden abgewiesen, statt ihren Schutz zu verlieren. Produktive Dokumente gibt es nicht; die Schemaversion bleibt `1.0`.
- Vermerke werden nie abgebaut; an ihren Grenzen (oder 5 MB je Dokument in der API) wird auch weiteres Löschen abgewiesen.
- Ausgelagerte Konflikte stehen in `Revision.conflicts`. Die API führt dafür eine eigene Tabelle (`conflict_states`) und gibt bei Übernahme, Kalibrieren und `DeleteLevel` alle letzten Stände mit. Konflikte behalten den Inhalt der Vorschläge samt Namen.

## Nicht umgesetzt

- `MergeSpaces`/`SplitSpace`, Ändern von Wandknoten, Messtoleranz, Treppen-Etagen, Materialziel und `Georeference` (nur im Schema).
- Raumableitung aus dem Wandgraphen; Raumflächen als Ausgabe.
- Kalibrierung eines noch nicht übernommenen Kandidaten (`candidateId`).
- Modellmigrationen (es gibt nur `1.0`, ADR-0015) und IFC-Export. Speicherung liegt in `services/api`, glTF und Pläne in `packages/geometry`.
- Konkurrierende Materialzuweisungen werden nicht als Konflikt erkannt.
- Gleichwertige Massbezüge werden nur für deckungsgleiche Punkte, Flächen (exakt bei achsparallelen Wänden) und Höhen erkannt.
- Keine Skalierungsoptimierung: Raumüberlappung ist paarweise und exakt, ungemessen bei grossen Etagen.
