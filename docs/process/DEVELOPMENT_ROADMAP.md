# Entwicklungsroadmap

Ohne Termine: Teamgröße und Budget sind unbekannt (Q-02). Zielwerte sind Hypothesen; Phase 0 kalibriert sie **vor** den Messungen der Folgephasen. Der Mensch nimmt jede Phase ab (Gate G5).

## Abhängigkeiten

```mermaid
flowchart LR
  P0 --> P1 --> P2 --> P4 --> P5 --> P6 --> P8
  P1 --> P3
  P0 --> P3
  P3 --> P7
  P1 --> P7 --> P8
```

Parallel möglich: P2 und P3 nach P1; Editor-Grundlagen (P4) gegen Testdaten während P2; Kataloge und Regel-Engine (P5) ab stabilem Modellschema; Datensatzaufbau laufend.

## Phase 0: Proof of Technology

Inhalt: Testdaten mit Ground Truth; Benchmarks Grundriss, Foto und **Video** (unten); Spikes 3D-Editor, Job-Queue, Ankerplatzierung durch LLM, RoomPlan; Kostenmessung.

Abnahme:
- ≥ 30 Grundrisse und ≥ 10 Räume mit Referenzmaßen, Nutzungsrecht dokumentiert.
- ≥ 3 Rekonstruktionskandidaten auf gleichem Testset gemessen, Bericht mit Empfehlung; ADR-0010 auf `Angenommen` oder begründet vertagt.
- Three.js-Spike: ≥ 45 fps (p95) auf Referenzszene; ADR-0006 entschieden.
- Queue-Spike: Jobverkettung, Abbruch, Retry, Idempotenz per Fehlerinjektion belegt; ADR-0007 entschieden.
- Kosten je Rekonstruktion und je KI-Entwurf beziffert.
- LLM-Ankerplatzierung: ≥ 80 % von 30 Aufgaben nach höchstens 3 Iterationen regelkonform.
- RoomPlan- und ARCore-Spike: je ≥ 5 Räume gemessen, Maßfehler berichtet, Export in den Schema-Entwurf.
- Schriftlich festgelegt: Laufzeit- und Kostenbudget je Raum und je KI-Entwurf, API-Referenzlast, Android-Zielwert, Speicherort und Versionierung der Testdaten.
- Video-Benchmark (unten) durchgeführt und berichtet. Go für Video nur, wenn alle Go-Schwellen der Tabelle erfüllt sind (Ressourcen: nur berichtet).
- Go/No-Go je Eingabequelle. Go, wenn der beste lizenzfähige Kandidat erreicht: Grundriss Wand-F1 ≥ 0,80, Öffnungs-F1 ≥ 0,70, Längenfehler Median ≤ 4 %; Foto ≥ 60 % rekonstruierte Räume, Maßfehler Median ≤ 8 %; iOS-Scan Median ≤ 4 %. Sonst entscheidet der Mensch.

Risiken: keine lizenzfähigen Modelle oder Daten; fehlende GPU, Mac, LiDAR-Gerät.

### Video-Benchmark (Phase 0)

Alle Zahlen sind **Zielwerte**, keine gemessenen Ergebnisse.

**Testsatz:** ≥ 40 Videos aus ≥ 12 Räumen, mit Einwilligung und ohne unbeteiligte Personen.

| Dimension | Mindestabdeckung |
|---|---|
| Kameras | ≥ 3 Geräteklassen (iPhone, Android Mittelklasse, Weitwinkel- oder ältere Kamera) |
| Auflösung | 1080p und 4K; 30 und 60 fps |
| Raumgröße | < 10 m², 10–25 m², > 25 m² |
| Licht | Tageslicht, Kunstlicht, dunkel |
| Länge | < 60 s; ≥ 3 Mehrraum-Rundgänge von 3–5 min |
| Bewegung | langsames Umlaufen, schnelle Schwenks, Drehen am Standort, Durchgehen; mit und ohne Stabilisierung |
| Formate | H.264 und HEVC, mindestens je ein HDR-Video und eines mit variabler Bildrate; Dateien an den Grenzen (10 min, 4 GB) |
| Negativfälle | ≥ 10 unvollständige oder schlechte Videos, vorab als solche gelabelt |

