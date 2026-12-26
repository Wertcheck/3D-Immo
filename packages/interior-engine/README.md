# packages/interior-engine

`immo_interior`: Scene Graph, Katalog, Regel-Engine, Solver und Vorschläge für Einrichtung.

- Besitzer: `immo-interior-engineer`
- Vertrag: `docs/architecture/INTERIOR_DESIGN_ARCHITECTURE.md`, `work/items/P4-001-ableitungen/contract.md`
- Abhängig nur von `immo_model` und pydantic. Reine Funktionen, kein I/O. Das Building Model wird nur gelesen.
- Stand: umgesetzt und getestet; von einer getrennten Instanz modellintern geprüft (`work/items/P5-001-einrichtung/report.md`).

```sh
.venv/bin/python -m pytest packages/interior-engine
```

## Aufbau

| Datei | Inhalt |
|---|---|
| `catalog.py` | Familien mit Grössen und Stilen, Materialien; alles selbst erstellt, Preise sind Beispielwerte |
| `model.py` | `Variant`, Instanzen, Anker, `Report` |
| `room.py` | Raum als Hindernisse und Zonen (exakt, 0,1 mm) |
| `rules.py` | harte und weiche Regeln, Budget, `check` |
| `solver.py` | Anker zu Koordinaten |
| `operations.py` | Operationen, `apply`, `rebase` |
| `resolve.py` | neutrale Ausgabe für Viewer und Export |
| `suggest.py` | Planer (Regelvorlagen oder LLM-Adapter `Planner`), Vorschlag |

## Festlegungen

- `pose.x/y` = Mitte der Grundfläche, `z` = Unterkante über dem Etagenboden, Drehung gegen den Uhrzeigersinn. Bei 0 Grad zeigt die Vorderseite nach -Y. `resolve` rechnet `z` auf Gebäudenull um.
- `apply` ist alles oder nichts: Kein angefasstes Objekt darf im Endstand hart verstossen. Alte Verstösse unbeteiligter Objekte (nach `rebase`) blockieren nicht.
- Weicht der Modellstand ab (`buildingHash`), wird bis `RebaseVariant` alles abgewiesen. Markierung danach: `check` (`hard`, `orphans`) und `resolve` (`valid`, `omitted`).
- `assistant` darf Gesperrtes nicht anfassen und weder sperren, Budget setzen noch umstellen. Nutzer dürfen Gesperrtes ändern. Leuchten haben keine Sperre.
- Tür ohne bekannten Anschlag: das ganze Quadrat vor der Tür bleibt auf beiden Seiten frei.
- Teppiche liegen unter Möbeln, gelten aber im Türschwenkbereich als Hindernis.
- `suggest` legt nur Lagen ohne harten und ohne neuen weichen Verstoss an und rechnet das Budget mit der oberen Preisspanne. Der Wunschtext wird nur nach Schlüsselwörtern durchsucht.

- Antworten eines Planers dürfen geparstes JSON sein; Ungültiges wird als `invalid_plan` ohne Zitat abgewiesen. Eigene Ausnahmen des Planers reicht `suggest` durch.

## Grenzen

- Möbel sind Quader, runde Formen zählen als Rechteck. Einzige Ausnahme: Stühle und Hocker (`seat`) passen unter Ess-, Kinder- und Schreibtische (`underside`: Platte und vier Eckbeine), die Lehne nicht.
- Regelwerte in `limits.py` sind Startwerte ohne fachliche Prüfung und keine Bauvorschrift. TV-Abstand fehlt.
- Durchgang: Raster 100 mm. Unter 600 mm wird gemeldet, ab 700 mm nicht, dazwischen je nach Lage; an schrägen Wänden ungenauer. Stühle und Hocker gelten als beweglich. Räume über 40 000 Zellen (400 m² Hülle) oder mit mehr als 300 Hindernissen werden nicht geprüft (`notes`).
- Raumhöhe ist die Standardhöhe der Etage. Spitze Wandecken sind genähert. Türschwenk beginnt an der Wandfläche, der Schwenkbogen ist um bis zu 8 % vergrössert.
- Frei schwebende Möbel (`z` > 0 ohne Unterlage) werden nicht gemeldet; Wandobjekte ohne Wand schon.
- Budget ohne Materialien und Arbeit; Masse ändern den Beispielpreis nicht.
- In engen Räumen mit vielen Türen lässt `suggest` Möbel weg, auch das Hauptmöbel (Hinweis in `notes`).
- Gestaltungsqualität der Vorschläge ist nicht bewertet. Kein LLM angebunden (Q-08). Ein Planer bekommt den Wunschtext als `untrustedText`; der Aufrufer entscheidet, ob er das Haus verlässt.
- Gruppen aus der Architektur fehlen, Anker werden nicht gespeichert: Verschobene Sofas nehmen ihren Tisch nicht mit.

Die Raumfläche in `room.py` ist eine Näherung für Schwellenwerte; massgeblich ist `immo_geometry.space_area_mm2`.
