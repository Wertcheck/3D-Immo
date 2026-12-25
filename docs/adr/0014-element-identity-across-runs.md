# ADR-0014: Wiedererkennung gelöschter Elemente über Rekonstruktionsläufe

- Status: Vorgeschlagen
- Datum: 2026-12-24

## Kontext
Jeder Lauf vergibt neue IDs. Ursprung, Drehung, Massstab, Etage, Quelle und Typ eines Funds bestimmt der Lauf selbst. Eine manuelle Löschung darf trotzdem nicht unbemerkt rückgängig werden (Invariante 6), und echte neue Elemente müssen weiter entstehen. P1-001 sperrte nach Nähe, Quelle oder pauschal nach Typ: teils umgehbar, teils zu breit.

## Entscheidung
Der **Löschvermerk ist die logische Identität** des Gelöschten. Er sammelt bis zu acht **Sichtungen**: Lage, Form (Länge; bei Flächen Schwerpunkt, Durchmesser und Fläche der konvexen Hülle: anders als eine achsparallele oder kleinste Hülle springen sie weder bei Drehung noch bei kleinen Ungenauigkeiten), Endpunkte der Wirtswand, die acht nächsten Knoten, Etage, Massstabsstand; keine Inhalte. Neue Sichtungen entstehen, wenn Bezüge verschwinden, beim Wiederherstellen und wenn der Nutzer einen Fund mit "bleibt gelöscht" ablehnt.

Eine automatische Neuanlage wird mit allen Sichtungen verglichen, im Zusammenhang des ganzen Vorschlags. Werden Knoten oder Wände daraus nicht übernommen, zählt zusätzlich der Vergleich ohne sie, wiederholt bis sich nichts mehr ändert: Nicht Übernommenes darf sperren, nie freigeben. Wird das nach sechs Durchgängen nicht stabil, wird der Vorschlag abgewiesen.

| Merkmal | Bedeutung |
|---|---|
| gleiche ID | sicher |
| gleiche Stelle (Mitte bis 500 mm; Wände auch seitlich nah und halb überlappend, Flächen halb überlappend) | Treffer; mit gleicher Form wahrscheinlich, sonst unsicher |
| gleiche Umgebung: dieselbe Anordnung der Nachbarknoten nach Verschieben und Drehen, ohne Massstab auch Strecken (mindestens drei Knoten und 50 %, ohne Massstab 75 %) | Treffer trotz anderem Ursprung oder Geschoss, auch auf derselben Etage |
| verschoben: gleiche Form an derselben Wand; freistehend bis 2 m auf derselben Etage oder bei zu wenig Umgebung (Wand, Raum, Platte, Treppe, festes Element) | unsicher |
| zu wenig Umgebung (unter drei Knoten, bei Räumen häufig; Platten immer, ihre Knoten liegen unter ihnen) | gleiche Form genügt, unsicher; ohne Massstab gleiches Verhältnis von Fläche zu Durchmesser bzw. Breite zu Wandlänge, bei einzelnen Strecken gleich viele Nachbarknoten |
| anderer Typ (Wand, Öffnung, festes Element, Treppe) | nur mit passender Länge (bei Flächen zwischen langer Seite und Durchmesser) **und** gleicher Stelle oder Umgebung, unsicher |
| Quelle | nur Hinweis in der Begründung, entscheidet nie |
| Etage | Hinweis in der Begründung; begrenzt vor allem die 2-m-Regel für Verschobenes. Folge: Freistehendes kann auf einer anderen Etage ab 500 mm Versatz bei nicht passender Umgebung unbemerkt zurückkommen |

Kein Treffer ist, was an der Stelle eines gleichen Elements liegt oder in der Umgebung strikt besser zu einem passt, das schon **vor dem Vorschlag** bestand; passt die Umgebung des Gelöschten vollständig, zählt das nicht. Auf der Etage der Löschung entfällt der Umgebungsvergleich nur, wenn Wand oder Wirtswand an vorher bestehenden Knoten hängt, die an den damals festgehaltenen Stellen liegen (sonst träfe er im symmetrischen Zimmer die Gegenwand). Ein Knoten gilt nur als gelöscht, wenn alle seine Wände es auch sind.

Jeder Treffer wird ein `Conflict` mit Vermerk (`deletionId`), Stufe (`certainty`: certain, likely, uncertain) und Gründen. Derselbe Fund in späteren Läufen verweist auf den vorhandenen Konflikt (`known_conflict`) statt erneut zu fragen. Wurde eine Sichtung umgerechnet, wird zusätzlich ohne Massstab verglichen, weil Läufe noch im früheren liegen können. Jeder Vorschlag hat ein Vergleichsbudget über alle Durchgänge; ist es verbraucht, werden weitere Neuanlagen abgewiesen. Nichts wird automatisch wiederhergestellt oder als Verschiebung oder Typänderung gedeutet.

**Konfliktspeicher:** Im Building Model stehen höchstens 1000 Konflikte (und 3000 Punkte); weitere stehen vollständig in der Revision. `list_conflicts` blättert über alle, `conflict_summary` zählt nach Ursache, `ResolveConflict` wirkt auf alle. Nach Undo/Restore gilt jede Entscheidung wie im Zielstand. Offene Konflikte blockieren keine Kalibrierung mehr; danach sind ihre Vorschläge veraltet und nur noch ablehnbar.

## Alternativen
- **Nur Abstand, grösserer Radius:** scheitert an anderem Ursprung und sperrt Nachbarn.
- **Typsperre im ganzen Gebäude:** lückenlos beim Typ, blockiert aber ganze Geschosse. Verworfen (Vorgabe).
- **Gewichtete Summe mit Konfidenzwert:** Gewichte wären unkalibriert und dürften laut `BUILDING_MODEL.md` nicht als Wahrscheinlichkeit erscheinen; Stufen mit Gründen sind prüfbar. Erneut bewerten, wenn echte Läufe mit Referenz vorliegen.
- **Gesamten Lauf erst registrieren, dann vergleichen:** genauer, gehört in die Rekonstruktionspipeline (ADR-0010) und ersetzt die Prüfung im Modell nicht, weil deren Ausgabe nicht vertrauenswürdig ist.
- **Stabile IDs vom Lauf verlangen:** nicht prüfbar, gleiche Begründung.
- **Eigene Konflikttabelle:** sinnvoll, sobald die API Vorschläge annimmt; die Domänenschnittstelle bleibt dabei gleich.

## Konsequenzen
- Schwellen sind Startwerte aus synthetischen Grundrissen (Messung in `work/items/P1-002-elementidentitaet/report.md`), nicht an echten Läufen kalibriert.
- **Keine Garantie gegen beliebige Eingaben.** Ohne Übereinstimmung in Lage, Umgebung und Form gibt es kein Merkmal, an dem Gelöschtes von Neuem zu unterscheiden wäre. Die Fälle stehen im README des Pakets.
- Offen vor einer Vorschlags-API: 2-m-Regel auch über Etagen und bei Typwechsel, Vergleich von Kanten statt nur Mitten bei Flächen; Fehlalarme dafür neu messen.
- Bestehende Elemente werden nicht gegen Doppelerkennung geschützt; ein erneuter Lauf kann sie auf einer anderen Etage doppelt anlegen. Eigener Auftrag.

## Neu bewerten, wenn
- echte Läufe mit Referenz vorliegen (Schwellen, Trefferquote, Fehlalarme messen),
- die Vorschlags-API entsteht (Konflikttabelle, Laufzeit im Hintergrund) oder
- Gebäude mit vielen gleichen Wohnungen zu viele Rückfragen erzeugen.