**Referenz:** je Raum ein aus ≥ 10 Lasermaßen erstellter Referenzgrundriss mit Wandendpunkten, unabhängig vom Verfahren; für den Kamerapfad vermessene Marker. Ausrichtung nur durch Drehung und Verschiebung über zugeordnete Ecken (kein zusätzlicher Maßstab). Vorab gelabelt als **brauchbar**: Raum vollständig umlaufen, Boden-Wand-Kanten sichtbar, durchgehend erkennbar; sonst **schlecht**. AR-Posen gelten nicht als Ground Truth. Das für den Maßstab verwendete Referenzmaß zählt nicht in die Fehlerauswertung.

| Kriterium | Messung | Zielwert Phase 3 | Go-Schwelle Phase 0 |
|---|---|---|---|
| Vollständigkeit | Anteil Referenzwände nach Video-Trefferdefinition (250 mm, unten), je Raum (brauchbare Videos) | Median ≥ 80 % | ≥ 60 % |
| Maßabweichung | relativer Längenfehler mit einem Referenzmaß | Median ≤ 5 %, p90 ≤ 10 % | Median ≤ 8 % |
| Kamerapfad | Anteil registrierter Keyframes; RMSE an Markern; Anzahl Segmentabbrüche | ≥ 80 %; ≤ 100 mm; berichtet | ≥ 60 %; ≤ 250 mm |
| Verarbeitungszeit | Wandzeit je Videominute auf festgelegter GPU | ≤ 10 min | ≤ 30 min |
| Ressourcen | Spitzen-GPU-Speicher, RAM, Plattenbedarf, Kosten je Video | ≤ 24 GB GPU-Speicher; Rest berichtet | berichtet |
| Nicht rekonstruierbar | Anteil brauchbar gelabelter Videos ohne Ergebnis | ≤ 20 % | ≤ 40 % |
| Ablehnung | schlechte Videos abgelehnt oder gewarnt / gute fälschlich abgelehnt | ≥ 90 % / ≤ 10 % | ≥ 70 % / ≤ 20 % |

Ergebnisse werden je Dimension aufgeschlüsselt, Fehlschläge mitberichtet. **Video-Trefferdefinition** (für Go-Schwelle Phase 0 und Zielwert Phase 3): Eine Wand zählt als Treffer, wenn beide Endpunkte ≤ 250 mm abweichen (entspricht 5 % bei 5 m). Das ist ein Bewertungsmaßstab, kein Messergebnis und keine Genauigkeitszusage. Die 100 mm der Phase 2 gelten nicht für Video; die Werte der Zeile Kamerapfad betreffen die Abweichung an Markern. Der Benchmark läuft durch den geplanten Ingest, nicht auf den Originaldateien. Die GPU wird vor dem ersten Lauf festgelegt und dokumentiert.

## Phase 1: Core-Plattform und Building Model

Inhalt: Repo-Tooling und CI, Auth, Mandanten, Projekte, Asset-Upload, Modellschema 1.0 mit Operationen und Revisionen, lesende 2D-Ansicht.

Abnahme:
- Alle Invarianten als Property-Tests, ≥ 10 000 generierte Fälle ohne Verletzung.
- Cross-Tenant-Tests für 100 % der Endpunkte, 0 Zugriffe.
- Gleiche Operationsfolge ergibt gleichen Modell-Hash.
- Löschtest entfernt DB-Einträge und Objekte.
- Datenexport eines Mandanten ist vollständig (Test).
- API p95 < 300 ms bei Referenzlast (in P0/P1 festgelegt).
- CI führt Tests, Typen, Lint, Secret-Scan, Lizenzprüfung und `check_foundation` aus.

Risiken: Schema zu eng (Schrägen, Bögen); verfrühte Abstraktion.

## Phase 2: 2D-Grundrissrekonstruktion

Inhalt: Upload, Pipeline, 2D-Korrekturwerkzeug (FR-09, web).

Abnahme auf getrenntem Testset (≥ 100 Pläne aus ≥ 5 Planstilen):
- Treffer-Definition: Wand, wenn beide Endpunkte ≤ 100 mm abweichen; Öffnung, wenn Typ gleich und Mitte ≤ 150 mm abweicht.
- Wand-F1 ≥ 0,90, Öffnungs-F1 ≥ 0,85 (Vektor-PDF und sauberes Raster getrennt ausgewiesen).
- Längenfehler nach Kalibrierung: Median ≤ 2 %, p90 ≤ 5 %.
- Median Korrekturzeit ≤ 15 min für Wohnungen bis 100 m² (≥ 5 Testpersonen).
- 100 % der Modelle ohne Maßstab als `uncalibrated` gekennzeichnet.

Risiken: Stilvielfalt der Pläne; Trainingsdatenlizenzen.

## Phase 3: Foto- und Video-zu-3D

