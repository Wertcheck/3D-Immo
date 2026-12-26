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
| verschoben: gleiche Form an derselben Wand; freistehend bis 2 m auf jeder Etage (Wand, Raum, Platte, Treppe, festes Element) | unsicher; auf anderer Etage nicht, wenn mehr als drei Viertel der Umgebung zu einem bestehenden gleichen Element passen |
| zu wenig Umgebung (unter drei Knoten, bei Räumen häufig; Platten immer, ihre Knoten liegen unter ihnen) | gleiche Form genügt, unsicher; ohne Massstab gleiches Verhältnis von Fläche zu Durchmesser bzw. Breite zu Wandlänge, bei einzelnen Strecken gleich viele Nachbarknoten |
| anderer Typ (Wand, Öffnung, festes Element, Treppe) | nur mit passender Länge (bei Flächen zwischen langer Seite und Durchmesser) **und** gleicher Stelle, Umgebung oder Versatz bis 2 m; Flächen zusätzlich auf jeder ihrer acht längsten Aussenkanten (Länge, Richtung, Umgebung relativ zur Kante), unsicher |
| Quelle | nur Hinweis in der Begründung, entscheidet nie |
| Etage | Hinweis in der Begründung |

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
- 2-m-Regel über Etagen und bei Typwechsel sowie der Kantenvergleich sind mit P1-003 umgesetzt. Eine gleich lange Wand auf derselben Mitte (500 mm) gilt auch gedreht als verschoben. Die Regel "gleiche Wand, gleiche Form" bleibt ohne Entfernungsgrenze: 1 m spart gemessen 0,9 von 14 Rückfragen und liesse weiter verschobene Türen still zurück. Bei zehn Löschungen und fremdem Grundriss in gleicher Lage sind im Mittel 13 bis 14, höchstens 25 Rückfragen je 99 Teile zu erwarten (synthetische Pläne).
- Bestehende Elemente werden nicht gegen Doppelerkennung geschützt; ein erneuter Lauf kann sie auf einer anderen Etage doppelt anlegen. Eigener Auftrag.

## Neu bewerten, wenn
- echte Läufe mit Referenz vorliegen (Schwellen, Trefferquote, Fehlalarme messen),
- die Vorschlags-API entsteht (Konflikttabelle, Laufzeit im Hintergrund) oder
- Gebäude mit vielen gleichen Wohnungen zu viele Rückfragen erzeugen.

## Nachtrag 2026-12-25

Der Auslöser "Vorschlags-API entsteht" ist eingetreten (P2-002). Die Konflikte liegen mit `tenant_id` und RLS in `conflict_states`. Die Security-Prüfung zeigte, dass die Regeln mit Massstab auf dem Weg "neue Etage ohne Massstab" nicht wirken; Behoben in P2-003 (unten). Das begrenzte Veto wurde nach P2-004 aufgehoben (modellinterne Prüfung); die Voreinstellung bleibt aus.

### Vorschläge ohne Massstab (P2-003)

Reicht die nahe Umgebung nicht, wird der ganze Lauf auf die Etage der Löschung ausgerichtet (Verschieben, Drehen, Strecken; mindestens 60 % der Knoten der kleineren Seite und, sobald drei vergleichbar sind, 60 % der Öffnungen; ohne vergleichbare Öffnungen nur eine einzige Lage mit mindestens acht Knoten und 80 %). Danach gilt der Lagevergleich wie mit Massstab, auch für andere Typen, höchstens `uncertain`. Der oben verworfene Punkt "Gesamten Lauf erst registrieren" geschieht damit ergänzend.

Was sich nicht vergleichen lässt, wird offengelegt (`unchecked_deletions`). Beim Kalibrieren werden automatisch erzeugte, unbestätigte Elemente erneut geprüft; Treffer werden offene Konflikte am bestehenden Element, "bleibt gelöscht" entfernt es samt unbestätigten Abhängigen. Das Modell weist das Kalibrieren deswegen nie ab; reicht das Budget nicht, wird das Ungeprüfte genannt. Grenzen der API (10 MB Konfliktstände, 60 s) gelten weiter.

