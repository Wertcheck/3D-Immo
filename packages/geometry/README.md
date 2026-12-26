# packages/geometry

Aus dem Building Model abgeleitete Geometrie und Exporte (`immo_geometry`). Reine Funktionen, keine Wahrheit, keine Fremdabhängigkeit ausser `immo_model`.

- Besitzer: `immo-geometry-engineer`
- Code: `src/immo_geometry/`, Tests: `tests/`
- Stand: Entwicklungszwischenstand, nicht freigegeben.

| Funktion | Ergebnis |
|---|---|
| `level_mesh(building, level_id)` | Dreiecke in mm, Z oben, mit Etagenhöhe, je Teil `element_id` und `part`; dazu `clipped_openings` und `spaces_without_area` |
| `building_glb(building, surfaces=, objects=)` | GLB in Metern, Y oben; Knoten `walls`, `floors`, `ceilings`, `fixed`, `stairs`, `objects` |
| `plan_svg`, `plan_pdf(building, level_id, revision=)` | dasselbe Blatt (A4/A3, 1:50 aufwärts) mit Massstabsstatus, Revision und Hinweis |
| `space_polygon`, `space_area_mm2(building, space_id)` | Innenfläche bis zur raumseitigen Wandfläche |

Voraussetzung ist ein Modell ohne verletzte Invarianten (`from_json`, `violations`).

## Festlegungen

- Laibungen (`part` `opening`) tragen die ID der Öffnung. Geschlossen ist eine Wand zusammen mit ihren Laibungen.
- Böden und Decken je Raum sind einseitige Flächen. Gibt es eine Platte derselben Art, liegen sie 1 mm davor.
- Ohne Massstab: `building_glb` und `space_area_mm2` werfen `NotCalibrated`, der Plan hat keine Masse. `level_mesh` und `space_polygon` rechnen dann in Zeicheneinheiten.
- `revision` ist die Kennung der Revision; das Building Model kennt sie nicht. Ohne Angabe steht dort der Hash des Modells.
- GLB, SVG und PDF enthalten keine Element- oder Quell-IDs und keine Herkunft; das GLB auch keine Namen. Gebäude- und Raumnamen stehen maskiert im Plan.
- Gleiche Eingabe ergibt dieselben Bytes.

## Näherungen und Grenzen

- Wände sind an gemeinsamen Knoten auf Gehrung geschnitten. Aussenspitzen über zwei Wanddicken werden gekappt. Endet eine Wand auf der Achse einer anderen ohne gemeinsamen Knoten der beiden Wände, überlappen sie sich. Sehr kurze Wände zwischen dicken, sich überdeckende oder sehr ungleich ausgerichtete Wände enden stumpf: mögliche Überlappung oder kleine Lücke, jedes Netz bleibt geschlossen. Übereinander liegende Wände können Dreiecke unter 1 mm² ergeben.
- Bei kleinem Knick und verschiedener Dicke oder Lage endet jede Wand an der Winkelhalbierenden; am Knoten bleibt ein Absatz. Netz und Innenfläche benutzen dieselbe Regel.
- Öffnungen enden spätestens 1 mm vor dem Eckbereich, auch wenn das Modell sie bis zum Knoten führt (rechter Winkel, 365er Wand: Tür ab Knoten wird rund 183 mm schmaler; ganz im Eckbereich fehlt sie). `clipped_openings` nennt alle, die mehr als 2 mm verlieren; im Plan tragen sie einen Stern und ihr Mass aus dem Modell. Das GLB enthält keinen Hinweis.
- Innenfläche: auf ganze mm gerundete Ecken; Laibungen, Einbauten und Wände, die den Raum nicht begrenzen, sind nicht abgezogen. Sind die Wände dicker als der Raum oder überschneiden sie sich in einer Engstelle, ist sie leer: `space_area_mm2` ist 0, `spaces_without_area` nennt den Raum, der Plan sagt "Fläche nicht bestimmbar". An sehr spitzen Ecken kann sie vom Netz abweichen. Keine Wohnflächenberechnung.
- Treppen erscheinen als 20 mm hohe Platte; Laufrichtung und Stufen stehen nicht im Modell. Türblätter fehlen im Netz.
- Türen im Plan haben nur mit Anschlagsangabe einen Aufschlag. Gesamtmasse laufen entlang der Hauptrichtung des Hauses (Richtung mit der meisten Wandlänge). Andere Öffnungen haben keine Masse, Räume ausserhalb der Rechteckform nur ihre Fläche.
- PDF mit Helvetica und Windows-1252: andere Schriftzeichen werden `?`. Schrift ist nicht eingebettet, mittige Texte sind näherungsweise zentriert, Raumnamen nach geschätzter Breite auf den Raum gekürzt.
- Nicht umgesetzt: IFC, Texturen, Dachschrägen, Bögen (nicht im Schema).

Bekannte Grenze: Tischbeine im Export folgen Anteilen der Grösse, die Einrichtungsregeln rechnen mit Katalogmassen. Ein zulässig stehender Stuhl kann im GLB ein Tischbein berühren.