Inhalt: Foto-Pipeline; Video-Upload, Frame-Verarbeitung und Video-Pipeline (FR-40 bis FR-45).

Abnahme:
- Geführte Aufnahme: ≥ 80 % von ≥ 20 Testräumen rekonstruiert (geschlossener Raumumriss, alle Wände nach Treffer-Definition); Maßfehler Median ≤ 5 % mit Referenzmaß.
- ≥ 90 % der ungeeigneten Fotosätze werden vor dem Lauf abgelehnt oder gewarnt, höchstens 10 % der geeigneten.
- Fusion verändert 0 bestätigte Werte.
- Video: Zielwerte des Video-Benchmarks auf getrenntem Testsatz (≥ 20 Räume); 0 gespeicherte Tonspuren und Standortdaten (Test); abgebrochene Uploads werden fortgesetzt.
- Laufzeit und Kosten je Raum innerhalb des in P0 gesetzten Budgets.

Risiken: texturarme Räume; GPU-Kosten.

## Phase 4: 3D-Editor

Abnahme:
- 2D, Dollhouse, Rundgang; mehrere Etagen und Gebäude.
- Alle Korrekturoperationen mit Undo/Redo (E2E).
- NFR-02 erfüllt; ab 360 px ansehbar.
- ≥ 4 von 5 Testpersonen lösen drei Korrekturaufgaben ohne Hilfe.
- glTF- und PDF/SVG-Export validiert.
- Freigabelinks: Ablauf und Widerruf getestet; negative Tests belegen, dass über einen Link weder Original-Video-Upload, Quellvideo, Frames, Keyframes, Original-Fotos, Original-Grundrisse, Punktwolken, Quell-Metadaten noch nicht ausgewählte Inhalte oder fremde Mandanten erreichbar sind (FR-31). Falls FR-46 umgesetzt wird: zusätzlich Tests für Rolle, Ablauf, Widerruf und Sperre ohne Unkenntlichmachung.
- 2D- und Verwaltungsoberflächen ohne offene WCAG-2.2-AA-Verstöße im automatisierten und manuellen Audit.

Risiken: Editoraufwand unterschätzt.

## Phase 5: Interior-Design-System

Abnahme:
- ≥ 100 Katalogobjekte und ≥ 50 Materialien mit Lizenznachweis (100 %).
- 0 akzeptierte Verstöße gegen harte Regeln in der Testsuite.
- Lichtquellen setzen und ändern (E2E).
- Varianten und Vorher-Nachher; Geometrie-Hash bleibt bei Einrichtungsaktionen unverändert.

Risiken: Asset-Beschaffung.

## Phase 6: KI-Interior-Design

Abnahme auf ≥ 50 Testaufträgen:
- 100 % der übernehmbaren Vorschläge ohne harte Regelverletzung.
- ≥ 70 % von der Mehrheit von ≥ 3 Fachbewertern als brauchbar eingestuft.
- Budgetsumme entspricht in 100 % der Fälle den Katalogpreisen; Überschreitung wird gemeldet.
- 0 Änderungen an Geometrie oder `locked`-Objekten, auch bei adversarialen Eingaben.
- Kosten und p95-Dauer je Entwurf im Budget; KI-Bilder gekennzeichnet.

Risiken: Qualität subjektiv; Anbieterabhängigkeit; Kosten.

## Phase 7: Native Mobile Capture

Abnahme:
- iOS: Maßfehler Median ≤ 3 % auf ≥ 10 Räumen mit LiDAR-Gerät.
- Android: eigener, in P0/P3 festgelegter Zielwert auf ≥ 3 Gerätemodellen.
- Abgebrochene Uploads werden fortgesetzt (Test).
- Beide Plattformen erzeugen schema-valide Capture-Pakete.

Risiken: Android-Lücke; Gerätefragmentierung; App-Store-Prüfung.

## Phase 8: Professionelle SaaS-Plattform

Abnahme:
- Abrechnung und Kontingente mit Abgleichtest.
- Externer Penetrationstest ohne offene kritische/hohe Befunde.
- Wiederherstellung aus Backup geprobt; RPO und RTO festgelegt und erreicht.
- Datenschutzunterlagen juristisch geprüft.

Risiken: Zahlungs- und Steuerthemen; Betrieb.

Hinweis: Security, Datenschutz und Mandantentrennung beginnen in Phase 1, nicht erst in Phase 8. Ein externer Testbetrieb mit echten Kundendaten braucht vorher die Datenschutzunterlagen.