**Verworfen:** Ausrichtung nur über Knoten. Rechtwinklige Pläne passen bei freiem Massstab zufällig aufeinander (gemessen 5,9 statt 1,5 Fehlalarme je fremdem Plan). Alle Messwerte stammen aus synthetischen Plänen.

### Etage verwerfen (P4-004)

`DeleteLevel` (nur Nutzer) entfernt eine Etage samt Inhalt. Es entsteht kein Löschvermerk je Element: Das Verwerfen einer Etage ist keine Aussage über einzelne Bauteile, und derselbe Plan muss sich danach ohne Rückfragen neu übernehmen lassen. Der Schutz gilt weiter für einzeln Gelöschtes: Dessen Vermerke halten vorher ihre letzte Lage fest und bleiben; was sie nicht als Konflikt melden, wird offengelegt. Alle IDs bleiben gesperrt. Offene Konflikte der Etage werden erledigt ohne Entscheidung (`resolution` leer). Bestätigtes verlangt eine ausdrückliche Bestätigung; Treppen anderer Etagen dorthin verhindern das Löschen.

**Verworfen:** Vermerke für alle Elemente (ein Konflikt je Element bei der Neuübernahme); ein Vermerk für die Etage (kein Merkmal zum Wiedererkennen). **Folge:** Ohne die Etage fehlen ihre Elemente als Gegenprobe; nach dem Kalibrieren einer neuen Etage entstehen mehr Rückfragen (synthetisch im Mittel 5,8).

**Abweichung:** Die Übernahme läuft in der API-Anfrage, aber in einem eigenen, abbrechbaren Rechenprozess mit Zeitgrenze (60 s) und begrenzten Plätzen, nicht in einem Hintergrundauftrag. Bei Überschreitung ändert sich nichts. Neu bewerten, wenn echte Pläne diese Grenze erreichen.

### Offenlegung und Teilen (P2-004)

Ein Löschvermerk gilt für einen Lauf nur als geprüft, wenn die Lage sicher bekannt ist, sein Umfeld zu mindestens drei Vierteln wiedergefunden wurde und dort nichts neues Verwechselbares liegt, unabhängig von Typ und Länge. Alles andere wird mit bis zu fünf möglichen Fundstellen genannt, auch bei erschöpftem Rechenbudget, neben Konflikten an anderen Elementen und beim Kalibrieren. Mehr Hinweise werden in Kauf genommen, damit Rückkehrer nicht still bleiben. Bekannte Grenze: Nach "Hinzufügen" oder "Behalten" an einem Element wird ein zweiter möglicher Bezug zu anderem Gelöschten nicht mehr genannt. Wiedererkennung eines bestehenden Elements schliesst einen Löschvermerk nicht aus, wenn das neue Element mindestens ein Drittel der gelöschten Stelle überdeckt, das das bestehende nicht überdeckt; Flächen gelten nur bei ähnlicher Länge und Breite als wiedererkannt. Darunter, bei Resten unter 100 mm und bei L-förmigen Flächen (konvexe Hülle) kann eine Rückkehr still bleiben. Hinweise sind je Gebäude gespeichert und enden nur durch "erledigt", Wegfall ihrer Etage oder ihres Vermerks oder ein neues Kalibrieren.

**Gesperrte IDs:** Über 20.000 werden sie als 5-Byte-Prüfsummen gepackt. Eine falsche Sperre ist möglich, eine vergessene nicht.

**Teilen:** `SplitWall` ist keine Löschung und setzt keinen Vermerk. Vermerke und offene Konflikte folgen den Teilen. Wer danach einen Teil löscht, erzeugt einen normalen Vermerk; der Schutz ist dann schwächer als beim Löschen der ganzen Wand (gemessen 176 statt 233 Konflikte in 233 Fällen, der Rest als Hinweis).
